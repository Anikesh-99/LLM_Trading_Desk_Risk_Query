"""
Text-to-SQL agent — rebuilt with three production-grade features:

1. TOOL USE (structured function calling)
   Instead of asking Claude to "output only SQL", we give Claude a run_sql()
   tool and let it call it explicitly. This is more reliable because:
   - The SQL is always in a structured JSON field, never embedded in prose
   - Claude can inspect the results and call the tool again if needed
   - The model naturally explains what it's doing alongside the tool call

2. SELF-CORRECTION (agentic retry loop)
   If the SQL fails (syntax error, wrong column name, etc.), we return the
   error message to Claude as a tool_result with is_error=True. Claude sees
   the error and generates a corrected query automatically — up to 3 attempts.
   This is the core pattern of "agentic" behavior: observe → act → observe.

3. PROMPT CACHING (cost and latency reduction)
   The schema description (~3,000 tokens) is identical on every single query.
   By adding cache_control: ephemeral to the system prompt, Anthropic caches
   it server-side for 5 minutes. Cache hits cost 10% of normal token price.
   On a session with 50 queries, this saves ~49 cache reads × 3,000 tokens.

   Cache write: charged at 1.25× normal (happens once per 5-min window)
   Cache read:  charged at 0.10× normal (all subsequent hits)
   Net savings: ~80% on the dominant token cost for SQL queries.
"""

import sqlite3
import os
import json
from dotenv import load_dotenv
import anthropic

load_dotenv()

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")

# ---------------------------------------------------------------------------
# Schema description (the "context" that gets cached)
# ---------------------------------------------------------------------------

SCHEMA_DESCRIPTION = """
You have access to a SQLite trading desk database with the following tables:

TABLE: positions
  - id, ticker, name, asset_class ('Equity','Option','Bond'), strategy
  - quantity, avg_cost, current_price, market_value, unrealized_pnl
  - delta (shares for equities; BS delta × contracts × 100 for options)
  - gamma (options only; 0 for equities/bonds)
  - vega  ($ per 1 vol-point; options only)
  - theta ($/day time decay; options only, negative for long positions)
  - dv01  ($ per 1bp rate move; bonds only)
  - last_updated, underlying_ticker, strike, expiry_date, option_type

TABLE: trades
  - trade_id, timestamp, ticker, asset_class, side ('BUY'/'SELL')
  - quantity, price, notional, trader, strategy, status ('FILLED','PARTIAL','CANCELLED')

TABLE: risk_metrics
  - date, desk, var_1d_95, var_1d_99, var_10d_99, stressed_var, expected_shortfall
  - net_delta, net_gamma, net_vega, net_dv01, gross_exposure, net_exposure
  - intraday_pnl, realized_pnl, unrealized_pnl

TABLE: limits
  - limit_type, desk, limit_value, current_value, utilization_pct, breach_threshold
  - status ('OK','WARNING','BREACH')

TABLE: market_data
  - timestamp, ticker, price, open_price, high, low, bid, ask, volume
  - implied_vol (options only), pct_change

TABLE: scenarios
  - scenario_name, description, equity_shock_pct, rate_shock_bps, vol_shock_pct
  - estimated_pnl_impact, run_date

TABLE: historical_prices
  - date, ticker, close_price, daily_return (log return, used for VaR simulation)

TABLE: historical_rates
  - date, rate_10y_bps, daily_chg_bps (used for bond VaR)

TABLE: vol_params
  - underlying, atm_vol, skew, convexity, as_of
  - Vol surface: σ(K) = atm_vol + skew × log(K/S) + convexity × log(K/S)²
  - skew < 0 means OTM puts trade at higher IV (crash-risk premium)

TABLE: pnl_attribution
  - date, ticker, asset_class
  - delta_pnl, gamma_pnl, vega_pnl, theta_pnl, total_attributed, residual
  - Shows Greek-by-Greek P&L decomposition for each position

TABLE: var_backtest
  - date, predicted_var_99, realized_pnl, is_exception (1=loss exceeded VaR)
  - cumulative_exceptions, status ('GREEN','YELLOW','RED' — Basel zones)

Today's date is 2026-04-27.
"""

SQL_SYSTEM_PROMPT = f"""You are a SQL expert for a trading desk risk management system.

{SCHEMA_DESCRIPTION}

Use the run_sql tool to answer the user's question. Write correct SQLite SQL.

SQL guidelines:
- For "today" use date='2026-04-27' or timestamp LIKE '2026-04-27%'
- For latest market data use MAX(timestamp) subquery or ORDER BY timestamp DESC LIMIT 1
- Use readable column aliases (e.g., unrealized_pnl AS 'Unrealized P&L')
- For portfolio totals, SUM() across positions
- If a query fails, read the error carefully and fix it
"""

