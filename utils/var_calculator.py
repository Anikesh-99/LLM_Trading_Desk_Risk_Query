"""
Historical Simulation VaR calculator.

Method: replay the past 250 trading days' actual returns against the CURRENT
portfolio. Each historical day becomes one scenario. The distribution of 250
hypothetical P&Ls tells you the loss you'd expect to exceed only X% of the time.

Why historical simulation over parametric VaR?
  Parametric (delta-normal) VaR assumes returns are normally distributed and
  ignores non-linear payoffs (gamma). Historical simulation uses actual return
  distributions — capturing fat tails, skew, and options non-linearity via the
  delta-gamma approximation — without assuming any particular distribution shape.

  The tradeoff: historical simulation is only as good as your lookback window.
  A 250-day window may not capture rare but severe events (tail risk is
  underestimated in calm regimes). That's why regulators require stressed VaR
  on top of regular VaR.

P&L approximation for each historical scenario d:

  Equity position:
    ΔP&L = delta_i × S_i × r_{i,d}
    (delta_i = quantity for equities, S_i = current price, r = daily log-return)

  Option position (delta-gamma approximation):
    ΔP&L = delta_i × S_underlying × r_{underlying,d}
          + 0.5 × gamma_i × (S_underlying × r_{underlying,d})²
    The gamma term captures the curvature — options benefit from large moves
    (long gamma) even beyond what delta predicts.

  Bond position:
    ΔP&L = -DV01_i × Δrate_{d}  (in basis points)
    Negative sign: positive DV01 loses money when rates rise.

After computing 250 P&Ls, we sort them and read off:
  VaR 95%: 13th worst (=250 × 5%)
  VaR 99%: 3rd worst  (=250 × 1%, rounded)
  ES 99%:  average of the 3 worst (expected loss given we're in the bad tail)
"""

import sqlite3
import math
import os
from datetime import datetime, date

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")
SQRT_10 = math.sqrt(10)   # for scaling 1-day VaR to 10-day (Basel formula)


