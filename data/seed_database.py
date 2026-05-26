"""
Generates realistic synthetic trading desk data and seeds a SQLite database.

Tables:
  positions    - current holdings with Greeks and P&L
  trades       - intraday + historical trade log
  risk_metrics - daily aggregated risk numbers (VaR, Greeks, P&L)
  limits       - risk limit definitions and current utilization
  market_data  - intraday price/vol snapshots
  scenarios    - stress test results
"""

import sqlite3
import random
import os
import sys
from datetime import datetime, timedelta, date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from utils.greeks import compute_all_greeks, RISK_FREE_RATE

random.seed(42)

TODAY = datetime(2026, 4, 27)
DB_PATH = os.path.join(os.path.dirname(__file__), "trading_desk.db")

# ---------------------------------------------------------------------------
# Instrument universe
# ---------------------------------------------------------------------------

EQUITIES = [
    ("AAPL",  "Apple Inc.",                150.0),
    ("MSFT",  "Microsoft Corp.",           390.0),
    ("GOOGL", "Alphabet Inc.",             175.0),
    ("AMZN",  "Amazon.com Inc.",           185.0),
    ("META",  "Meta Platforms Inc.",       515.0),
    ("NVDA",  "NVIDIA Corp.",              875.0),
    ("TSLA",  "Tesla Inc.",                165.0),
    ("JPM",   "JPMorgan Chase & Co.",      205.0),
    ("BAC",   "Bank of America Corp.",      40.0),
    ("GS",    "Goldman Sachs Group Inc.",  480.0),
    ("MS",    "Morgan Stanley",            105.0),
    ("SPY",   "SPDR S&P 500 ETF",         545.0),
    ("QQQ",   "Invesco QQQ Trust",         460.0),
]

OPTIONS = [
    # (ticker, description, underlying_ticker, underlying_price, strike, option_type, expiry_date, seed_delta, implied_vol)
    # expiry = third Friday of the expiry month
    ("AAPL_C_160", "AAPL Call 160 May26", "AAPL", 150.0, 160.0, "Call", "2026-05-15", 0.35, 0.28),
    ("AAPL_P_140", "AAPL Put  140 May26", "AAPL", 150.0, 140.0, "Put",  "2026-05-15", -0.25, 0.32),
    ("SPY_P_520",  "SPY  Put  520 May26", "SPY",  545.0, 520.0, "Put",  "2026-05-15", -0.30, 0.18),
    ("TSLA_C_180", "TSLA Call 180 Jun26", "TSLA", 165.0, 180.0, "Call", "2026-06-19", 0.42, 0.65),
    ("NVDA_C_900", "NVDA Call 900 May26", "NVDA", 875.0, 900.0, "Call", "2026-05-15", 0.38, 0.55),
]

BONDS = [
    # (ticker, description, maturity, coupon, price, dv01_per_mm)
    ("UST_2Y",  "US Treasury 2Y",   "2028-04-30", 4.50, 99.85, 180),
    ("UST_5Y",  "US Treasury 5Y",   "2031-04-30", 4.25, 99.10, 430),
    ("UST_10Y", "US Treasury 10Y",  "2036-04-30", 4.35, 98.50, 820),
    ("UST_30Y", "US Treasury 30Y",  "2056-04-30", 4.55, 96.00, 1650),
    ("IG_CORP", "IG Corporate Blend","2030-04-30", 5.25, 100.50, 600),
]

