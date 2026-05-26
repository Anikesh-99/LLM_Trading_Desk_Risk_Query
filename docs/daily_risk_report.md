# Equity Derivatives Desk — Daily Risk Report
**Date:** April 27, 2026
**Prepared by:** Risk Management Group
**Distribution:** Desk Head, Senior Traders, Risk Partners

---

## Executive Summary

The Equity Derivatives Desk ends the day within all hard risk limits. Two limits are in **WARNING** status: Net Delta and Monthly Loss Limit, both requiring close monitoring heading into month-end. The desk generated **+$285,000 intraday P&L**, driven primarily by long equity beta in the tech sector during the morning rally. Unrealized P&L accounts for the majority of today's gain.

---

## Key Risk Metrics (End of Day)

| Metric                | Current Value   | Limit          | Utilization | Status  |
|-----------------------|-----------------|----------------|-------------|---------|
| VaR 1D 99%            | $1,050,000      | $2,000,000     | 52.5%       | OK      |
| Stressed VaR          | $2,850,000      | $5,000,000     | 57.0%       | OK      |
| Gross Exposure        | $62,400,000     | $100,000,000   | 62.4%       | OK      |
| Net Delta ($)         | $3,820,000      | $5,000,000     | 76.4%       | WARNING |
| Net Vega ($)          | $125,000        | $500,000       | 25.0%       | OK      |
| Net DV01 ($)          | $87,500         | $200,000       | 43.8%       | OK      |
| Daily Loss Limit      | -$285,000 (gain)| $1,000,000     | 28.5%       | OK      |
| Monthly Loss Limit    | $1,850,000 YTD loss| $3,000,000  | 61.7%       | WARNING |
| Single Name Conc.     | $12,800,000     | $15,000,000    | 85.3%       | WARNING |

---

## P&L Attribution

- **Intraday P&L:** +$285,000
- **Realized P&L (today):** +$95,000 (from trades closed intraday)
- **Unrealized P&L (today):** +$190,000 (mark-to-market on open positions)

**Main contributors:**
1. NVDA long equity position: +$148,000 (stock up 2.1% on AI demand data)
2. SPY_P_520 puts (hedge): -$42,000 (market rallied, puts lost value)
3. AAPL long position: +$87,000 (stock up 1.4%)
4. TSLA_C_180 calls: +$63,000 (implied vol expansion)

---

## Risk Narrative

### Delta Exposure (WARNING)
Net delta of $3,820,000 is elevated relative to the $5,000,000 limit, sitting at 76%. The desk is net long beta, which has benefited from today's rally. However, the position is directionally exposed if markets reverse — particularly relevant given the macro uncertainty around Fed commentary this week. The desk head should consider reducing the NVDA or AAPL long to bring delta below $3,000,000.

### Single-Name Concentration (WARNING)
NVDA position stands at approximately $12.8M market value, against a $15M single-name concentration limit. This concentration reflects conviction on AI semiconductor demand but creates event risk around upcoming earnings. Consider hedging with NVDA puts or reducing notional.

### Monthly Loss Limit
The desk has absorbed $1.85M in cumulative losses during April (following two weak weeks in early April), consuming 61.7% of the monthly limit. Today's gain partially offset recent drawdowns. If the desk loses another ~$1.15M in the remaining trading days of April, the monthly limit will be breached and positions must be cut to risk-neutral.

### Bond Book
Net DV01 of $87,500 is well within limits. The UST_10Y position is the largest rate exposure — a 10bps adverse move would cost approximately $87,500. Given current rate volatility, this is a manageable exposure.

---

## Options Book Summary

| Position       | Type | Delta | Gamma   | Vega     | Theta    |
|----------------|------|-------|---------|----------|----------|
| AAPL_C_160     | Call | +Long | Positive| Positive | Negative |
| AAPL_P_140     | Put  | -Long | Positive| Positive | Negative |
| SPY_P_520      | Put  | -Long | Positive| Positive | Negative |
| TSLA_C_180     | Call | +Long | Positive| Positive | Negative |
| NVDA_C_900     | Call | +Long | Positive| Positive | Negative |

The options book is **net long gamma and vega** — this means the desk profits from large moves (gamma) and from increases in implied volatility (vega), but pays theta decay each day the market stays quiet.

---

## Risks to Monitor

1. **Fed Chair Powell speaks Thursday** — rate vol could spike and affect options pricing
2. **NVDA earnings next week** — concentrated single-name risk
3. **Month-end approaching** — monthly loss limit headroom narrowing
4. **SPY implied vol at 18** — relatively low; long vega position benefits if vol normalizes higher

---

## Actions Required

- [ ] Desk Head: Review Net Delta reduction plan before open tomorrow
- [ ] Risk Partner: Flag NVDA concentration to CRO
- [ ] Traders: No new delta-adding trades without pre-approval until delta < $3M

---

*This report is generated for internal risk management purposes only.*
