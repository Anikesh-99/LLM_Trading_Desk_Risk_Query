"""
Live market data feed via yfinance.

Pulls four types of data from Yahoo Finance and writes them into the SQLite
trading database, replacing the synthetic data seeded by seed_database.py.

Four feed functions:
  fetch_intraday_prices  — 5-minute bars for equities; populates market_data
  fetch_options_iv       — real implied vols from live options chains; written
                           as option-ticker rows in market_data so refresh_greeks
                           can read them in place of the vol surface model
  fetch_historical_prices— 1-year daily closes + log returns; replaces
                           historical_prices (used by VaR simulation)
  fetch_historical_rates — 10-year Treasury yield history via ^TNX; replaces
                           historical_rates (used by bond VaR)

Why yfinance over a paid feed?
  For a university project / demo, yfinance hits the same Yahoo Finance endpoint
  that millions of retail traders use. Data is 15-min delayed for equities, but
  options IVs and historical closes are accurate enough for educational VaR and
  Greeks calculations. Production systems would swap this for Bloomberg/Refinitiv.

How we handle missing data:
  Yahoo Finance occasionally returns empty DataFrames for illiquid tickers or
  outside market hours. Every fetch function is written defensively: it skips
  tickers that return no data and logs a warning rather than crashing.
"""

import sqlite3
import math
import os
import warnings
from datetime import date, datetime, timedelta

# Suppress noisy yfinance deprecation warnings
warnings.filterwarnings("ignore", category=FutureWarning, module="yfinance")

try:
    import yfinance as yf
    _YF_AVAILABLE = True
except ImportError:
    _YF_AVAILABLE = False
    print("WARNING: yfinance not installed. Run: pip install yfinance")

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")

# Equity tickers whose intraday prices we track
EQUITY_TICKERS = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META",
    "NVDA", "TSLA", "JPM", "BAC", "GS", "MS", "SPY", "QQQ",
]

# 10-year Treasury yield (Yahoo Finance symbol)
TNX_SYMBOL = "^TNX"


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _log_return(prev: float, curr: float) -> float:
    """Log return ln(curr/prev). Returns 0 if either price is non-positive."""
    if prev > 0 and curr > 0:
        return math.log(curr / prev)
    return 0.0


# ---------------------------------------------------------------------------
# 1. Intraday prices (5-minute bars → market_data table)
# ---------------------------------------------------------------------------

def fetch_intraday_prices(db_path: str = DB_PATH) -> dict:
    """
    Pull today's intraday 5-minute bars for every equity ticker.

    Writes one row per timestamp per ticker into market_data, replacing any
    existing rows for today. Also computes pct_change vs the first bar
    (market open) so SQL queries can easily show intraday moves.

    Why 5-minute bars?
      Granular enough to show meaningful intraday moves in a demo. Finer
      resolution (tick data) would require a paid feed and complex storage.

    Market hours note:
      Yahoo Finance returns empty data outside RTH (09:30–16:00 ET). The
      function falls back gracefully — the DB keeps its previous synthetic
      data and we don't crash the app.

    Returns: {"rows_written": int, "tickers_fetched": int, "errors": [str]}
    """
    if not _YF_AVAILABLE:
        return {"rows_written": 0, "tickers_fetched": 0, "errors": ["yfinance not installed"]}

    conn = sqlite3.connect(db_path)
    today_str = date.today().isoformat()
    rows_written = 0
    tickers_ok = 0
    errors = []

    for ticker in EQUITY_TICKERS:
        try:
            tk = yf.Ticker(ticker)
            # period="1d" + interval="5m" gives today's intraday bars
            hist = tk.history(period="1d", interval="5m")

            if hist.empty:
                errors.append(f"{ticker}: no intraday data (market closed or pre-market)")
                continue

            # Delete today's existing rows for this ticker before reinserting
            conn.execute(
                "DELETE FROM market_data WHERE ticker=? AND timestamp LIKE ?",
                (ticker, f"{today_str}%"),
            )

            open_price = float(hist["Open"].iloc[0])

            for ts, row in hist.iterrows():
                # yfinance returns tz-aware timestamps; convert to local naive string
                ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
                price = float(row["Close"])
                pct_change = (price - open_price) / open_price * 100 if open_price else 0.0
                spread = price * 0.0002   # simulate a 2bp bid-ask spread

                conn.execute("""
                    INSERT INTO market_data
                      (timestamp, ticker, price, open_price, high, low,
                       bid, ask, volume, implied_vol, pct_change)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """, (
                    ts_str,
                    ticker,
                    round(price, 4),
                    round(open_price, 4),
                    round(float(row["High"]), 4),
                    round(float(row["Low"]), 4),
                    round(price - spread / 2, 4),
                    round(price + spread / 2, 4),
                    int(row["Volume"]),
                    round(pct_change, 4),
                ))
                rows_written += 1

            tickers_ok += 1

        except Exception as e:
            errors.append(f"{ticker}: {e}")

    conn.commit()
    conn.close()
    return {"rows_written": rows_written, "tickers_fetched": tickers_ok, "errors": errors}