TRADERS = ["Alex Chen", "Sarah Kim", "Marcus Webb", "Priya Patel", "Jake Torres"]
STRATEGIES = ["Long/Short", "Market Making", "Relative Value", "Macro Hedge", "Index Arb"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def rand_sign():
    return 1 if random.random() > 0.4 else -1


def jitter(base, pct=0.03):
    return base * (1 + random.uniform(-pct, pct))


def fmt_ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def fmt_date(dt):
    return dt.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Build positions
# ---------------------------------------------------------------------------

def build_positions():
    rows = []

    # Equities
    for ticker, name, ref_price in EQUITIES:
        qty = random.choice([-1, 1]) * random.randint(10, 150) * 100
        avg_cost = jitter(ref_price, 0.05)
        cur_price = jitter(ref_price, 0.02)
        mkt_val = qty * cur_price
        upnl = qty * (cur_price - avg_cost)
        rows.append((
            ticker, name, "Equity",
            random.choice(STRATEGIES),
            qty, round(avg_cost, 4), round(cur_price, 4),
            round(mkt_val, 2), round(upnl, 2),
            float(qty), 0.0, 0.0, 0.0, 0.0,   # delta=qty, no optionality
            fmt_ts(TODAY.replace(hour=16, minute=0)),
            None, None, None, None,             # underlying_ticker, strike, expiry_date, option_type
        ))

    # Options — Greeks seeded using Black-Scholes, not random guesses
    for ticker, name, underlying_ticker, underlying, strike, opt_type, expiry_date, _, iv in OPTIONS:
        num_contracts = random.randint(50, 500) * rand_sign()
        T = max((date.fromisoformat(expiry_date) - date(2026, 4, 27)).days / 365.0, 0.0001)
        greeks = compute_all_greeks(
            S=jitter(underlying, 0.01),   # slight jitter so seed isn't perfectly at-open
            K=strike, T=T, sigma=iv,
            option_type=opt_type,
            num_contracts=num_contracts,
        )
        price = greeks["price"]
        avg_cost = jitter(price, 0.08)
        mkt_val = num_contracts * 100 * price
        upnl = num_contracts * 100 * (price - avg_cost)
        rows.append((
            ticker, name, "Option", "Long/Short",
            num_contracts, round(avg_cost, 6), round(price, 6),
            round(mkt_val, 2), round(upnl, 2),
            greeks["delta"], greeks["gamma"], greeks["vega"], greeks["theta"], 0.0,
            fmt_ts(TODAY.replace(hour=16, minute=0)),
            underlying_ticker, strike, expiry_date, opt_type,
        ))

    # Bonds (notional in $MM)
    for ticker, name, maturity, coupon, price, dv01_per_mm in BONDS:
        notional_mm = random.choice([-1, 1]) * random.randint(5, 50)  # $MM
        avg_cost = jitter(price, 0.01)
        cur_price = jitter(price, 0.005)
        mkt_val = notional_mm * 1_000_000 * cur_price / 100
        upnl = notional_mm * 1_000_000 * (cur_price - avg_cost) / 100
        dv01 = notional_mm * dv01_per_mm   # total DV01 in dollars per bp
        rows.append((
            ticker, name, "Bond", "Relative Value",
            notional_mm * 1_000_000,
            round(avg_cost, 4), round(cur_price, 4),
            round(mkt_val, 2), round(upnl, 2),
            0.0, 0.0, 0.0, 0.0, round(dv01, 2),
            fmt_ts(TODAY.replace(hour=16, minute=0)),
            None, None, None, None,   # no contract params for bonds
        ))

    return rows


# ---------------------------------------------------------------------------
# Build intraday + historical trades
# ---------------------------------------------------------------------------

def build_trades():
    rows = []
    all_tickers = [t for t, *_ in EQUITIES] + [t for t, *_ in OPTIONS] + [t for t, *_ in BONDS]

    trade_id_counter = 1000

    # 30 days of historical trades
    for day_offset in range(30, 0, -1):
        trade_date = TODAY - timedelta(days=day_offset)
        if trade_date.weekday() >= 5:
            continue
        num_trades = random.randint(15, 40)
        for _ in range(num_trades):
            ticker = random.choice(all_tickers)
            asset_class = ("Option" if "_C_" in ticker or "_P_" in ticker
                           else "Bond" if "UST" in ticker or "IG" in ticker
                           else "Equity")
            side = random.choice(["BUY", "SELL"])
            qty = random.randint(1, 500) * (100 if asset_class == "Equity" else 1)
            price = random.uniform(10, 900)
            notional = qty * price
            hour = random.randint(9, 15)
            minute = random.randint(0, 59)
            ts = trade_date.replace(hour=hour, minute=minute, second=random.randint(0, 59))
            rows.append((
                f"TRD-{trade_id_counter}",
                fmt_ts(ts), ticker, asset_class, side,
                qty, round(price, 4), round(notional, 2),
                random.choice(TRADERS), random.choice(STRATEGIES), "FILLED"
            ))
            trade_id_counter += 1

    # Today's intraday trades (denser)
    market_open = TODAY.replace(hour=9, minute=30, second=0)
    for _ in range(60):
        ticker = random.choice(all_tickers)
        asset_class = ("Option" if "_C_" in ticker or "_P_" in ticker
                       else "Bond" if "UST" in ticker or "IG" in ticker
                       else "Equity")
        side = random.choice(["BUY", "SELL"])
        qty = random.randint(1, 1000) * (100 if asset_class == "Equity" else 1)
        price = random.uniform(10, 900)
        notional = qty * price
        minutes_into_day = random.randint(0, 390)
        ts = market_open + timedelta(minutes=minutes_into_day)
        rows.append((
            f"TRD-{trade_id_counter}",
            fmt_ts(ts), ticker, asset_class, side,
            qty, round(price, 4), round(notional, 2),
            random.choice(TRADERS), random.choice(STRATEGIES), "FILLED"
        ))
        trade_id_counter += 1

    return rows


# ---------------------------------------------------------------------------
# Build daily risk metrics
# ---------------------------------------------------------------------------

def build_risk_metrics():
    rows = []
    base_var = 850_000

    for day_offset in range(30, -1, -1):
        date = TODAY - timedelta(days=day_offset)
        if date.weekday() >= 5:
            continue
        var_1d_95 = jitter(base_var, 0.15)
        var_1d_99 = var_1d_95 * 1.4
        var_10d_99 = var_1d_99 * 3.16   # sqrt(10) scaling
        stressed_var = var_1d_99 * 2.5
        es = var_1d_99 * 1.25           # Expected Shortfall > VaR
        net_delta = random.uniform(-50_000, 150_000)
        net_gamma = random.uniform(-500, 500)
        net_vega = random.uniform(-200_000, 200_000)
        net_dv01 = random.uniform(-150_000, 150_000)
        gross_exp = random.uniform(40_000_000, 80_000_000)
        net_exp = gross_exp * random.uniform(0.1, 0.4) * rand_sign()
        intraday_pnl = random.uniform(-300_000, 500_000)
        realized_pnl = random.uniform(-100_000, 250_000)
        unrealized_pnl = intraday_pnl - realized_pnl
        rows.append((
            fmt_date(date), "Equity Derivatives Desk",
            round(var_1d_95, 2), round(var_1d_99, 2), round(var_10d_99, 2),
            round(stressed_var, 2), round(es, 2),
            round(net_delta, 2), round(net_gamma, 4), round(net_vega, 2),
            round(net_dv01, 2), round(gross_exp, 2), round(net_exp, 2),
            round(intraday_pnl, 2), round(realized_pnl, 2), round(unrealized_pnl, 2)
        ))

    return rows


# ---------------------------------------------------------------------------
# Build risk limits
# ---------------------------------------------------------------------------

def build_limits():
    var_current = 1_050_000
    rows = [
        # (limit_type, desk, limit_value, current_value, breach_threshold_pct, status)
        ("VaR 1D 99%",         "Equity Derivatives Desk", 2_000_000, var_current,     90, "OK"),
        ("Stressed VaR",        "Equity Derivatives Desk", 5_000_000, 2_850_000,       90, "OK"),
        ("Gross Exposure",      "Equity Derivatives Desk", 100_000_000, 62_400_000,    90, "OK"),
        ("Net Delta ($)",       "Equity Derivatives Desk", 5_000_000,   3_820_000,     90, "WARNING"),
        ("Net Vega ($)",        "Equity Derivatives Desk", 500_000,      125_000,      90, "OK"),
        ("Net DV01 ($)",        "Equity Derivatives Desk", 200_000,      87_500,       90, "OK"),
        ("Daily Loss Limit",    "Equity Derivatives Desk", 1_000_000,    285_000,      80, "OK"),
        ("Monthly Loss Limit",  "Equity Derivatives Desk", 3_000_000,   1_850_000,     90, "WARNING"),
        ("Single Name Conc.",   "Equity Derivatives Desk", 15_000_000,  12_800_000,    80, "WARNING"),
        ("Counterparty Credit", "Equity Derivatives Desk", 50_000_000,  18_200_000,    90, "OK"),
    ]
    result = []
    for limit_type, desk, limit_val, cur_val, breach_pct, _ in rows:
        util_pct = round(cur_val / limit_val * 100, 2)
        status = "BREACH" if util_pct >= 100 else "WARNING" if util_pct >= breach_pct else "OK"
        result.append((limit_type, desk, limit_val, cur_val, util_pct, breach_pct, status))
    return result


# ---------------------------------------------------------------------------
# Build intraday market data
# ---------------------------------------------------------------------------

def build_market_data():
    rows = []
    market_open = TODAY.replace(hour=9, minute=30, second=0)

    for ticker, _, ref_price in EQUITIES:
        price = ref_price
        open_price = jitter(ref_price, 0.005)
        high = open_price
        low = open_price

        for minute in range(0, 390, 5):   # every 5 minutes
            ts = market_open + timedelta(minutes=minute)
            change = random.gauss(0, ref_price * 0.001)
            price = max(price + change, 1.0)
            high = max(high, price)
            low = min(low, price)
            spread = ref_price * 0.0002
            rows.append((
                fmt_ts(ts), ticker,
                round(price, 4), round(open_price, 4),
                round(high, 4), round(low, 4),
                round(price - spread / 2, 4),
                round(price + spread / 2, 4),
                random.randint(1000, 100000),
                None,   # implied_vol only for options
                round((price - ref_price) / ref_price * 100, 4)
            ))

    for ticker, _, _underlying_ticker, underlying, strike, opt_type, _expiry, _opt_delta, iv in OPTIONS:
        for minute in range(0, 390, 5):
            ts = market_open + timedelta(minutes=minute)
            iv_now = jitter(iv, 0.02)
            intrinsic = max(0, (underlying - strike) if opt_type == "Call" else (strike - underlying))
            premium = round(intrinsic + underlying * iv_now * 0.15, 2)
            rows.append((
                fmt_ts(ts), ticker,
                premium, premium, premium, premium,
                round(premium - 0.05, 2), round(premium + 0.05, 2),
                random.randint(10, 5000),
                round(iv_now, 4), 0.0
            ))

    return rows


# ---------------------------------------------------------------------------
# Build scenario results
# ---------------------------------------------------------------------------

def build_scenarios():
    return [
        ("Equity Crash -20%",
         "Global equity markets fall 20% with vol spike to 60",
         -20.0, 0, 40.0, -4_200_000, fmt_date(TODAY)),
        ("Equity Crash -10%",
         "Moderate equity selloff of 10% with vol to 35",
         -10.0, 0, 15.0, -1_850_000, fmt_date(TODAY)),
        ("Rate Shock +200bps",
         "Parallel rate curve shift up 200 basis points",
         -5.0, 200, 5.0, -1_050_000, fmt_date(TODAY)),
        ("Rate Shock +100bps",
         "Parallel rate curve shift up 100 basis points",
         -2.0, 100, 2.0,   -480_000, fmt_date(TODAY)),
        ("Rate Shock -100bps",
         "Parallel rate curve shift down 100 basis points (flight to quality)",
         3.0, -100, 8.0,    220_000, fmt_date(TODAY)),
        ("Vol Spike +20pts",
         "Implied volatility increases 20 percentage points across the surface",
         -8.0, 20, 20.0,   -650_000, fmt_date(TODAY)),
        ("Stagflation",
         "Equities -15%, rates +150bps, vol +15pts",
         -15.0, 150, 15.0, -3_100_000, fmt_date(TODAY)),
        ("Tech Selloff -30%",
         "Technology sector drops 30%, rest of market flat",
         -30.0, 0, 25.0,  -2_800_000, fmt_date(TODAY)),
        ("Soft Landing",
         "Equities +5%, rates -50bps, vol -5pts (benign scenario)",
         5.0, -50, -5.0,    380_000, fmt_date(TODAY)),
        ("GFC Repeat",
         "2008-style crisis: equities -40%, rates -200bps, vol +40pts",
         -40.0, -200, 40.0, -7_500_000, fmt_date(TODAY)),
    ]


# ---------------------------------------------------------------------------
# Build 250-day historical prices for VaR simulation
# ---------------------------------------------------------------------------

# Annual vol per equity ticker (approximate real-world values)
ANNUAL_VOLS = {
    "AAPL": 0.25, "MSFT": 0.25, "GOOGL": 0.27, "AMZN": 0.30,
    "META": 0.35, "NVDA": 0.55, "TSLA": 0.70, "JPM": 0.22,
    "BAC": 0.28, "GS": 0.25, "MS": 0.27, "SPY": 0.15, "QQQ": 0.20,
}

# Correlation with the market factor (beta proxy)
BETAS = {
    "AAPL": 1.2, "MSFT": 1.1, "GOOGL": 1.2, "AMZN": 1.3,
    "META": 1.4, "NVDA": 1.8, "TSLA": 1.9, "JPM": 1.1,
    "BAC": 1.2, "GS": 1.2, "MS": 1.2, "SPY": 1.0, "QQQ": 1.3,
}

MARKET_VOL = 0.15   # annual vol of the market factor


def build_historical_prices(lookback: int = 250) -> list[tuple]:
    """
    Generate correlated daily returns via a one-factor model:
       r_i = beta_i × r_market + epsilon_i
    where epsilon_i is idiosyncratic noise.

    This captures the key reality that stocks tend to move together
    (correlation), which is what makes VaR diversification benefits
    finite rather than infinite.
    """
    import math as _math

    rows = []
    daily_market_vol = MARKET_VOL / _math.sqrt(252)

    for ticker, ref_price in [(t, p) for t, _, p in EQUITIES]:
        beta = BETAS.get(ticker, 1.0)
        annual_vol = ANNUAL_VOLS.get(ticker, 0.25)
        daily_vol = annual_vol / _math.sqrt(252)
        # Idiosyncratic vol: total_vol² = (beta × market_vol)² + idio_vol²
        idio_vol = _math.sqrt(max(daily_vol**2 - (beta * daily_market_vol)**2, 1e-8))

        price = ref_price
        for day_offset in range(lookback, 0, -1):
            hist_date = TODAY - timedelta(days=day_offset)
            if hist_date.weekday() >= 5:
                continue
            mkt_return = random.gauss(0, daily_market_vol)
            idio_return = random.gauss(0, idio_vol)
            daily_ret = beta * mkt_return + idio_return
            prev_price = price / _math.exp(daily_ret)   # back-calculate prev price
            rows.append((fmt_date(hist_date), ticker, round(prev_price, 4), round(daily_ret, 6)))
            price = prev_price

    return rows


def build_vol_params() -> list[tuple]:
    """
    Parametric vol surface parameters per underlying.

    skew < 0: OTM puts trade higher IV than ATM (crash-risk premium)
    convexity > 0: both tails trade above ATM (the 'smile')

    These values are calibrated to roughly match real observed skew levels.
    SPY has the steepest skew because portfolio managers constantly buy OTM puts.
    TSLA/NVDA have high ATM vol and strong smile due to event-driven price swings.
    """
    today_str = fmt_date(TODAY)
    return [
        # (underlying, atm_vol, skew, convexity, as_of)
        ("AAPL",  0.25, -0.15, 0.12, today_str),
        ("MSFT",  0.25, -0.12, 0.10, today_str),
        ("GOOGL", 0.27, -0.13, 0.11, today_str),
        ("AMZN",  0.30, -0.14, 0.12, today_str),
        ("META",  0.35, -0.18, 0.15, today_str),
        ("NVDA",  0.55, -0.22, 0.25, today_str),
        ("TSLA",  0.65, -0.28, 0.30, today_str),
        ("JPM",   0.22, -0.10, 0.08, today_str),
        ("BAC",   0.28, -0.12, 0.09, today_str),
        ("GS",    0.25, -0.11, 0.09, today_str),
        ("MS",    0.27, -0.12, 0.10, today_str),
        ("SPY",   0.15, -0.20, 0.14, today_str),
        ("QQQ",   0.20, -0.18, 0.12, today_str),
    ]


def build_historical_rates(lookback: int = 250) -> list[tuple]:
    """
    Generate synthetic 10Y Treasury rate history using a mean-reverting process
    (Ornstein-Uhlenbeck), which is standard for interest rates.

    Mean reversion: rates don't random-walk to infinity; they pull back toward
    a long-run mean. This produces realistic rate paths.
    """
    rate_bps = 435.0   # 4.35% in basis points
    mean_bps = 430.0   # long-run mean
    kappa    = 0.02    # mean-reversion speed
    vol_bps  = 5.0     # daily volatility in bps

    rows = []
    for day_offset in range(lookback, 0, -1):
        hist_date = TODAY - timedelta(days=day_offset)
        if hist_date.weekday() >= 5:
            continue
        chg = kappa * (mean_bps - rate_bps) + random.gauss(0, vol_bps)
        rate_bps += chg
        rows.append((fmt_date(hist_date), round(rate_bps, 2), round(chg, 2)))

    return rows


# ---------------------------------------------------------------------------
# Create schema + seed
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker              TEXT NOT NULL,
    name                TEXT,
    asset_class         TEXT,
    strategy            TEXT,
    quantity            REAL,
    avg_cost            REAL,
    current_price       REAL,
    market_value        REAL,
    unrealized_pnl      REAL,
    delta               REAL,
    gamma               REAL,
    vega                REAL,
    theta               REAL,
    dv01                REAL,
    last_updated        TEXT,
    underlying_ticker   TEXT,
    strike              REAL,
    expiry_date         TEXT,
    option_type         TEXT
);

