# Scenario Analysis & Stress Testing Report
**Equity Derivatives Desk**
**Date:** April 27, 2026
**Frequency:** Daily

---

## Overview

Stress tests estimate portfolio P&L impact under severe but plausible market shocks. These scenarios use full revaluation of positions where possible, and Greek-based approximations (delta-gamma-vega) for options. Results are reviewed daily by the Risk Partner and weekly by the CRO.

All figures represent estimated **one-day P&L impact** on the current book.

---

## Scenario Results

| Scenario             | Equity Shock | Rate Shock | Vol Shock | Est. P&L Impact | Notes                         |
|----------------------|-------------|------------|-----------|-----------------|-------------------------------|
| Equity Crash -20%    | -20%        | flat       | +40pts    | **-$4,200,000** | Exceeds Monthly Loss Limit    |
| Equity Crash -10%    | -10%        | flat       | +15pts    | **-$1,850,000** | Approaches Monthly Loss Limit |
| Rate Shock +200bps   | -5%         | +200bps    | +5pts     | **-$1,050,000** | Near Daily Loss Limit         |
| Rate Shock +100bps   | -2%         | +100bps    | +2pts     | **-$480,000**   | Manageable                    |
| Rate Shock -100bps   | +3%         | -100bps    | +8pts     | **+$220,000**   | Benign / flight to quality    |
| Vol Spike +20pts     | -8%         | flat       | +20pts    | **-$650,000**   | Long vega partially offsets   |
| Stagflation          | -15%        | +150bps    | +15pts    | **-$3,100,000** | Exceeds Monthly Loss Limit    |
| Tech Selloff -30%    | -30%        | flat       | +25pts    | **-$2,800,000** | NVDA concentration key driver |
| Soft Landing         | +5%         | -50bps     | -5pts     | **+$380,000**   | Favorable scenario            |
| GFC Repeat           | -40%        | -200bps    | +40pts    | **-$7,500,000** | Extreme tail risk             |

---

## Scenario Methodology

### Equity Shock
Applied as a parallel percentage move to all equity positions. Delta-gamma approximation used:

```
ΔP&L ≈ (Net Delta × ΔS) + (0.5 × Net Gamma × ΔS²)
```

Where ΔS is the dollar change in the equity index level.

### Rate Shock
DV01-based approximation for bonds and rate-sensitive positions:

```
ΔP&L ≈ Net DV01 × (rate shock in bps)
```

Positive DV01 loses money when rates rise.

### Volatility Shock
Vega-based approximation for options:

```
ΔP&L ≈ Net Vega × (vol shock in percentage points)
```

The desk is net long vega, so a vol increase is partially beneficial — this offsets equity crash scenarios.

---

## Key Scenario Insights

### Scenario: Equity Crash -20% — Estimated Loss: $4,200,000
**This is the most dangerous near-term scenario.** The desk's net long delta of $3.82M means a 20% equity correction would cause approximately $3.5M in delta P&L losses before Greeks. The long gamma partially benefits from the large move, and long vega from the vol spike, but the net delta dominates. **This loss would exceed both the Daily Loss Limit ($1M) and the Monthly Loss Limit ($3M).**

Key driver: NVDA concentration. A 30% tech selloff alone costs approximately $2.8M.

**Mitigation:** The desk maintains SPY_P_520 puts as a tail hedge. At current levels, these puts would gain approximately $600,000 in an equity crash scenario, partially offsetting losses.

### Scenario: Rate Shock +200bps — Estimated Loss: $1,050,000
The desk has net positive DV01 ($87,500), meaning it loses money when rates rise. A 200bps parallel shock would cost approximately $1.05M — just touching the daily loss limit. However, rate moves of this magnitude are rare in a single day; this scenario is more relevant over a 10-day horizon.

### Scenario: Tech Selloff -30% — Estimated Loss: $2,800,000
NVDA ($12.8M position) is the dominant risk factor. A sector-specific selloff more severe than a broad market correction because tech beta amplifies losses. This scenario highlights the concentration risk flagged in today's risk report.

### Scenario: Soft Landing — Estimated Gain: $380,000
The desk benefits from the benign scenario: long equity positions gain, bonds gain from rate decline, and the options book suffers modestly from vol compression.

---

## Limit Breach Analysis

Scenarios causing a **Monthly Loss Limit breach** (current headroom: $1,150,000):

| Scenario             | Est. Loss   | Monthly Limit Breach? |
|----------------------|-------------|----------------------|
| Equity Crash -20%    | -$4,200,000 | YES — by $3,050,000  |
| Equity Crash -10%    | -$1,850,000 | YES — by $700,000    |
| Stagflation          | -$3,100,000 | YES — by $1,950,000  |
| Tech Selloff -30%    | -$2,800,000 | YES — by $1,650,000  |
| Rate Shock +200bps   | -$1,050,000 | NO — $100,000 below  |

**4 out of 10 scenarios breach the monthly loss limit.** This is elevated. The Risk Partner has flagged this to the CRO.

---

## Tail Risk (GFC Repeat)
A 2008-style Global Financial Crisis scenario produces an estimated **-$7,500,000** P&L impact. This exceeds the monthly limit by $4.5M and would require immediate position liquidation under desk risk policy. This scenario is not considered probable in the near term but is included as a regulatory stress test requirement.

---

## Historical Context
During the March 2025 vol event, the desk experienced a single-day loss of $820,000 — within the daily limit but the largest single-day loss in Q1 2025. That event highlighted the need for the SPY put hedge, which was subsequently added.

---

*Scenarios are estimates and subject to model risk. Full revaluation is performed weekly.*