# ---------------------------------------------------------------------------
# 2. Options implied volatility (options chain → market_data for option tickers)
# ---------------------------------------------------------------------------

def fetch_options_iv(db_path: str = DB_PATH) -> dict:
    """
    Pull real implied volatilities from Yahoo Finance options chains.

    For each option position in the database:
      1. Find its underlying ticker and expiry date
      2. Fetch the options chain for that expiry via yfinance
      3. Locate the row nearest to the position's strike price
      4. Write the real IV into market_data as a row for the option ticker

    Why does this matter?
      Our vol surface model uses a parametric smile (σ_ATM + skew×log(K/S)).
      Real market IVs reflect actual supply/demand for each strike — they're
      more accurate, especially around earnings or macro events. When real IVs
      are available, refresh_greeks.py prefers them over the model.

    Expiry format note:
      Yahoo Finance expiry dates must be strings like "2026-05-15". We query
      .options (list of available expiries) and pick the closest one if the
      exact date isn't listed.

    Returns: {"rows_written": int, "options_fetched": int, "errors": [str]}
    """
    if not _YF_AVAILABLE:
        return {"rows_written": 0, "options_fetched": 0, "errors": ["yfinance not installed"]}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Fetch all option positions
    options = conn.execute("""
        SELECT ticker, underlying_ticker, strike, expiry_date, option_type
        FROM positions
        WHERE asset_class = 'Option'
    """).fetchall()

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_str = date.today().isoformat()
    rows_written = 0
    options_ok = 0
    errors = []

    for opt in options:
        opt = dict(opt)
        opt_ticker    = opt["ticker"]
        underlying    = opt["underlying_ticker"]
        strike        = opt["strike"]
        expiry        = opt["expiry_date"]          # e.g. "2026-05-15"
        option_type   = opt["option_type"].lower()  # "call" or "put"

        try:
            tk = yf.Ticker(underlying)

            # Get available expiry dates from Yahoo
            available_expiries = tk.options
            if not available_expiries:
                errors.append(f"{opt_ticker}: no options listed for {underlying}")
                continue

            # Find the best matching expiry: exact match first, else nearest
            if expiry in available_expiries:
                use_expiry = expiry
            else:
                # Pick closest available expiry to our stored expiry
                target = date.fromisoformat(expiry)
                use_expiry = min(
                    available_expiries,
                    key=lambda d: abs((date.fromisoformat(d) - target).days),
                )

            chain = tk.option_chain(use_expiry)
            df = chain.calls if option_type == "call" else chain.puts

            if df.empty:
                errors.append(f"{opt_ticker}: empty chain for {underlying} {use_expiry}")
                continue

            # Find row nearest to our strike
            df = df.copy()
            df["_dist"] = (df["strike"] - strike).abs()
            nearest = df.loc[df["_dist"].idxmin()]
            iv = float(nearest["impliedVolatility"])   # Yahoo gives IV as a decimal (0.30 = 30%)
            last_price = float(nearest.get("lastPrice", 0)) or None

            # Also grab the underlying's current price for reference
            spot_row = conn.execute("""
                SELECT price FROM market_data
                WHERE ticker = ?
                ORDER BY timestamp DESC LIMIT 1
            """, (underlying,)).fetchone()
            spot_price = spot_row[0] if spot_row else None

            # Delete and reinsert today's IV row for this option ticker
            conn.execute(
                "DELETE FROM market_data WHERE ticker=? AND timestamp LIKE ?",
                (opt_ticker, f"{today_str}%"),
            )

            # bid/ask spread on options is wider — simulate 1% of price
            bid = round((last_price or 0) * 0.99, 4) if last_price else None
            ask = round((last_price or 0) * 1.01, 4) if last_price else None

            conn.execute("""
                INSERT INTO market_data
                  (timestamp, ticker, price, open_price, high, low,
                   bid, ask, volume, implied_vol, pct_change)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """, (
                now_ts,
                opt_ticker,
                round(last_price, 4) if last_price else None,
                round(last_price, 4) if last_price else None,
                None, None,
                bid, ask,
                int(nearest.get("volume", 0) or 0),
                round(iv, 6),
            ))

            rows_written += 1
            options_ok += 1

        except Exception as e:
            errors.append(f"{opt_ticker}: {e}")

    conn.commit()
    conn.close()
    return {"rows_written": rows_written, "options_fetched": options_ok, "errors": errors}


