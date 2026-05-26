"""
Streamlit application — Trading Desk Risk Query Interface.

Run with:
  streamlit run app.py

The UI surfaces:
  - A natural language query box
  - The routed answer with source citations
  - A sidebar with live risk KPIs (VaR, P&L, limit statuses)
  - A "Refresh Live Data" button that re-fetches from yfinance
  - Query history for the session
"""

import sqlite3
import os
import time
from datetime import date, datetime
import streamlit as st
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "trading_desk.db")

st.set_page_config(
    page_title="Trading Desk Risk Assistant",
    page_icon="📊",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Cached agent + market data initialization (runs once per session)
# ---------------------------------------------------------------------------

@st.cache_resource(show_spinner="Loading market data & initializing AI agents...")
def get_router():
    """
    Runs once when the app starts (or after a manual refresh).

    Order:
      1. Fetch live market data from yfinance (prices, IVs, historical series)
      2. Recompute Greeks + VaR + P&L attribution with fresh data
      3. Initialize the AI router (SQL agent + RAG agent)

    The @cache_resource decorator means this runs only once — subsequent
    queries skip it entirely, keeping the UI fast.
    """
    from utils.market_feed import run as market_run
    from utils.refresh_greeks import refresh
    from agents.router import TradingDeskRouter

    # Fetch live data (errors are logged but don't crash the app)
    feed_result = market_run()
    st.session_state["last_feed_result"] = feed_result

    # Recompute Greeks/VaR/attribution with fresh data
    refresh()

    return TradingDeskRouter()


# ---------------------------------------------------------------------------
# Sidebar: Live Risk KPIs + Refresh Button
# ---------------------------------------------------------------------------

def _get_today_risk_metrics(conn: sqlite3.Connection) -> dict | None:
    """Fetch today's risk_metrics row (falls back to most recent if today is missing)."""
    today = date.today().isoformat()
    row = conn.execute(
        "SELECT * FROM risk_metrics WHERE date = ? LIMIT 1", (today,)
    ).fetchone()

    if row is None:
        # Outside market hours or weekend: use the most recent row we have
        row = conn.execute(
            "SELECT * FROM risk_metrics ORDER BY date DESC LIMIT 1"
        ).fetchone()

    if row is None:
        return None

    desc = conn.execute("SELECT * FROM risk_metrics ORDER BY date DESC LIMIT 1").description
    cols = [d[0] for d in desc]
    return dict(zip(cols, row))


def render_sidebar():
    st.sidebar.title("Risk Dashboard")

    # Date + last fetch timestamp
    today_label = date.today().strftime("%b %d, %Y")
    feed = st.session_state.get("last_feed_result", {})
    last_fetch = feed.get("timestamp", "not yet")
    st.sidebar.caption(f"Equity Derivatives Desk · {today_label}")
    st.sidebar.caption(f"Last data fetch: {last_fetch}")

    # ── Refresh button ─────────────────────────────────────────────────────
    # Clearing the cache_resource forces get_router() to re-run on next
    # interaction, which re-fetches market data and recomputes all risk metrics.
    if st.sidebar.button("🔄 Refresh Live Data", use_container_width=True):
        st.cache_resource.clear()
        st.rerun()

    st.sidebar.divider()

    if not os.path.exists(DB_PATH):
        st.sidebar.warning("Database not found. Run `python data/seed_database.py` first.")
        return

    conn = sqlite3.connect(DB_PATH)
    rm = _get_today_risk_metrics(conn)

    if rm:
        intraday_pnl = rm.get("intraday_pnl") or 0
        st.sidebar.metric(
            "Intraday P&L",
            f"${intraday_pnl:,.0f}",
            delta=f"${rm.get('realized_pnl', 0) or 0:,.0f} realized",
        )

        var_99 = rm.get("var_1d_99") or 0
        st.sidebar.metric("VaR 1D 99%", f"${var_99:,.0f}", delta="limit: $2,000,000")

        net_delta = rm.get("net_delta") or 0
        st.sidebar.metric("Net Delta", f"${net_delta:,.0f}")

        gross_exp = rm.get("gross_exposure") or 0
        st.sidebar.metric("Gross Exposure", f"${gross_exp/1e6:.1f}M")

    st.sidebar.divider()
    st.sidebar.subheader("Limit Status")

    limits = conn.execute(
        "SELECT limit_type, utilization_pct, status FROM limits ORDER BY utilization_pct DESC"
    ).fetchall()

    for limit_type, util_pct, status in limits:
        icon = "🔴" if status == "BREACH" else "🟡" if status == "WARNING" else "🟢"
        st.sidebar.markdown(f"{icon} **{limit_type}** — {util_pct:.1f}%")

    conn.close()

    # ── Data feed summary ──────────────────────────────────────────────────
    if feed:
        st.sidebar.divider()
        st.sidebar.subheader("Last Data Fetch")
        intraday = feed.get("intraday", {})
        opts_iv  = feed.get("options_iv", {})
        hist_px  = feed.get("historical_prices", {})
        hist_r   = feed.get("historical_rates", {})
        st.sidebar.caption(
            f"📈 Intraday: {intraday.get('rows_written', 0)} rows "
            f"({intraday.get('tickers_fetched', 0)} tickers)"
        )
        st.sidebar.caption(f"📉 Options IV: {opts_iv.get('rows_written', 0)} rows")
        st.sidebar.caption(f"📆 Hist prices: {hist_px.get('rows_written', 0)} rows")
        st.sidebar.caption(f"📆 Hist rates: {hist_r.get('rows_written', 0)} rows")

        # Show any data errors in an expander so they don't clutter the sidebar
        all_errors = (
            intraday.get("errors", [])
            + opts_iv.get("errors", [])
            + hist_px.get("errors", [])
            + hist_r.get("errors", [])
        )
        non_trivial = [e for e in all_errors if "skipped" not in e]
        if non_trivial:
            with st.sidebar.expander(f"⚠️ {len(non_trivial)} fetch warning(s)", expanded=False):
                for e in non_trivial:
                    st.caption(e)

    st.sidebar.divider()
    st.sidebar.subheader("Sample Questions")
    examples = [
        "What is our net delta exposure?",
        "Which positions are in WARNING status?",
        "What does our VaR limit policy say?",
        "Are we close to breaching any limits?",
        "What is our NVDA position?",
        "What would happen in an equity crash?",
        "Show me today's top trades by notional",
        "What risks does the morning commentary flag?",
        "What is our theta decay for today?",
        "Show me the VaR backtest exception history",
    ]
    for ex in examples:
        if st.sidebar.button(ex, key=f"ex_{ex[:20]}", use_container_width=True):
            st.session_state["prefill_query"] = ex


# ---------------------------------------------------------------------------
# Main panel
# ---------------------------------------------------------------------------

def render_result(result: dict):
    route = result["route"]
    route_label = {"sql": "Database Query", "rag": "Document Retrieval", "hybrid": "Hybrid"}.get(route, route)
    route_color = {"sql": "blue", "rag": "green", "hybrid": "orange"}.get(route, "gray")

    st.markdown(f"**Route:** :{route_color}[{route_label}] &nbsp;·&nbsp; *{result['reason']}*")
    st.markdown("### Answer")
    st.markdown(result["answer"])

    # Show SQL details if used
    if result.get("sql_result") and not result["sql_result"].get("error"):
        with st.expander("SQL Details", expanded=False):
            st.code(result["sql_result"]["sql"], language="sql")
            rows = result["sql_result"]["rows"]
            if rows:
                df = pd.DataFrame(rows)
                st.dataframe(df, use_container_width=True)
            else:
                st.info("Query returned no rows.")

    # Show RAG sources if used
    if result.get("rag_result"):
        with st.expander("Source Documents", expanded=False):
            for source in result["rag_result"]["sources"]:
                st.markdown(f"**{source['doc']}** (relevance: {source['relevance']:.2f})")
                st.caption(source["excerpt"])
                st.divider()


def main():
    render_sidebar()

    st.title("Trading Desk Risk Assistant")
    st.caption("Ask questions about positions, risk metrics, market data, or desk policy in plain English.")

    # Initialize session state
    if "history" not in st.session_state:
        st.session_state["history"] = []
    if "prefill_query" not in st.session_state:
        st.session_state["prefill_query"] = ""

    # Ensure DB exists
    if not os.path.exists(DB_PATH):
        st.error("Database not found. Run this first:")
        st.code("python data/seed_database.py")
        return

    router = get_router()

    # Query input
    prefill = st.session_state.pop("prefill_query", "")
    query = st.text_input(
        "Your question:",
        value=prefill,
        placeholder="e.g. What is our current VaR and are we close to the limit?",
    )

    col1, col2 = st.columns([1, 5])
    submit = col1.button("Ask", type="primary", use_container_width=True)
    if col2.button("Clear History", use_container_width=True):
        st.session_state["history"] = []

    if submit and query.strip():
        with st.spinner("Thinking..."):
            start = time.time()
            result = router.query(query)
            elapsed = time.time() - start
            result["latency"] = round(elapsed, 2)
            result["question"] = query

        st.session_state["history"].insert(0, result)

    # Display results
    if st.session_state["history"]:
        latest = st.session_state["history"][0]
        st.divider()
        st.markdown(f"**Q:** {latest['question']} &nbsp;·&nbsp; *{latest['latency']}s*")
        render_result(latest)

        # History
        if len(st.session_state["history"]) > 1:
            st.divider()
            st.subheader("Query History")
            for past in st.session_state["history"][1:]:
                with st.expander(f"Q: {past['question']} ({past['latency']}s)", expanded=False):
                    render_result(past)


if __name__ == "__main__":
    main()