CREATE TABLE IF NOT EXISTS trades (
    trade_id    TEXT PRIMARY KEY,
    timestamp   TEXT,
    ticker      TEXT,
    asset_class TEXT,
    side        TEXT,
    quantity    REAL,
    price       REAL,
    notional    REAL,
    trader      TEXT,
    strategy    TEXT,
    status      TEXT
);

CREATE TABLE IF NOT EXISTS risk_metrics (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    date                TEXT,
    desk                TEXT,
    var_1d_95           REAL,
    var_1d_99           REAL,
    var_10d_99          REAL,
    stressed_var        REAL,
    expected_shortfall  REAL,
    net_delta           REAL,
    net_gamma           REAL,
    net_vega            REAL,
    net_dv01            REAL,
    gross_exposure      REAL,
    net_exposure        REAL,
    intraday_pnl        REAL,
    realized_pnl        REAL,
    unrealized_pnl      REAL
);

CREATE TABLE IF NOT EXISTS limits (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    limit_type          TEXT,
    desk                TEXT,
    limit_value         REAL,
    current_value       REAL,
    utilization_pct     REAL,
    breach_threshold    REAL,
    status              TEXT
);

CREATE TABLE IF NOT EXISTS market_data (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT,
    ticker      TEXT,
    price       REAL,
    open_price  REAL,
    high        REAL,
    low         REAL,
    bid         REAL,
    ask         REAL,
    volume      INTEGER,
    implied_vol REAL,
    pct_change  REAL
);