# ---------------------------------------------------------------------------
# 3. Historical equity prices (daily closes → historical_prices table)
# ---------------------------------------------------------------------------

def fetch_historical_prices(db_path: str = DB_PATH, lookback_days: int = 252) -> dict:
    """
    Replace historical_prices with real 1-year daily data from Yahoo Finance.

    The historical_prices table feeds the VaR historical simulation. Using
    real returns (not synthetic correlated GBM) means our VaR reflects actual
    market crises: 2022 rate shock, 2020 COVID crash, etc.

    Log returns are used (not simple returns) because:
      1. They're additive over time: ln(P_T/P_0) = Σ ln(P_t/P_{t-1})
      2. They're symmetric: a +10% and -10% move have equal magnitude
      3. They assume lognormal prices, consistent with Black-Scholes

    We pull lookback_days + 5 calendar days to ensure we get enough trading days
    (markets close ~252 days per year; calendar days ≈ 365).

    Returns: {"rows_written": int, "tickers_fetched": int, "errors": [str]}
    """
    if not _YF_AVAILABLE:
        return {"rows_written": 0, "tickers_fetched": 0, "errors": ["yfinance not installed"]}

    conn = sqlite3.connect(db_path)
    rows_written = 0
    tickers_ok = 0
    errors = []

    # Pull a little extra so after dropping the first row we have ~lookback_days
    end_date   = date.today()
    start_date = end_date - timedelta(days=int(lookback_days * 1.5))

    # Clear table and rewrite from scratch each time
    conn.execute("DELETE FROM historical_prices")

    for ticker in EQUITY_TICKERS:
        try:
            tk = yf.Ticker(ticker)
            hist = tk.history(start=start_date.isoformat(), end=end_date.isoformat(), interval="1d")

            if hist.empty:
                errors.append(f"{ticker}: no historical data")
                continue

            # Keep the most recent `lookback_days` trading days
            hist = hist.tail(lookback_days + 1)   # +1 because first row has no return

            closes = hist["Close"].tolist()
            dates  = [d.strftime("%Y-%m-%d") for d in hist.index]

            for i in range(1, len(closes)):
                log_ret = _log_return(closes[i - 1], closes[i])
                conn.execute(
                    "INSERT INTO historical_prices (date, ticker, close_price, daily_return) VALUES (?,?,?,?)",
                    (dates[i], ticker, round(closes[i], 4), round(log_ret, 8)),
                )
                rows_written += 1

            tickers_ok += 1

        except Exception as e:
            errors.append(f"{ticker}: {e}")

    conn.commit()
    conn.close()
    return {"rows_written": rows_written, "tickers_fetched": tickers_ok, "errors": errors}


# ---------------------------------------------------------------------------
# 4. Historical Treasury rates (^TNX → historical_rates table)
# ---------------------------------------------------------------------------

def fetch_historical_rates(db_path: str = DB_PATH, lookback_days: int = 252) -> dict:
    """
    Replace historical_rates with real 10-year Treasury yield history.

    Yahoo Finance's ^TNX symbol gives the 10-year Treasury yield in percent
    (e.g., 4.30 means 4.30%). We convert to basis points (×100) to match
    our DV01 convention: bond P&L = -DV01 × Δrate_bps.

    Why does bond VaR need rate history?
      Unlike equities (whose risk is in price returns), bond risk lives in
      yield moves. A bond with DV01 = $10,000 loses $10,000 for every 1bp
      rise in rates. Historical rate changes give us the real distribution of
      daily yield moves (fat-tailed, mean-reverting) rather than a simplistic
      Ornstein-Uhlenbeck simulation.

    Returns: {"rows_written": int, "errors": [str]}
    """
    if not _YF_AVAILABLE:
        return {"rows_written": 0, "errors": ["yfinance not installed"]}

    conn = sqlite3.connect(db_path)
    rows_written = 0
    errors = []

    end_date   = date.today()
    start_date = end_date - timedelta(days=int(lookback_days * 1.5))

    try:
        tk = yf.Ticker(TNX_SYMBOL)
        hist = tk.history(start=start_date.isoformat(), end=end_date.isoformat(), interval="1d")

        if hist.empty:
            errors.append("^TNX: no data returned")
            conn.close()
            return {"rows_written": 0, "errors": errors}

        hist = hist.tail(lookback_days + 1)
        closes = hist["Close"].tolist()     # already in percent, e.g. 4.30
        dates  = [d.strftime("%Y-%m-%d") for d in hist.index]

        conn.execute("DELETE FROM historical_rates")

        for i in range(1, len(closes)):
            rate_bps     = round(closes[i] * 100, 2)          # 4.30% → 430 bps
            prev_rate_bps = round(closes[i - 1] * 100, 2)
            daily_chg    = round(rate_bps - prev_rate_bps, 2)  # bps change

            conn.execute(
                "INSERT INTO historical_rates (date, rate_10y_bps, daily_chg_bps) VALUES (?,?,?)",
                (dates[i], rate_bps, daily_chg),
            )
            rows_written += 1

    except Exception as e:
        errors.append(f"^TNX: {e}")

    conn.commit()
    conn.close()
    return {"rows_written": rows_written, "errors": errors}


