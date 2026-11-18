# November 18, 2026 — 09:46 CST short hardware log

**Source:** User-provided `logs_20261118_094606.txt` (162 lines, approx. 09:45:41–09:46:05 local, 24.45 sec). This is a *fourth* log in the baseline sequence, following the original v1.1.2 baseline and two experimental-OTA captures. Raw log not committed to avoid publishing network configuration.

## Summary

| Metric | Original firmware log (Nov 17 12:54) | This short Nov 18 log |
| --- | ---: | ---: |
| ASIC chip-monitor aggregate | 4.864 TH/s (2 samples) | 4.884 TH/s (5 samples; 4.873–4.895 TH/s) |
| Mean input power | ~93.476 W | **93.944 W** (13 readings, 93.75–94.12 W) |
| Mean ASIC temperature | ~48.366°C | **48.972°C** (13 readings) |
| New work notifications | 1 notification; no timing instrumentation | **3 notifications, 3 send timings** |
| Trigger to ASIC-send-return | Unavailable | **5.949, 6.011, 5.994 ms** (mean 5.985 ms) |
| ASICs active | 4 | 4 |

Last firmware hashrate line: 1m **4.861996 TH/s**, 10m **4.857208 TH/s*** (asterisk present), 1h **4.850559 TH/s**, 1d **4.848273 TH/s*** (incomplete).

## Uptime / network

- Last log monotonic uptime `71159736` = **71,159.736 sec = 19h 45m 59.7sec** (same boot session as first patched log, approximated boot Nov 17 ~14:00:06 CST); this is *device uptime*, not proof of uninterrupted Stratum/Wi-Fi connectivity.
- Wi-Fi health: RSSI **−51 dBm**, 2.4-GHz channel **4**, TCP drop **0**, TCP error **0**, LINK drop **0**, LINK err **0**.
- Cumulative IP `drop=35920`, ETHARP `drop=7086`: cumulative counters since boot, not necessarily losses during this 24-sec window; cannot infer mining share loss. Investigate if delta increases under known link issues.
- No `WIFI_EVENT_STA_DISCONNECTED`, reset, Stratum disconnect or task failures shown in this window.
- **0** share submission / acceptance messages observed in this short window: not evidence of rejected shares or halted mining.

## Windows AutoTune interpretation

The operator recently launched Windows AutoTune v0.1, but **nothing in this miner log proves that a sweep was started or changed frequency/voltage**. The miner's 1.18 V output and ~94 W board power appear in the same operating range as prior captures. The Windows controller's CSV results, events and settings history would be needed to attribute any configuration change to AutoTune.

## Finding

**PASS (short observational check only):** continued hashing with four ASICs, stable power and temperatures, three instrumented work notifications; no fault evidence within 24 seconds. Not proof of tuning or network failover behavior. **No firmware change recommended.**
