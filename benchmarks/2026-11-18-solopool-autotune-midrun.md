# November 18, 2026 — SoloPool SHA256-DGB snapshot during AutoTune

**Source:** Operator-pasted SoloPool worker JSON. **Pool lastShare:** UNIX 1795030336 = 2026-11-18T19:32:16.000Z (UTC), corresponding to 11/18/2026, 1:32:16 PM America/Chicago. The fetch timestamp itself is not provided, so this is the time of the *last share*, not a proven snapshot capture time.

## Worker state and statistics

| Field | Value |
| --- | ---: |
| Pool current estimated hashrate | 6,142,687,780,320 H/s = **6.142688 TH/s** |
| Pool average estimated hashrate | 4,178,862,678,868 H/s = **4.178863 TH/s** |
| Workers online / offline / dead | **1 / 0 / 0** |
| Last share | **2026-11-18T19:32:16.000Z** |
| Worker valid shares | **85** |
| Invalid / stale | **0 / 0** |
| Round shares | **98,562,500** |
| Best share | **702,506,977** |
| Blocks | **0** |
| Reported worker port field | **250000** (likely share difficulty parameter; do not interpret as TCP port) |
| Geographic label | US |

Chart data pasted contained many ten-minute points (timestamp spacing 600 seconds), with pool-derived hashrate estimates fluctuating widely; those are not equivalent to ASIC-local 1m readings or a measured physical chip speed.

## Relative to prior Nov 18 pool snapshot

| Field | Earlier | Current | Delta |
| --- | ---: | ---: | ---: |
| Current estimated TH/s | 3.873993 | 6.142688 | +2.268694 |
| Average estimated TH/s | 5.035734 | 4.178863 | -0.856871 |
| Reported valid shares | 94 | 85 | -9, **not lost shares** (SoloPool FAQ indicates rolling share counter) |
| Invalid / stale | 0 / 0 | 0 / 0 | unchanged |
| Round shares | 85,737,500 | 98,562,500 | +12,825,000 (unit/semantics not independently verified) |
| Best share | 702,506,977 | 702,506,977 | unchanged |
| Blocks | 0 | 0 | unchanged |

## Interpretation

- SoloPool current estimator **6.14 TH/s is not evidence ASICs physically increased from ~4.85 TH/s**. Share-arrival variance gives wide swings in short windows.
- Pool average **4.18 TH/s** is consistent with hours of 500–595 MHz downclock sweep but cannot independently attribute the change without knowing SoloPool averaging period and individual sample coverage.
- One worker online and no recorded invalid/stale shares is reassuring; aggregate cannot validate each candidate independently.
- The latest ASIC-side snapshot shortly before this report showed ~4.86–4.87 TH/s after higher frequency restored.
- **Nothing here establishes higher mining profitability or a found block.** Preserve baseline and await full 12/12 AutoTune results.
