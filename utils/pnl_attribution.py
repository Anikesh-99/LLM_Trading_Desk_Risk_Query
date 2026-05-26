"""
P&L Attribution (P&L Explain).

Every morning a trading desk produces a P&L explain: a decomposition that
answers "Our book made $X today — where did that come from?"

The decomposition:
  Total P&L = Delta P&L + Gamma P&L + Vega P&L + Theta P&L + Residual

Each term is a Greek multiplied by how much its input moved:

  Delta P&L  = Σ  delta_i  × ΔS_i
               (price moves, the dominant driver for directional books)

  Gamma P&L  = Σ  ½ × gamma_i × (ΔS_i)²
               (curvature benefit: long-gamma positions profit from large moves
               MORE than delta predicts, short-gamma lose MORE than delta predicts)

  Vega P&L   = Σ  vega_i × Δσ_i    [in vol-points]
               (vol-of-vol: our net long-vega book profits when markets get scared)

  Theta P&L  = Σ  theta_i × 1 day
               (time decay: the daily cost of owning options; always negative
               for long options, always positive for short options)

  Residual   = Actual P&L − (Delta + Gamma + Vega + Theta)
               (model error, higher-order Greeks, dividends, borrowing costs, etc.)

A large residual is a RED FLAG — it means our Greeks are stale, our vol model
is wrong, or there's an unmodelled risk factor. Monitoring the residual is
itself a risk management discipline called "P&L explain quality."

Why this matters in practice:
  If the desk made $500K but Delta P&L = +$800K and Theta P&L = -$200K and
  Vega P&L = -$100K, you know the gain was driven entirely by delta (price
  movement), not by the vol positions you thought were your edge. This tells
  the risk team whether the desk is actually running the book they claim to run.
"""

import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")
TODAY = __import__("datetime").date.today().isoformat()   # live date


def _get_price_changes(conn: sqlite3.Connection) -> dict[str, dict]:
    """
    For each ticker: fetch the opening price and current price from market_data.
    Returns {ticker: {open: float, current: float, delta_s: float}}
    """
    # Open price = first intraday snapshot (market open 09:30)
    open_rows = conn.execute("""
        SELECT ticker, open_price, price
        FROM market_data
        WHERE timestamp LIKE ?
          AND (ticker, timestamp) IN (
              SELECT ticker, MIN(timestamp)
              FROM market_data
              WHERE timestamp LIKE ?
              GROUP BY ticker
          )
    """, (f"{TODAY}%", f"{TODAY}%")).fetchall()

    # Current price = latest snapshot
    current_rows = conn.execute("""
        SELECT ticker, price
        FROM market_data
        WHERE (ticker, timestamp) IN (
            SELECT ticker, MAX(timestamp) FROM market_data GROUP BY ticker
        )
    """).fetchall()

    current_map = {r[0]: r[1] for r in current_rows}

    result = {}
    for ticker, open_price, _ in open_rows:
        current = current_map.get(ticker, open_price)
        result[ticker] = {
            "open":    open_price,
            "current": current,
            "delta_s": current - open_price,
        }
    return result


def _get_vol_changes(conn: sqlite3.Connection) -> dict[str, float]:
    """
    For each option ticker: compute Δσ = current IV − opening IV (in vol-points).
    Returns {option_ticker: delta_vol_pp}
    """
    open_rows = conn.execute("""
        SELECT ticker, implied_vol
        FROM market_data
        WHERE implied_vol IS NOT NULL
          AND timestamp LIKE ?
          AND (ticker, timestamp) IN (
              SELECT ticker, MIN(timestamp)
              FROM market_data
              WHERE timestamp LIKE ? AND implied_vol IS NOT NULL
              GROUP BY ticker
          )
    """, (f"{TODAY}%", f"{TODAY}%")).fetchall()

    current_rows = conn.execute("""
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

    open_map    = {r[0]: r[1] for r in open_rows}
    current_map = {r[0]: r[1] for r in current_rows}

    delta_vols = {}
    for ticker in set(open_map) | set(current_map):
        open_iv    = open_map.get(ticker, 0)
        current_iv = current_map.get(ticker, open_iv)
        # Convert to vol-points (×100): vega is reported per 1pp move
        delta_vols[ticker] = (current_iv - open_iv) * 100
    return delta_vols


def compute(db_path: str = DB_PATH) -> dict:
    """
    Compute intraday P&L attribution for every position and write to the
    pnl_attribution table.

    Returns portfolio-level aggregates for logging.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    positions   = [dict(r) for r in conn.execute("SELECT * FROM positions").fetchall()]
    price_chgs  = _get_price_changes(conn)
    vol_chgs    = _get_vol_changes(conn)

    # Get today's rate change (for bond DV01 attribution)
    rate_row = conn.execute(
        "SELECT daily_chg_bps FROM historical_rates WHERE date = ? LIMIT 1",
        (TODAY,)
    ).fetchone()
    rate_chg_bps = rate_row[0] if rate_row else 0.0

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Clear today's attribution rows before rewriting
    conn.execute("DELETE FROM pnl_attribution WHERE date = ?", (TODAY,))

    totals = dict(delta=0.0, gamma=0.0, vega=0.0, theta=0.0, attributed=0.0)

    for pos in positions:
        ticker      = pos["ticker"]
        asset_class = pos["asset_class"]
        delta = pos.get("delta") or 0.0
        gamma = pos.get("gamma") or 0.0
        vega  = pos.get("vega")  or 0.0
        theta = pos.get("theta") or 0.0
        dv01  = pos.get("dv01")  or 0.0

        delta_pnl = gamma_pnl = vega_pnl = theta_pnl = 0.0

        if asset_class == "Equity":
            info = price_chgs.get(ticker, {})
            ds = info.get("delta_s", 0.0)
            delta_pnl = delta * ds
            # Equities have no gamma, vega, theta

        elif asset_class == "Option":
            underlying = pos.get("underlying_ticker") or ticker
            info = price_chgs.get(underlying, {})
            ds   = info.get("delta_s", 0.0)

            delta_pnl = delta * ds
            gamma_pnl = 0.5 * gamma * (ds ** 2)
            vega_pnl  = vega * vol_chgs.get(ticker, 0.0)
            theta_pnl = theta    # theta is already $/day

        elif asset_class == "Bond":
            # DV01 P&L: positive DV01 loses when rates rise
            delta_pnl = -dv01 * rate_chg_bps

        attributed = delta_pnl + gamma_pnl + vega_pnl + theta_pnl

        # Residual: actual unrealised P&L change vs Greek-attributed P&L
        # (actual_pnl is approximate here — a real system would use prev-close marks)
        actual_pnl = pos.get("unrealized_pnl") or 0.0
        residual   = actual_pnl - attributed

        conn.execute("""
            INSERT INTO pnl_attribution
              (date, ticker, asset_class,
               delta_pnl, gamma_pnl, vega_pnl, theta_pnl,
               total_attributed, residual, timestamp)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (
            TODAY, ticker, asset_class,
            round(delta_pnl, 2), round(gamma_pnl, 2),
            round(vega_pnl, 2),  round(theta_pnl, 2),
            round(attributed, 2), round(residual, 2),
            now_ts,
        ))

        totals["delta"]      += delta_pnl
        totals["gamma"]      += gamma_pnl
        totals["vega"]       += vega_pnl
        totals["theta"]      += theta_pnl
        totals["attributed"] += attributed

    conn.commit()
    conn.close()

    return {k: round(v, 2) for k, v in totals.items()}
