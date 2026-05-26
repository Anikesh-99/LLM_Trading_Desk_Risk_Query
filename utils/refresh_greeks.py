"""
Refreshes Greeks and market values in the positions table using live market data.

This simulates what a real risk engine does: it wakes up on each price tick,
recomputes sensitivities using Black-Scholes, and writes results back to the
risk database. Traders and risk managers query the database and always see
current Greeks, not stale ones from when the position was opened.

Call this:
  - At app startup (so Greeks are fresh)
  - After any intraday market data update
  - On demand when a user asks for current Greeks

In production this runs continuously (event-driven on price feeds),
but for our system a manual refresh is sufficient.
"""

import sqlite3
import os
from datetime import datetime, date

from utils.greeks import compute_all_greeks, RISK_FREE_RATE
from utils.vol_surface import get_vol

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")
TODAY = date.today()   # live date — updated every run
CONTRACT_SIZE = 100   # standard equity option: 1 contract = 100 shares


def _get_latest_prices(conn: sqlite3.Connection) -> dict[str, float]:
    """
    Fetch the most recent price for every ticker in market_data.
    Returns {ticker: price}.
    """
    rows = conn.execute("""
        SELECT ticker, price
        FROM market_data
        WHERE (ticker, timestamp) IN (
            SELECT ticker, MAX(timestamp)
            FROM market_data
            GROUP BY ticker
        )
    """).fetchall()
    return {row[0]: row[1] for row in rows}


def _get_latest_ivs(conn: sqlite3.Connection) -> dict[str, float]:
    """
    Fetch the most recent implied_vol for every option ticker in market_data.
    implied_vol is NULL for equity tickers — only populated for options.
    Returns {option_ticker: implied_vol}.
    """
    rows = conn.execute("""
        SELECT ticker, implied_vol
        FROM market_data
        WHERE implied_vol IS NOT NULL
          AND (ticker, timestamp) IN (
            SELECT ticker, MAX(timestamp)
            FROM market_data
            WHERE implied_vol IS NOT NULL
            GROUP BY ticker
          )
    """).fetchall()
    return {row[0]: row[1] for row in rows}


def _time_to_expiry(expiry_date_str: str) -> float:
    """
    Convert an expiry date string to years remaining (T in Black-Scholes).
    Returns 0.0001 minimum to avoid divide-by-zero on expiry day.
    """
    expiry = date.fromisoformat(expiry_date_str)
    days_remaining = (expiry - TODAY).days
    return max(days_remaining / 365.0, 0.0001)