CREATE TABLE IF NOT EXISTS scenarios (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_name       TEXT,
    description         TEXT,
    equity_shock_pct    REAL,
    rate_shock_bps      REAL,
    vol_shock_pct       REAL,
    estimated_pnl_impact REAL,
    run_date            TEXT
);

CREATE TABLE IF NOT EXISTS historical_prices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT,
    ticker       TEXT,
    close_price  REAL,
    daily_return REAL
);

CREATE TABLE IF NOT EXISTS historical_rates (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT,
    rate_10y_bps  REAL,
    daily_chg_bps REAL
);

CREATE TABLE IF NOT EXISTS vol_params (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    underlying  TEXT UNIQUE,
    atm_vol     REAL,
    skew        REAL,
    convexity   REAL,
    as_of       TEXT
);

CREATE TABLE IF NOT EXISTS pnl_attribution (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    date             TEXT,
    ticker           TEXT,
    asset_class      TEXT,
    delta_pnl        REAL,
    gamma_pnl        REAL,
    vega_pnl         REAL,
    theta_pnl        REAL,
    total_attributed REAL,
    residual         REAL,
    timestamp        TEXT
);

CREATE TABLE IF NOT EXISTS var_backtest (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    date                  TEXT,
    predicted_var_99      REAL,
    realized_pnl          REAL,
    is_exception          INTEGER,
    cumulative_exceptions INTEGER,
    status                TEXT
);
"""


def seed():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)

    positions = build_positions()
    conn.executemany(
        "INSERT INTO positions (ticker,name,asset_class,strategy,quantity,avg_cost,"
        "current_price,market_value,unrealized_pnl,delta,gamma,vega,theta,dv01,last_updated,"
        "underlying_ticker,strike,expiry_date,option_type) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        positions
    )

    trades = build_trades()
    conn.executemany(
        "INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        trades
    )

    risk_metrics = build_risk_metrics()
    conn.executemany(
        "INSERT INTO risk_metrics (date,desk,var_1d_95,var_1d_99,var_10d_99,stressed_var,"
        "expected_shortfall,net_delta,net_gamma,net_vega,net_dv01,gross_exposure,net_exposure,"
        "intraday_pnl,realized_pnl,unrealized_pnl) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        risk_metrics
    )

    limits = build_limits()
    conn.executemany(
        "INSERT INTO limits (limit_type,desk,limit_value,current_value,utilization_pct,"
        "breach_threshold,status) VALUES (?,?,?,?,?,?,?)",
        limits
    )

    market_data = build_market_data()
    conn.executemany(
        "INSERT INTO market_data (timestamp,ticker,price,open_price,high,low,bid,ask,"
        "volume,implied_vol,pct_change) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        market_data
    )

    scenarios = build_scenarios()
    conn.executemany(
        "INSERT INTO scenarios (scenario_name,description,equity_shock_pct,rate_shock_bps,"
        "vol_shock_pct,estimated_pnl_impact,run_date) VALUES (?,?,?,?,?,?,?)",
        scenarios
    )

    hist_prices = build_historical_prices()
    conn.executemany(
        "INSERT INTO historical_prices (date,ticker,close_price,daily_return) VALUES (?,?,?,?)",
        hist_prices
    )

    hist_rates = build_historical_rates()
    conn.executemany(
        "INSERT INTO historical_rates (date,rate_10y_bps,daily_chg_bps) VALUES (?,?,?)",
        hist_rates
    )

    vol_params = build_vol_params()
    conn.executemany(
        "INSERT INTO vol_params (underlying,atm_vol,skew,convexity,as_of) VALUES (?,?,?,?,?)",
        vol_params
    )

    conn.commit()
    conn.close()
    print(f"Database seeded at: {DB_PATH}")
    print(f"  positions:         {len(positions)}")
    print(f"  trades:            {len(trades)}")
    print(f"  risk_metrics:      {len(risk_metrics)}")
    print(f"  limits:            {len(limits)}")
    print(f"  market_data:       {len(market_data)}")
    print(f"  scenarios:         {len(scenarios)}")
    print(f"  historical_prices: {len(hist_prices)}")
    print(f"  historical_rates:  {len(hist_rates)}")
    print(f"  vol_params:        {len(vol_params)}")


if __name__ == "__main__":
    seed()
