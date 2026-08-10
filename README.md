# LLM Trading Desk Risk Query

A natural-language interface over a trading desk's risk data. You ask questions like "what is our total net DV01 exposure?" or "are we close to our VaR limit?" in plain English; a router classifies the query and dispatches it to a text-to-SQL agent (live positions, Greeks, VaR, trades, limits in SQLite) and/or a RAG agent (risk policy, daily reports, scenario analysis, market commentary). The numbers in the answer come from tool calls against the risk database, not from the model's imagination.

Case study: [anikeshb.vercel.app/projects/llm-trading-desk-risk-query](https://anikeshb.vercel.app/projects/llm-trading-desk-risk-query)

## Architecture

**Router** (`agents/router.py`) — a Claude Haiku call classifies each query as `sql`, `rag`, or `hybrid` and returns a one-sentence reason. `hybrid` runs both agents and synthesizes their outputs with Claude Sonnet (e.g. "Are we close to our VaR limit?" needs the current VaR from the database *and* the limit policy from the docs). If the classifier output can't be parsed, it defaults to `hybrid`.

**SQL agent** (`agents/sql_agent.py`) — Claude with a `run_sql` tool over the SQLite database. Three deliberate patterns:
- **Tool use**: the SQL always arrives in a structured tool-call field, never embedded in prose.
- **Self-correction**: a failed query is returned as a `tool_result` with `is_error=True`; Claude reads the error and retries, up to 3 attempts.
- **Prompt caching**: the ~3,000-token schema description is sent with `cache_control: ephemeral`, so repeat queries read it from cache at a fraction of the cost.

**RAG agent** (`agents/rag_agent.py`) — chunks the four markdown documents in `docs/` (risk policy, daily risk report, scenario analysis, market commentary) into a persistent ChromaDB index using the default local embedding model (no embedding API key needed), retrieves the top-5 chunks per query, and has Claude answer from that context only, citing source documents.

**Quant layer** (`utils/`) — the risk numbers the agents query are computed, not hardcoded:
- `greeks.py` — Black-Scholes pricing and Greeks (delta, gamma, vega, theta) in pure `math`, no scipy.
- `vol_surface.py` — parametric vol smile, sigma(K) = atm_vol + skew·k + convexity·k² over log-moneyness, so OTM options get skew-adjusted IVs instead of flat vol.
- `var_calculator.py` — historical-simulation VaR: replays 250 days of returns against the current portfolio (delta-gamma approximation for options, DV01 for bonds) and reads off VaR 95/99 and expected shortfall.
- `pnl_attribution.py` — daily P&L explain: delta + gamma + vega + theta + residual per position.
- `var_backtest.py` — exception counting against realized P&L with Basel traffic-light zones.
- `market_feed.py` — pulls live prices, options IVs, and historical price/rate series from yfinance into the database.
- `refresh_greeks.py` — recomputes Greeks and market values from the latest prices, like a risk engine tick.

**UI** (`app.py`) — Streamlit. On startup it fetches live market data, refreshes Greeks/VaR/attribution, then initializes the router (cached per session). The sidebar shows live KPIs (intraday P&L, VaR 99%, net delta, gross exposure), limit statuses, and a "Refresh Live Data" button. Each answer shows the route taken, the generated SQL and result rows, and/or the retrieved document excerpts with relevance scores.

## Example questions

From the app's sample set and the eval suite:

- "What is our total net delta across all positions?"
- "What is our total net DV01 exposure?"
- "Which position has the largest unrealized P&L loss today?"
- "Show me today's trades sorted by notional descending"
- "What happens when we breach a risk limit?"
- "What did the scenario analysis say about a tech selloff?"
- "Are we close to our VaR limit based on today's numbers?"
- "Is our NVDA position compliant with the single-name concentration policy?"

## Quickstart

```bash
pip install -r requirements.txt

cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY

python data/seed_database.py   # creates data/trading_desk.db with synthetic desk data

streamlit run app.py
```

The seed script generates a realistic equity-derivatives book — 13 equities, 5 options (Greeks seeded via Black-Scholes), 5 Treasury/credit bonds — plus trades, risk metrics, limits, stress scenarios, and 250 days of correlated return history for VaR. On app startup, `utils/market_feed.py` overwrites the synthetic prices, IVs, and historical series with live yfinance data where available; fetch failures are logged, not fatal.

The eval harness runs standalone:

```bash
python eval/evaluate.py
```

## Evaluation

`eval/evaluate.py` runs 50 representative desk queries (positions, trades, risk metrics, limits, policy, reports, hybrid), each labeled with an expected route, and scores:

- **Routing accuracy** — did the router pick the expected agent(s)?
- **Answer rate** — did the system produce a non-trivial, non-error answer?
- **Latency** — average and p95 wall-clock seconds per query.

It prints an overall and per-category summary and writes full results to `eval/results.json`, so tool-selection or routing regressions show up as failing cases rather than wrong numbers reaching a user.

## Repo layout

```
app.py                  Streamlit UI: query box, routed answers, live risk sidebar
agents/
  router.py             sql / rag / hybrid classifier + hybrid synthesis
  sql_agent.py          tool-calling text-to-SQL with retry and prompt caching
  rag_agent.py          ChromaDB retrieval over risk documents
utils/
  greeks.py             Black-Scholes pricing and Greeks
  vol_surface.py        parametric vol smile (skew + convexity)
  var_calculator.py     250-day historical-simulation VaR and expected shortfall
  pnl_attribution.py    delta/gamma/vega/theta P&L explain
  var_backtest.py       VaR exception counting, Basel traffic-light zones
  market_feed.py        live prices, IVs, and history via yfinance
  refresh_greeks.py     recompute Greeks from latest market data
data/
  seed_database.py      generate and seed the SQLite trading database
docs/
  risk_policy.md        limit definitions, escalation procedures
  daily_risk_report.md  desk risk report
  scenario_analysis.md  stress test methodology and results
  market_commentary.md  morning market commentary
eval/
  evaluate.py           50-query routing/answer/latency harness
```

## Requirements

Python 3.10+ (uses modern type syntax), an Anthropic API key, and internet access for yfinance (the app degrades gracefully to seeded data if fetches fail).