def refresh(db_path: str = DB_PATH) -> dict:
    """
    Recompute and write Greeks for all positions.

    For options:   full Black-Scholes recomputation using live S and IV
    For equities:  delta = quantity (linear), market value = qty × live price
    For bonds:     DV01 held constant (changes only with large yield moves)

    Returns a summary dict for logging/display.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    prices = _get_latest_prices(conn)
    ivs    = _get_latest_ivs(conn)

    positions = conn.execute(
        "SELECT * FROM positions"
    ).fetchall()

    updated_options  = 0
    updated_equities = 0
    skipped          = 0
    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for pos in positions:
        pos = dict(pos)

        if pos["asset_class"] == "Option":
            underlying_ticker = pos.get("underlying_ticker")
            strike            = pos.get("strike")
            expiry_date       = pos.get("expiry_date")
            option_type       = pos.get("option_type")

            # Skip if contract parameters weren't stored (legacy rows)
            if not all([underlying_ticker, strike, expiry_date, option_type]):
                skipped += 1
                continue

            S = prices.get(underlying_ticker)
            if S is None:
                skipped += 1
                continue

            T = _time_to_expiry(expiry_date)

            # IV priority: real market IV (written by market_feed) > vol surface model
            # When yfinance has fetched a real IV, use it — it reflects actual supply/demand
            # for that specific strike (earnings premium, put skew, etc.).
            # Fall back to the parametric vol surface when live IV is unavailable.
            real_iv = ivs.get(pos["ticker"])
            if real_iv and real_iv > 0.01:
                sigma = real_iv
            else:
                sigma = get_vol(S=S, K=strike, underlying=underlying_ticker,
                                db_path=db_path)

            qty = pos["quantity"]   # number of contracts (can be negative = short)

            greeks = compute_all_greeks(
                S=S, K=strike, T=T, sigma=sigma,
                option_type=option_type,
                num_contracts=int(qty),
                contract_size=CONTRACT_SIZE,
                r=RISK_FREE_RATE,
            )

            new_price       = greeks["price"]
            new_mkt_val     = qty * CONTRACT_SIZE * new_price
            new_unrealized  = qty * CONTRACT_SIZE * (new_price - pos["avg_cost"])

            conn.execute("""
                UPDATE positions
                SET current_price  = ?,
                    market_value   = ?,
                    unrealized_pnl = ?,
                    delta          = ?,
                    gamma          = ?,
                    vega           = ?,
                    theta          = ?,
                    last_updated   = ?
                WHERE id = ?
            """, (
                round(new_price, 6),
                round(new_mkt_val, 2),
                round(new_unrealized, 2),
                greeks["delta"],
                greeks["gamma"],
                greeks["vega"],
                greeks["theta"],
                now_ts,
                pos["id"],
            ))
            updated_options += 1

        elif pos["asset_class"] == "Equity":
            ticker = pos["ticker"]
            S = prices.get(ticker)
            if S is None:
                skipped += 1
                continue

            qty = pos["quantity"]
            new_mkt_val    = qty * S
            new_unrealized = qty * (S - pos["avg_cost"])
            # Equity delta is always = quantity (linear instrument, no optionality)
            # Gamma, vega, theta stay 0 for plain equity

            conn.execute("""
                UPDATE positions
                SET current_price  = ?,
                    market_value   = ?,
                    unrealized_pnl = ?,
                    delta          = ?,
                    last_updated   = ?
                WHERE id = ?
            """, (
                round(S, 4),
                round(new_mkt_val, 2),
                round(new_unrealized, 2),
                float(qty),   # delta = shares held
                now_ts,
                pos["id"],
            ))
            updated_equities += 1

        # Bonds: DV01 is a function of yield level, not price directly.
        # For our simulation we hold DV01 constant — a simplification that's
        # reasonable because DV01 changes much more slowly than equity Greeks.

    conn.commit()
    conn.close()

    # Recompute VaR (must run after Greeks are written)
    from utils.var_calculator import compute_var
    var_result = compute_var(db_path)

    # Compute P&L attribution (Greeks × market moves)
    from utils.pnl_attribution import compute as compute_pnl
    pnl_result = compute_pnl(db_path)

    # Update VaR backtest exception table
    from utils.var_backtest import update as update_backtest
    backtest_result = update_backtest(db_path)

    return {
        "updated_options":  updated_options,
        "updated_equities": updated_equities,
        "skipped":          skipped,
        "timestamp":        now_ts,
        "var":              var_result,
        "pnl_attribution":  pnl_result,
        "var_backtest":     backtest_result,
    }


if __name__ == "__main__":
    result = refresh()
    print(f"Greeks refreshed at {result['timestamp']}")
    print(f"  Options updated:  {result['updated_options']}")
    print(f"  Equities updated: {result['updated_equities']}")
    print(f"  Skipped:          {result['skipped']}")
    var = result.get("var", {})
    print(f"\nVaR recomputed from {var.get('scenarios_used', 0)} historical scenarios:")
    print(f"  VaR 1D 95%:  ${var.get('var_1d_95', 0):>12,.0f}")
    print(f"  VaR 1D 99%:  ${var.get('var_1d_99', 0):>12,.0f}")
    print(f"  VaR 10D 99%: ${var.get('var_10d_99', 0):>12,.0f}")
    print(f"  Exp. Shortfall: ${var.get('expected_shortfall', 0):>10,.0f}")