# ---------------------------------------------------------------------------
# 5. Orchestrator
# ---------------------------------------------------------------------------

def run(db_path: str = DB_PATH, fetch_options: bool = True) -> dict:
    """
    Run all four market data fetches in sequence.

    Called from app.py at startup (via @st.cache_resource) and on demand
    when the user clicks the "🔄 Refresh Live Data" button.

    Order matters:
      1. Intraday prices first (equities need current prices before Greeks)
      2. Options IV second  (needs equity prices to exist for context)
      3. Historical prices  (independent, used by VaR after Greek refresh)
      4. Historical rates   (independent, used by bond VaR)

    After this returns, call utils.refresh_greeks.refresh() to recompute
    Greeks + VaR + P&L attribution using the freshly written market data.

    Returns a combined summary dict suitable for display in the Streamlit sidebar.
    """
    print(f"[market_feed] Starting data fetch at {datetime.now().strftime('%H:%M:%S')}")

    result = {}

    # --- Intraday equity prices ---
    intraday = fetch_intraday_prices(db_path)
    result["intraday"] = intraday
    print(f"  Intraday prices: {intraday['rows_written']} rows for {intraday['tickers_fetched']} tickers")
    if intraday["errors"]:
        for e in intraday["errors"][:3]:   # don't flood the log
            print(f"    WARN: {e}")

    # --- Options implied vols ---
    if fetch_options:
        opts_iv = fetch_options_iv(db_path)
        result["options_iv"] = opts_iv
        print(f"  Options IV:     {opts_iv['rows_written']} rows for {opts_iv['options_fetched']} options")
        if opts_iv["errors"]:
            for e in opts_iv["errors"][:3]:
                print(f"    WARN: {e}")
    else:
        result["options_iv"] = {"rows_written": 0, "options_fetched": 0, "errors": ["skipped"]}

    # --- Historical equity prices ---
    hist_px = fetch_historical_prices(db_path)
    result["historical_prices"] = hist_px
    print(f"  Historical px:  {hist_px['rows_written']} rows for {hist_px['tickers_fetched']} tickers")
    if hist_px["errors"]:
        for e in hist_px["errors"][:3]:
            print(f"    WARN: {e}")

    # --- Historical rates ---
    hist_rates = fetch_historical_rates(db_path)
    result["historical_rates"] = hist_rates
    print(f"  Historical rates: {hist_rates['rows_written']} rows")
    if hist_rates["errors"]:
        for e in hist_rates["errors"][:3]:
            print(f"    WARN: {e}")

    result["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[market_feed] Done at {result['timestamp']}")
    return result


# ---------------------------------------------------------------------------
# CLI entry point (for manual testing)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    result = run()
    print("\n=== Market Feed Summary ===")
    print(f"Intraday rows:    {result['intraday']['rows_written']}")
    print(f"Options IV rows:  {result['options_iv']['rows_written']}")
    print(f"Hist price rows:  {result['historical_prices']['rows_written']}")
    print(f"Hist rate rows:   {result['historical_rates']['rows_written']}")
    all_errors = (
        result["intraday"]["errors"]
        + result["options_iv"]["errors"]
        + result["historical_prices"]["errors"]
        + result["historical_rates"]["errors"]
    )
    if all_errors:
        print(f"\nWarnings/Errors ({len(all_errors)} total):")
        for e in all_errors:
            print(f"  - {e}")
