# Equity Derivatives Desk — Risk Limits Policy
**Version:** 4.2
**Effective Date:** January 1, 2026
**Owner:** Chief Risk Officer, Markets Division
**Review Cycle:** Quarterly

---

## 1. Purpose and Scope

This policy defines the risk limits, escalation procedures, and risk management framework for the Equity Derivatives Desk ("the Desk") within the Markets Division. All traders and risk personnel on the Desk are required to adhere to this policy. Violations must be reported immediately to the Risk Partner and Desk Head.

---

## 2. Limit Framework

### 2.1 Market Risk Limits

#### 2.1.1 Value at Risk (VaR)
- **1-Day VaR (99% confidence):** $2,000,000
- **10-Day VaR (99% confidence):** $6,320,000 (= 1D VaR × √10)
- **Stressed VaR (1-Day, 99%):** $5,000,000

VaR is calculated using a 250-day historical simulation. Positions are marked to market using end-of-day prices from the Prime Broker. VaR is recalculated intraday at 12:00 PM using real-time prices.

**VaR Methodology:** The Desk uses Historical Simulation VaR, which replays the past 250 trading days of returns against the current portfolio. This is preferred over parametric VaR because it captures fat tails and non-linear payoffs from options. The 99th percentile loss from the 250 scenarios is the reported VaR.

#### 2.1.2 Sensitivity Limits (Greeks)
| Metric         | Limit          | Description                                      |
|----------------|----------------|--------------------------------------------------|
| Net Delta ($)  | ±$5,000,000    | Dollar-equivalent directional equity exposure    |
| Net Gamma ($)  | ±$250,000      | Change in delta per 1% move in underlying        |
| Net Vega ($)   | ±$500,000      | Dollar P&L per 1 vol point move                  |
| Net Theta ($)  | -$75,000/day   | Daily time decay on options positions            |
| Net DV01 ($)   | ±$200,000      | Dollar P&L per 1 basis point rate move           |

#### 2.1.3 Exposure Limits
| Metric               | Limit          |
|----------------------|----------------|
| Gross Exposure       | $100,000,000   |
| Net Exposure         | $40,000,000    |
| Single-Name Conc.    | $15,000,000    |
| Sector Concentration | $30,000,000    |

**Single-Name Concentration** is defined as the sum of absolute market value across all instruments referencing a single underlying issuer (equities, options, bonds combined).

---

### 2.2 P&L Limits

#### 2.2.1 Loss Limits
| Limit Type         | Threshold      | Action on Breach                            |
|--------------------|----------------|---------------------------------------------|
| Daily Loss Limit   | $1,000,000     | Immediate notification to Desk Head and CRO |
| Weekly Loss Limit  | $2,000,000     | Mandatory position review by CRO            |
| Monthly Loss Limit | $3,000,000     | Positions must be reduced to risk-neutral   |
| Drawdown from Peak | $4,000,000     | Trading suspended pending CRO review        |

Loss limits are measured using **intraday P&L** (unrealized + realized combined) relative to the prior close mark.

---

### 2.3 Concentration Policy

#### 2.3.1 Single-Name Rule
No single issuer may represent more than **15% of gross exposure** or exceed the $15,000,000 absolute limit, whichever is more restrictive. This applies on an aggregated basis across equities, options referencing that ticker, and bonds issued by that entity.

#### 2.3.2 Sector Rule
No single GICS sector may exceed **$30,000,000** of net exposure. The Desk Head must approve any position that would bring sector exposure above 80% of this limit.

#### 2.3.3 Illiquid Positions
Positions in instruments with average daily volume below $1,000,000 require pre-approval from the Risk Partner. Illiquid positions are subject to a haircut in VaR calculations (illiquidity add-on of 20%).

---

## 3. Warning Thresholds

Warnings are triggered at **90% of hard limits** (or 80% for loss limits). Warnings are:
- Displayed in the risk monitoring dashboard
- Reported in the end-of-day Risk Report
- Escalated to the Risk Partner via automated alert