ANSWER_SYSTEM_PROMPT = """You are a senior risk analyst at a trading desk.

Given the user's question and data returned from the database, write a concise
professional answer (2–5 sentences).

- Lead with the direct number or finding
- Format dollars with $ and commas, percentages with 1 decimal place
- Do not mention SQL or databases — speak as if you naturally know the data
- If the result is a table, summarise the key takeaways rather than listing every row
"""

# ---------------------------------------------------------------------------
# Tool definition for Claude
# ---------------------------------------------------------------------------

SQL_TOOLS = [
    {
        "name": "run_sql",
        "description": (
            "Execute a SQLite SQL query against the trading desk database. "
            "Returns the result rows as JSON. If the query has a syntax error "
            "or references a non-existent column, an error message is returned — "
            "fix the SQL and try again."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "A valid SQLite SELECT statement",
                }
            },
            "required": ["query"],
        },
    }
]


# ---------------------------------------------------------------------------
# Agent class
# ---------------------------------------------------------------------------

class SQLAgent:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self.client  = anthropic.Anthropic()   # reads ANTHROPIC_API_KEY from env

    def _execute_sql(self, sql: str) -> tuple[list[dict], list[str], str | None]:
        """Run SQL against SQLite. Returns (rows, columns, error)."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(sql)
            rows = [dict(r) for r in cursor.fetchall()]
            cols = [d[0] for d in cursor.description] if cursor.description else []
            conn.close()
            return rows, cols, None
        except Exception as e:
            return [], [], str(e)

    def query(self, question: str) -> dict:
        """
        Main entry point.

        Conversation flow:
          Turn 1 → user question → Claude calls run_sql(query)
          Turn 2 → tool result   → Claude calls run_sql again (if error)
                                 → Claude writes final answer (if success)

        The system prompt is sent with cache_control so its 3,000 tokens
        are cached after the first call and cost 10× less on every subsequent hit.
        """
        # Build the conversation — starts with just the user question
        messages = [{"role": "user", "content": question}]

        last_sql  = None
        last_rows = []
        last_cols = []

        # Agentic retry loop: up to 3 attempts to get valid SQL
        for attempt in range(1, 4):
            response = self.client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=1024,
                # ── PROMPT CACHING ──────────────────────────────────────────
                # cache_control: ephemeral tells Anthropic to cache this block
                # for 5 minutes. The 3,000-token schema is written once (1.25×
                # cost) and every subsequent call reads it at 0.10× cost.
                system=[{
                    "type": "text",
                    "text": SQL_SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }],
                tools=SQL_TOOLS,
                messages=messages,
            )

            # Did Claude decide to call run_sql?
            tool_block = next(
                (b for b in response.content if b.type == "tool_use"),
                None,
            )

            if tool_block is None:
                # Claude gave a direct text answer (no tool call) — use it
                text = next(
                    (b.text for b in response.content if hasattr(b, "text")),
                    "I was unable to generate an answer.",
                )
                return {
                    "answer":   text,
                    "sql":      last_sql,
                    "rows":     last_rows,
                    "columns":  last_cols,
                    "error":    None,
                    "attempts": attempt,
                    "agent":    "sql",
                }

            # Extract and run the SQL
            last_sql = tool_block.input["query"]
            last_rows, last_cols, error = self._execute_sql(last_sql)

            # Append Claude's tool-call turn to the conversation history
            messages.append({"role": "assistant", "content": response.content})

            if error:
                # ── SELF-CORRECTION ─────────────────────────────────────────
                # Return the error as a failed tool_result. Claude will read
                # the error message and generate a corrected SQL on the next turn.
                messages.append({
                    "role": "user",
                    "content": [{
                        "type":        "tool_result",
                        "tool_use_id": tool_block.id,
                        "content":     f"SQL Error: {error}. Please fix the query.",
                        "is_error":    True,
                    }],
                })
                # Loop → Claude tries again
                continue

            # SQL succeeded — hand Claude the data and ask for the final answer
            result_json = json.dumps(last_rows[:50], indent=2, default=str)
            messages.append({
                "role": "user",
                "content": [{
                    "type":        "tool_result",
                    "tool_use_id": tool_block.id,
                    "content":     result_json,
                }],
            })

            # Final answer call (cheaper: no tools, shorter prompt)
            final = self.client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=512,
                system=ANSWER_SYSTEM_PROMPT,
                messages=messages,
            )

            answer = next(
                (b.text for b in final.content if hasattr(b, "text")),
                "No answer generated.",
            )

            return {
                "answer":   answer,
                "sql":      last_sql,
                "rows":     last_rows,
                "columns":  last_cols,
                "error":    None,
                "attempts": attempt,
                "agent":    "sql",
            }

        # Exhausted all retries
        return {
            "answer":   "Could not generate a valid SQL query after 3 attempts.",
            "sql":      last_sql,
            "rows":     [],
            "columns":  [],
            "error":    "Max retries exceeded",
            "attempts": 3,
            "agent":    "sql",
        }
