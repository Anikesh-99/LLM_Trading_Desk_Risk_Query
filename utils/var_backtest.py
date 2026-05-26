"""
VaR Backtesting — model validation via exception counting.

Backtesting is how risk teams (and regulators) verify that a VaR model is
actually working. The procedure is simple:

  For each trading day d:
    1. Take yesterday's predicted VaR (the loss we said we'd exceed only 1% of days)
    2. Compare against today's realized P&L
    3. If realized loss > predicted VaR → "exception" (the model was wrong)

Over a 250-day window, a correct 99% VaR model should produce:
  Expected exceptions = 250 × 1% = 2.5 ≈ 2–3 exceptions

Basel III Traffic-Light Framework:
  0–4 exceptions  → Green  zone  (model is sound)
  5–9 exceptions  → Yellow zone  (model under scrutiny; capital add-on possible)
  10+ exceptions  → Red    zone  (model rejected; must recalibrate; large capital add-on)

Why backtesting matters beyond compliance:
  VaR exceptions tell you WHERE your model fails. If exceptions cluster during
  high-vol periods, your model underestimates tail risk in crises (a known
  flaw of historical simulation using calm lookback windows). If exceptions
  are random, the model is statistically sound but may still need recalibration.

  The "exception clustering" test (Christoffersen test) is used to detect
  whether exceptions are independent or bunched — bunched exceptions indicate
  the model is slow to react to changing volatility regimes.

Residual monitoring (complement to backtesting):
  Separately, the P&L attribution residual should be small (<10% of total P&L).
  A large residual indicates missing risk factors or stale Greeks — a model
  risk warning distinct from VaR exceptions but equally important.
"""

import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")

# Basel exception thresholds for a 250-day window
YELLOW_THRESHOLD = 5
RED_THRESHOLD    = 10


def update(db_path: str = DB_PATH) -> dict:
    """
    Compute VaR exceptions across all dates in risk_metrics and write
    results to the var_backtest table.

    Logic:
      - For each date d (after the first), check:
          Is realized P&L on day d < −VaR predicted at end of day d−1?
      - Count cumulative exceptions and assign Basel zone.

    Returns summary statistics.
    """
    conn = sqlite3.connect(db_path)

    # Pull all historical daily risk metrics, ordered chronologically
    metrics = conn.execute("""
        SELECT date, var_1d_99, intraday_pnl
        FROM risk_metrics
        ORDER BY date ASC
    """).fetchall()

    conn.execute("DELETE FROM var_backtest")

    n_exceptions = 0
    rows_written = 0

    for i in range(1, len(metrics)):
        date          = metrics[i][0]
        predicted_var = metrics[i - 1][1]   # yesterday's VaR forecast
        realized_pnl  = metrics[i][2]       # today's actual P&L

        # An exception: we lost MORE than VaR predicted
        is_exception = 1 if (realized_pnl is not None
                              and predicted_var is not None
                              and realized_pnl < -predicted_var) else 0
        n_exceptions += is_exception

        # Basel zone based on cumulative exception count
        if n_exceptions < YELLOW_THRESHOLD:
            status = "GREEN"
        elif n_exceptions < RED_THRESHOLD:
            status = "YELLOW"
        else:
            status = "RED"

        conn.execute("""
            INSERT INTO var_backtest
              (date, predicted_var_99, realized_pnl,
               is_exception, cumulative_exceptions, status)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            date,
            round(predicted_var, 2) if predicted_var else None,
            round(realized_pnl, 2)  if realized_pnl  else None,
            is_exception,
            n_exceptions,
            status,
        ))
        rows_written += 1

    conn.commit()
    conn.close()

    return {
        "dates_tested":  rows_written,
        "exceptions":    n_exceptions,
        "exception_rate": round(n_exceptions / rows_written * 100, 1) if rows_written else 0,
        "basel_status":  ("GREEN" if n_exceptions < YELLOW_THRESHOLD
                          else "YELLOW" if n_exceptions < RED_THRESHOLD
                          else "RED"),
    }