At WARNING status, the Desk Head must provide a written rationale and a plan to reduce the exposure within 2 business days.

---

## 4. Escalation Procedures

### 4.1 Intraday Breach
If any limit is breached **intraday:**
1. Automated alert sent to Risk Partner and Desk Head within 60 seconds
2. Desk Head must acknowledge within 15 minutes
3. Corrective action plan submitted within 30 minutes
4. If limit is not restored within 2 hours, CRO is notified

### 4.2 End-of-Day Breach
If a limit remains in breach at market close:
1. CRO notification required before next market open
2. Risk Partner prepares breach memo for senior management
3. Desk may not increase the breaching exposure until remediated
4. Mandatory review meeting within 24 hours

### 4.3 Monthly Loss Limit Breach
If the Monthly Loss Limit is breached:
1. Desk must immediately reduce all positions to risk-neutral (delta ≈ 0, minimal exposure)
2. No new risk-adding trades permitted without CRO approval
3. Full portfolio review within 48 hours
4. P&L attribution analysis submitted to Risk Committee

---

## 5. VaR Backtesting

VaR is backtested daily by comparing the 1-Day VaR estimate from the previous close against the realized daily P&L. A **VaR exception** occurs when the actual loss exceeds the predicted VaR.

- **0–4 exceptions per year:** Green zone (model is performing acceptably)
- **5–9 exceptions per year:** Yellow zone (model under review)
- **10+ exceptions per year:** Red zone (model must be recalibrated)

Basel III requires capital add-ons when a bank has 5+ exceptions in a rolling 250-day period.

---

## 6. Stress Testing Requirements

The Desk is required to run and report the following stress scenarios daily:
- Equity Crash (-10%, -20%)
- Rate Shock (+100bps, +200bps, -100bps)
- Volatility Spike (+20 vol points)
- Combined scenarios (Stagflation, GFC Repeat)
- Bespoke scenarios approved by the CRO quarterly

Stress test results are reviewed weekly at the Market Risk Committee meeting.

---

## 7. Hedging Policy

### 7.1 Approved Hedges
The following hedges are pre-approved and do not require Risk Partner sign-off:
- Buying put options on SPY, QQQ, or VIX calls for portfolio tail hedging
- Selling equity index futures (ES, NQ) to reduce net delta
- Buying/selling on-the-run Treasuries to hedge DV01

### 7.2 Unapproved Hedges
Hedges involving exotic derivatives, illiquid instruments, or off-exchange contracts require Risk Partner approval before execution.

---

## 8. New Product Approval

Any instrument not currently in the approved product universe requires a **New Product Approval (NPA)** process:
1. Trader submits NPA form to Risk Partner
2. Risk assesses valuation, liquidity, and limit framework adequacy
3. Technology confirms system support
4. Approval requires CRO sign-off
5. Timeline: 10 business days

---

## 9. Definitions

| Term                  | Definition |
|-----------------------|-----------|
| **Delta**             | Rate of change of portfolio value with respect to underlying price |
| **Gamma**             | Rate of change of delta with respect to underlying price |
| **Vega**              | Sensitivity of portfolio value to changes in implied volatility |
| **Theta**             | Daily time decay — value lost per day from options as expiry approaches |
| **DV01**              | Dollar Value of 01 — P&L change per 1 basis point rate move |
| **VaR**               | Value at Risk — maximum loss not exceeded with X% probability over Y days |
| **Expected Shortfall**| Average loss in scenarios worse than the VaR threshold (also called CVaR) |
| **Stressed VaR**      | VaR calculated using a stressed historical window (e.g., 2008–2009) |
| **Gross Exposure**    | Sum of absolute market values of all positions |
| **Net Exposure**      | Sum of market values (long minus short) |

---

*This policy supersedes all prior versions. Questions should be directed to the Risk Partner.*