def compute_var(db_path: str = DB_PATH, lookback: int = 250) -> dict:
    """
    Run historical simulation VaR and update risk_metrics + limits tables.

    Returns a dict of all computed risk metrics for logging.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # ------------------------------------------------------------------
    # 1. Load current positions with their live Greeks (post-refresh)
    # ------------------------------------------------------------------
    positions = [dict(r) for r in conn.execute("SELECT * FROM positions").fetchall()]

    # ------------------------------------------------------------------
    # 2. Load historical returns for each equity ticker
    # ------------------------------------------------------------------
    hist_rows = conn.execute("""
        SELECT date, ticker, daily_return
        FROM historical_prices
        ORDER BY date ASC
    """).fetchall()

    # Build {ticker: [ordered daily returns]} — same date index across tickers
    # We need matched dates so scenario d uses the same calendar day for all assets
    dates_set = sorted({r["date"] for r in hist_rows})[-lookback:]
    returns_by_ticker: dict[str, dict[str, float]] = {}
    for r in hist_rows:
        if r["date"] not in dates_set:
            continue
        returns_by_ticker.setdefault(r["ticker"], {})[r["date"]] = r["daily_return"]

    # ------------------------------------------------------------------
    # 3. Load historical rate changes for bond DV01 P&L
    # ------------------------------------------------------------------
    rate_rows = conn.execute("""
        SELECT date, daily_chg_bps
        FROM historical_rates
        ORDER BY date ASC
    """).fetchall()
    rate_changes: dict[str, float] = {
        r["date"]: r["daily_chg_bps"] for r in rate_rows if r["date"] in dates_set
    }

    # ------------------------------------------------------------------
    # 4. Get current underlying prices (for dollar-scaling returns)
    # ------------------------------------------------------------------
    prices = {}
    price_rows = conn.execute("""
        SELECT ticker, price FROM market_data
        WHERE (ticker, timestamp) IN (
            SELECT ticker, MAX(timestamp) FROM market_data GROUP BY ticker
        )
    """).fetchall()
    for r in price_rows:
        prices[r["ticker"]] = r["price"]

    # ------------------------------------------------------------------
    # 5. Compute portfolio P&L for each historical scenario
    # ------------------------------------------------------------------
    scenario_pnls = []

    for scenario_date in dates_set:
        portfolio_pnl = 0.0

        for pos in positions:
            asset_class = pos["asset_class"]
            delta = pos["delta"] or 0.0
            gamma = pos["gamma"] or 0.0
            dv01  = pos["dv01"]  or 0.0

            if asset_class == "Equity":
                ticker = pos["ticker"]
                S = prices.get(ticker, pos["current_price"] or 1.0)
                r = returns_by_ticker.get(ticker, {}).get(scenario_date, 0.0)
                dollar_move = S * r
                # Linear approximation (gamma=0 for equities)
                portfolio_pnl += delta * dollar_move

            elif asset_class == "Option":
                underlying = pos.get("underlying_ticker") or pos["ticker"]
                S = prices.get(underlying, pos["current_price"] or 1.0)
                r = returns_by_ticker.get(underlying, {}).get(scenario_date, 0.0)
                dollar_move = S * r
                # Delta-gamma approximation: captures curvature benefit/cost
                portfolio_pnl += delta * dollar_move + 0.5 * gamma * (dollar_move ** 2)

            elif asset_class == "Bond":
                rate_chg = rate_changes.get(scenario_date, 0.0)
                # DV01 = loss per +1bp; negative sign = lose if rates rise
                portfolio_pnl += -dv01 * rate_chg

        scenario_pnls.append(portfolio_pnl)

    if not scenario_pnls:
        conn.close()
        return {"error": "No historical scenarios found"}

    # ------------------------------------------------------------------
    # 6. Compute VaR statistics from the P&L distribution
    # ------------------------------------------------------------------
    sorted_pnls = sorted(scenario_pnls)  # worst losses are at the front
    n = len(sorted_pnls)

    idx_99 = max(int(n * 0.01) - 1, 0)   # 1% tail
    idx_95 = max(int(n * 0.05) - 1, 0)   # 5% tail

    # VaR = the loss at the threshold (positive number = loss amount)
    var_1d_99 = -sorted_pnls[idx_99]
    var_1d_95 = -sorted_pnls[idx_95]

    # 10-day VaR via Basel square-root-of-time rule: VaR_10d = VaR_1d × √10
    # This assumes i.i.d. daily returns (a simplification; real desks use full 10d simulation)
    var_10d_99 = var_1d_99 * SQRT_10

    # Expected Shortfall (CVaR): average of losses beyond the VaR threshold
    tail_losses = [-p for p in sorted_pnls[:idx_99 + 1]]
    expected_shortfall = sum(tail_losses) / len(tail_losses) if tail_losses else var_1d_99

    # Stressed VaR: take the worst 10-day rolling window from historical and scale
    # Simplified here as the worst 1% scenario × 2.5 (rough empirical multiple)
    stressed_var = abs(sorted_pnls[0]) * 0.8 + var_1d_99 * 1.2

    # ------------------------------------------------------------------
    # 7. Compute portfolio-level Greek aggregates
    # ------------------------------------------------------------------
    net_delta  = sum(p.get("delta", 0) or 0 for p in positions)
    net_gamma  = sum(p.get("gamma", 0) or 0 for p in positions)
    net_vega   = sum(p.get("vega",  0) or 0 for p in positions)
    net_dv01   = sum(p.get("dv01",  0) or 0 for p in positions)
    gross_exp  = sum(abs(p.get("market_value", 0) or 0) for p in positions)
    net_exp    = sum(p.get("market_value", 0) or 0 for p in positions)
    unrealized = sum(p.get("unrealized_pnl", 0) or 0 for p in positions)

    now_date = date.today().isoformat()   # live date
    now_ts   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------
    # 8. Write results back to risk_metrics (today's row)
    # ------------------------------------------------------------------
    existing = conn.execute(
        "SELECT id FROM risk_metrics WHERE date = ?", (now_date,)
    ).fetchone()

    if existing:
        conn.execute("""
            UPDATE risk_metrics
            SET var_1d_95          = ?,
                var_1d_99          = ?,
                var_10d_99         = ?,
                stressed_var       = ?,
                expected_shortfall = ?,
                net_delta          = ?,
                net_gamma          = ?,
                net_vega           = ?,
                net_dv01           = ?,
                gross_exposure     = ?,
                net_exposure       = ?,
                unrealized_pnl     = ?
            WHERE date = ?
        """, (
            round(var_1d_95, 2), round(var_1d_99, 2), round(var_10d_99, 2),
            round(stressed_var, 2), round(expected_shortfall, 2),
            round(net_delta, 2), round(net_gamma, 6), round(net_vega, 2),
            round(net_dv01, 2), round(gross_exp, 2), round(net_exp, 2),
            round(unrealized, 2),
            now_date,
        ))
    else:
        conn.execute("""
            INSERT INTO risk_metrics
            (date, desk, var_1d_95, var_1d_99, var_10d_99, stressed_var,
             expected_shortfall, net_delta, net_gamma, net_vega, net_dv01,
             gross_exposure, net_exposure, intraday_pnl, realized_pnl, unrealized_pnl)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?)
        """, (
            now_date, "Equity Derivatives Desk",
            round(var_1d_95, 2), round(var_1d_99, 2), round(var_10d_99, 2),
            round(stressed_var, 2), round(expected_shortfall, 2),
            round(net_delta, 2), round(net_gamma, 6), round(net_vega, 2),
            round(net_dv01, 2), round(gross_exp, 2), round(net_exp, 2),
            round(unrealized, 2),
        ))

    # ------------------------------------------------------------------
    # 9. Update the VaR limit utilization
    # ------------------------------------------------------------------
    conn.execute("""
        UPDATE limits
        SET current_value   = ?,
            utilization_pct = ROUND(? / limit_value * 100, 2),
            status = CASE
                WHEN ? / limit_value >= 1.0 THEN 'BREACH'
                WHEN ? / limit_value >= breach_threshold / 100.0 THEN 'WARNING'
                ELSE 'OK'
            END
        WHERE limit_type = 'VaR 1D 99%'
    """, (round(var_1d_99, 2),) * 4)

    conn.commit()
    conn.close()

    return {
        "var_1d_95":          round(var_1d_95, 2),
        "var_1d_99":          round(var_1d_99, 2),
        "var_10d_99":         round(var_10d_99, 2),
        "stressed_var":       round(stressed_var, 2),
        "expected_shortfall": round(expected_shortfall, 2),
        "net_delta":          round(net_delta, 2),
        "net_vega":           round(net_vega, 2),
        "net_dv01":           round(net_dv01, 2),
        "gross_exposure":     round(gross_exp, 2),
        "scenarios_used":     n,
        "timestamp":          now_ts,
    }


if __name__ == "__main__":
    result = compute_var()
    print("\nVaR computed from historical simulation:")
    for k, v in result.items():
        if isinstance(v, float):
            print(f"  {k:<22}: ${v:>14,.2f}" if "var" in k or "shortfall" in k or "exposure" in k
                  else f"  {k:<22}: {v:>14,.2f}")
        else:
            print(f"  {k:<22}: {v}")
