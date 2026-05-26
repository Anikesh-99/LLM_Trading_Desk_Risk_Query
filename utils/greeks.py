"""
Black-Scholes options pricing and Greeks calculator.

Black-Scholes prices a European option given:
  S     — current underlying price
  K     — strike price
  T     — time to expiry in years (e.g., 30 days = 30/365)
  r     — risk-free interest rate (e.g., 0.043 for 4.3%)
  sigma — implied volatility (e.g., 0.28 for 28%)
  option_type — 'Call' or 'Put'

Why Black-Scholes even though it's simplified?
  BS makes assumptions (no dividends, constant vol, European exercise) that
  don't perfectly hold in practice, but it's the industry-standard benchmark.
  Every options desk uses BS Greeks as their primary sensitivity measure and
  then applies adjustments on top. Understanding BS is the foundation for
  everything else in options.
"""

import math


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function. Uses math.erf, no scipy needed."""
    return (1.0 + math.erf(x / math.sqrt(2.0))) / 2.0


def _norm_pdf(x: float) -> float:
    """Standard normal probability density function."""
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _d1(S: float, K: float, T: float, r: float, sigma: float) -> float:
    """
    The d1 term in Black-Scholes. Roughly: how many standard deviations
    the option is in-the-money, adjusted for drift.

    Intuition: large d1 → option is deep in-the-money → delta close to 1 (for calls).
    """
    return (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))


def _d2(S: float, K: float, T: float, r: float, sigma: float) -> float:
    """d2 = d1 - σ√T. This is the risk-neutral probability the option expires in-the-money."""
    return _d1(S, K, T, r, sigma) - sigma * math.sqrt(T)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

RISK_FREE_RATE = 0.043   # ~4.3% Fed Funds rate as of April 2026


def bs_price(S: float, K: float, T: float, sigma: float,
             option_type: str, r: float = RISK_FREE_RATE) -> float:
    """
    Black-Scholes option price.

    Call price = S·N(d1) − K·e^(−rT)·N(d2)
    Put price  = K·e^(−rT)·N(−d2) − S·N(−d1)

    Put-call parity guarantees: Call − Put = S − K·e^(−rT)
    """
    if T <= 0:
        # Expired option: value is just the intrinsic value
        if option_type == "Call":
            return max(0.0, S - K)
        return max(0.0, K - S)

    d1 = _d1(S, K, T, r, sigma)
    d2 = _d2(S, K, T, r, sigma)

    if option_type == "Call":
        return S * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
    else:
        return K * math.exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def bs_delta(S: float, K: float, T: float, sigma: float,
             option_type: str, r: float = RISK_FREE_RATE) -> float:
    """
    Delta = ∂V/∂S — change in option value per $1 move in the underlying.

    Call delta = N(d1)          → always between 0 and 1
    Put delta  = N(d1) − 1      → always between -1 and 0

    Deep ITM call → delta ≈ 1 (moves dollar-for-dollar with the stock)
    ATM call      → delta ≈ 0.5
    Deep OTM call → delta ≈ 0 (barely moves)

    Why delta matters: net portfolio delta tells you your directional equity exposure.
    If net delta = +$3M, a 1% market rally earns ~$30,000.
    """
    if T <= 0:
        if option_type == "Call":
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0

    d1 = _d1(S, K, T, r, sigma)
    if option_type == "Call":
        return _norm_cdf(d1)
    return _norm_cdf(d1) - 1.0


def bs_gamma(S: float, K: float, T: float, sigma: float,
             r: float = RISK_FREE_RATE) -> float:
    """
    Gamma = ∂²V/∂S² = ∂Delta/∂S — rate of change of delta per $1 move.

    Gamma is the same for calls and puts (by put-call parity).
    Highest near ATM and near expiry — that's where delta is most unstable.

    Why gamma matters: it tells you how quickly your hedge will go stale.
    High gamma = delta changes fast → you need to rehedge frequently.
    Being long gamma (bought options) means large moves benefit you.
    Being short gamma (sold options) means large moves hurt you.
    """
    if T <= 0:
        return 0.0

    d1 = _d1(S, K, T, r, sigma)
    return _norm_pdf(d1) / (S * sigma * math.sqrt(T))


def bs_vega(S: float, K: float, T: float, sigma: float,
            r: float = RISK_FREE_RATE) -> float:
    """
    Vega = ∂V/∂σ — change in option value per 1 percentage point move in implied vol.

    Vega is the same for calls and puts.
    Reported as $/vol-point: if vega = $500, a 1pp rise in IV earns $500.

    Why vega matters: implied vol is constantly changing. Being net long vega
    (bought options) means you profit when markets get scared (vol spikes).
    Being net short vega (sold options) means you profit in calm markets.

    Note: this returns vega per 1pp (×0.01) move, which is the market convention.
    """
    if T <= 0:
        return 0.0

    d1 = _d1(S, K, T, r, sigma)
    # Multiply by 0.01 to convert from per-unit-vol to per-percentage-point
    return S * _norm_pdf(d1) * math.sqrt(T) * 0.01


def bs_theta(S: float, K: float, T: float, sigma: float,
             option_type: str, r: float = RISK_FREE_RATE) -> float:
    """
    Theta = ∂V/∂T — daily time decay (expressed as $ lost per calendar day).

    Almost always negative for option buyers — every day that passes without
    a large move is a day of value lost. This is the cost of being long gamma/vega.

    Theta accelerates as expiry approaches (the "theta burn" effect):
    an ATM option with 1 day left decays much faster than one with 30 days left.

    Why theta matters: the desk pays theta every quiet day. Monitoring cumulative
    theta cost vs. gamma/vega gains is how traders judge if their long-vol
    positions are paying off.
    """
    if T <= 0:
        return 0.0

    d1 = _d1(S, K, T, r, sigma)
    d2 = _d2(S, K, T, r, sigma)

    # The raw formula gives theta per year; divide by 365 for per calendar day
    decay_term = -(S * _norm_pdf(d1) * sigma) / (2.0 * math.sqrt(T))

    if option_type == "Call":
        rate_term = -r * K * math.exp(-r * T) * _norm_cdf(d2)
    else:
        rate_term = r * K * math.exp(-r * T) * _norm_cdf(-d2)

    return (decay_term + rate_term) / 365.0


# ---------------------------------------------------------------------------
# American option pricing — CRR Binomial Tree
# ---------------------------------------------------------------------------

def _american_price_tree(S: float, K: float, T: float, sigma: float,
                         option_type: str, r: float, n: int) -> float:
    """
    Cox-Ross-Rubinstein binomial tree for American options.

    The key insight: at each node we compare the continuation value (hold the
    option) against the intrinsic value (exercise now). For American options we
    take the maximum — early exercise is allowed whenever it's profitable.

    Why this matters for puts:
      A deep ITM put on a low-vol stock may be worth more dead (exercised now
      for K-S) than alive (the present value of holding it). Black-Scholes
      ignores this and therefore underprices American puts.

    Why calls on non-dividend stocks are unaffected:
      It's never optimal to early-exercise a call on a non-dividend stock —
      you'd give up time value for nothing. So BS ≈ American for most calls.

    Parameters:
      n — number of time steps. More steps = more accurate but O(n²) runtime.
          n=100 gives <0.1% error vs. analytical solutions; n=200 < 0.01%.
    """
    if T <= 0:
        return max(0.0, S - K) if option_type == "Call" else max(0.0, K - S)

    dt    = T / n
    u     = math.exp(sigma * math.sqrt(dt))   # up-move factor
    d     = 1.0 / u                            # down-move factor (recombining tree)
    disc  = math.exp(-r * dt)                 # one-step discount factor
    p     = (math.exp(r * dt) - d) / (u - d)  # risk-neutral up-probability

    # Terminal stock prices at expiry (only n+1 distinct values in a recombining tree)
    # Node (i,j) has price S * u^j * d^(i-j), so at step n: S * u^j * d^(n-j)
    ST = [S * (u ** j) * (d ** (n - j)) for j in range(n + 1)]

    # Terminal option payoffs
    if option_type == "Call":
        V = [max(s - K, 0.0) for s in ST]
    else:
        V = [max(K - s, 0.0) for s in ST]

    # Backward induction: roll from expiry back to today
    for i in range(n - 1, -1, -1):
        for j in range(i + 1):
            # Stock price at this node
            S_node = S * (u ** j) * (d ** (i - j))
            # Continuation value = discounted expected value under risk-neutral measure
            continuation = disc * (p * V[j + 1] + (1.0 - p) * V[j])
            # Intrinsic value if exercised now
            intrinsic = (max(S_node - K, 0.0) if option_type == "Call"
                         else max(K - S_node, 0.0))
            # American option: holder chooses whichever is higher
            V[j] = max(continuation, intrinsic)

    return V[0]


def american_greeks(S: float, K: float, T: float, sigma: float,
                    option_type: str, num_contracts: int,
                    contract_size: int = 100,
                    r: float = RISK_FREE_RATE,
                    n: int = 100) -> dict:
    """
    All Greeks for an American option position, computed via finite differences
    on the binomial tree.

    Finite differences: bump an input slightly, reprice, measure the change.
    This is how real desks compute Greeks for any model without a closed form.

    Delta:  (V(S+h) - V(S-h)) / (2h)           — centered difference, O(h²) error
    Gamma:  (V(S+h) - 2V(S) + V(S-h)) / h²     — second derivative
    Vega:   V(σ+ε) - V(σ-ε) per 1pp             — using ε=0.005 cancels neatly
    Theta:  V(T-1/365) - V(T)                   — one day's time decay

    Why centered differences (not one-sided)?
      One-sided: error ∝ h (linear). Centered: error ∝ h² (quadratic).
      Centered is more accurate for the same step size.
    """
    h  = max(S * 0.01, 0.10)    # 1% of S, minimum $0.10
    eps = 0.005                  # 0.5pp vol bump — vega per 1pp = V(+ε) - V(-ε)
    dt  = 1.0 / 365.0

    # Six tree evaluations to get all Greeks
    V0  = _american_price_tree(S,     K, T,       sigma,       option_type, r, n)
    Vu  = _american_price_tree(S + h, K, T,       sigma,       option_type, r, n)
    Vd  = _american_price_tree(S - h, K, T,       sigma,       option_type, r, n)
    Vsu = _american_price_tree(S,     K, T,       sigma + eps, option_type, r, n)
    Vsd = _american_price_tree(S,     K, T,       sigma - eps, option_type, r, n)
    Vt  = _american_price_tree(S,     K, max(T - dt, 1e-6), sigma, option_type, r, n)

    per_contract = {
        "price":  V0,
        "delta":  (Vu - Vd) / (2 * h),
        "gamma":  (Vu - 2 * V0 + Vd) / (h ** 2),
        "vega":   Vsu - Vsd,           # per 1pp — see docstring
        "theta":  Vt - V0,             # negative for long options
    }

    scale = num_contracts * contract_size
    return {
        "price": round(V0, 6),
        "delta": round(scale * per_contract["delta"], 4),
        "gamma": round(scale * per_contract["gamma"], 6),
        "vega":  round(scale * per_contract["vega"],  4),
        "theta": round(scale * per_contract["theta"], 4),
    }


def compute_all_greeks(S: float, K: float, T: float, sigma: float,
                       option_type: str, num_contracts: int,
                       contract_size: int = 100,
                       r: float = RISK_FREE_RATE) -> dict:
    """
    Compute all Greeks for a position using the American binomial tree.

    This replaces the Black-Scholes version. American pricing is strictly more
    accurate for listed equity options (which are American-style). The difference
    is largest for deep ITM puts with significant time remaining.

    For reference, the BS European price is also available via bs_price().
    """
    return american_greeks(S, K, T, sigma, option_type, num_contracts,
                           contract_size, r)
