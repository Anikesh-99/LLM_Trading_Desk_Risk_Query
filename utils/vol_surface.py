"""
Parametric implied volatility surface (vol smile model).

Real options don't trade at a single flat IV. The market prices different
strikes at different implied vols — a phenomenon called the "vol smile" or
"vol skew." This module implements the simplest parametric model that captures
the two most important features:

  1. Skew: OTM puts trade at HIGHER IV than ATM (market prices crash risk)
  2. Convexity: both deep OTM puts AND deep OTM calls trade above ATM (smile shape)

The model:
  σ(K) = σ_ATM + skew × k + convexity × k²
  where k = log(K/S) is the log-moneyness

  k < 0 → OTM put  (K < S)
  k = 0 → ATM      (K = S)
  k > 0 → OTM call (K > S)

  Skew is typically negative (e.g., -0.15):
    → For OTM puts: k < 0, skew × k > 0  → IV increases ✓
    → For OTM calls: k > 0, skew × k < 0  → IV decreases slightly

  Convexity is positive (e.g., 0.12):
    → k² is always positive → both tails trade above ATM (the "smile")

Why this matters for Greeks:
  Our previous flat-vol assumption priced ALL AAPL options at 25% IV.
  In reality, AAPL 20-delta puts might trade at 31% IV — using 25% for their
  vega and delta is materially wrong. The surface-derived IV fixes this.

Example for SPY (famous for extreme skew due to portfolio hedging demand):
  ATM:      15% IV
  5% OTM put: k = log(0.95) ≈ -0.051 → σ = 15% + (-0.20 × -0.051) + ... ≈ 16%
  10% OTM put: k ≈ -0.105 → σ ≈ 17.3%
  10% OTM call: k ≈ +0.095 → σ ≈ 13.6%
This is the "skew" — protective puts are expensive because everyone wants them.
"""

import math
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "trading_desk.db")

# In-memory cache: {underlying: (atm_vol, skew, convexity)}
# Avoids a DB round-trip on every Greek computation
_cache: dict[str, tuple[float, float, float]] = {}


def _load_params(underlying: str, db_path: str) -> tuple[float, float, float]:
    """Load vol surface params from DB, with in-memory caching."""
    if underlying in _cache:
        return _cache[underlying]

    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT atm_vol, skew, convexity FROM vol_params WHERE underlying = ?",
        (underlying,)
    ).fetchone()
    conn.close()

    if row is None:
        # Fallback: flat 25% vol, no smile
        params = (0.25, 0.0, 0.0)
    else:
        params = tuple(row)

    _cache[underlying] = params
    return params


def get_vol(S: float, K: float, underlying: str,
            db_path: str = DB_PATH) -> float:
    """
    Return the smile-adjusted implied volatility for a given strike.

    Parameters
    ----------
    S          : current underlying price
    K          : option strike price
    underlying : the underlying ticker (e.g. 'AAPL', 'SPY')
    db_path    : path to the SQLite database containing vol_params

    Returns
    -------
    Implied volatility as a decimal (e.g. 0.28 for 28%)
    """
    if S <= 0 or K <= 0:
        return 0.25

    atm_vol, skew, convexity = _load_params(underlying, db_path)
    k = math.log(K / S)
    vol = atm_vol + skew * k + convexity * k ** 2

    return max(vol, 0.05)   # floor at 5% — can't have negative vol


def invalidate_cache():
    """Call this if vol_params table is updated intraday."""
    _cache.clear()
