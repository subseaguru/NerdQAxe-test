# NerdQAxe++ firmware comparison — 2026-11-18

**Project:** NerdOS v1.1.2, four BM1370 ASICs; experimental reliability fixes from this repository  
**Status:** First overnight hardware observation. Good basic stability; long-term Wi-Fi recovery still unproven.  
**Data:** user-provided raw device logs, analyzed locally; **raw files deliberately not published** because they can expose network identifiers or mining configuration.

## Three evidence files already in this project

| Phase | Local source file | Log duration | Context |
| --- | --- | ---: | --- |
| Before changes | `logs_20261117_125443.txt` | 8.05 seconds, 52 lines | Official NerdOS v1.1.2, uptime ~1h16m |
| First patched boot | `logs_20261117_140203.txt` | 24.02 seconds, 157 lines | First experimental app OTA, approximately 2 minutes after restart |
| Overnight after patch | `logs_20261118_090746.txt` | 1,975.19 seconds (~32m55s), **10,000 lines** | Log capture from ~08:35 to ~09:07 CST, device uptime ~19h07m |

The latest file has **10,000 lines**, a bounded recent capture, NOT 19 hours of continuous logs. Uptime counters independently show a continuous **boot session**, but do not guarantee continuous Wi-Fi connectivity.

## Verification: identical boot session

- First patched boot log, last sample: local 2026-11-17 14:02:02, uptime 115.736 s → estimated boot **2026-11-17 14:00:06.264** CST.
- Overnight log, last sample: local 2026-11-18 09:07:45, uptime 68,859.746 s → estimated boot **2026-11-17 14:00:05.254** CST.
- These agree within ~1 second, allowing for rounded wall-clock timestamps: **no device reboot between the two captures**.
- This means the 19h run is the **original experimental OTA image** installed near 14:00 Nov 17. The later version-label-corrected build was not applied during this uninterrupted boot session; do not confuse its verification with a live on-device test.

## Before / immediately after / overnight

The table deliberately keeps initial warm-up metrics separate from steady-state values.

| Metric | Original, Nov 17 | First patched boot, Nov 17 | Overnight, Nov 18 |
| --- | ---: | ---: | ---: |
| Latest 10m hashrate | 4.848915 TH/s | 3.150388 TH/s, **boot ramp / incomplete** | **4.848153 TH/s** |
| Latest 1h hashrate | 4.854694 TH/s | 3.150388 TH/s, **boot ramp / incomplete** | **4.851121 TH/s** |
| Mean chip-monitor total within capture | 4.864459 TH/s (2 samples) | 4.851621 TH/s (5 samples) | **4.850495 TH/s** (396 samples) |
| Input power mean | 93.476 W (5 samples) | 95.057 W (13 samples) | **93.928 W** (988 samples) |
| ASIC temperature mean | 48.366°C (5 samples) | 50.098°C (13 samples) | **48.789°C** (988 samples) |
| VR temperature mean | 50.788°C | 51.315°C | **50.853°C** |
| Fan command mean | 99.8% | 63.1% | **99.66%** |
| Four BM1370 chips generating nonces | Yes, limited sample | Yes | **Yes** (nonce counts: ASIC0 252, ASIC1 287, ASIC2 247, ASIC3 244) |
| External-trigger-to-ASIC-send instrumented samples | N/A: not logged by old firmware | 2 (5.854 ms, 11.179 ms) | **134** |
| Wi-Fi/Stratum disconnections recorded | 0 in 8-sec sample | 0 in 24-sec sample | **0 in 33-min capture** |
| Submitted / accepted shares recorded | 0 / 0 in 8-sec sample | 0 / 0 in 24-sec sample | **10 / 10 in 33-min capture** |
| Rejected response messages | 0 | 0 | **0** |

### Relative performance (original vs. overnight)

- Latest 10-minute average: **−0.000762 TH/s (−0.0157%)**.
- Latest 1-hour average: **−0.003573 TH/s (−0.0736%)**.
- Mean observed power: **+0.452 W (+0.484%)**.
- Mean observed ASIC temperature: **+0.423°C**.
- These small differences are consistent with ordinary operational variation. **No demonstrated throughput gain or regression.**
- The original `1d` hashrate was `4.814719 TH/s*` with only ~76 minutes uptime; the overnight `1d` hashrate was `4.848174 TH/s*` at ~19h uptime. Both were marked incomplete (`*`) and **must not be presented as directly comparable full-day performance**.
- The fan-control percentage at first patched boot was ~63%; by the overnight capture it had risen to ~100% as in the original capture. Do not compare fan RPM/temperatures without matching power, environment and fan policy.

## New work / event latency

Across the overnight 33-min capture:
- **134** `mining.notify` messages.
- **134** `External trigger to ASIC job send` measurements.
- Mean **6.338 ms**, median **5.912 ms**, p95 **11.455 ms**, min **1.409 ms**, max **18.739 ms**.
- The original firmware did not emit this instrumentation. Therefore **no reliable before/after latency improvement can be quantified**.
- **133** `New Work Received` log messages despite 134 notifications. Investigation: job `ef99` and next job `ef9a` both reported the same `nTime=6afdbddd`; upstream `isNewWork(last_ntime)` logs only when nTime changes. Job `ef9a` was processed and produced a **1,409 µs** send timing. This is a **log-condition difference, not a lost wakeup or a missing job**.

## Share and Wi-Fi health

- **10** `mining.submit` requests; **10** accepted results and **zero** rejected results in log.
- At ~4.85 TH/s with 250,000 share difficulty, simple Poisson expectation for 1,975 seconds is ~8.9 shares; 10 observed is consistent with healthy mining, though not proof of long-term reliability.
- There were no stale-share warnings in this captured window. Pool-side stale totals must be established using SoloPool data, not assumed to be zero over the entire 19 hours.
- Seven Wi-Fi health reports show **RSSI −48 to −54 dBm** (median −52 dBm).
- Between 08:36 and 09:06: IP-layer `drop` counter grew from **33,751 to 34,697 (+946)**. ETHARP drop counter grew **6,701→6,886 (+185)**. TCP `drop` and `err` counters remained **zero**, as did link-layer drop/error counters. Interpretation of IP/ARP drop counts requires investigation; they **are not equivalent to lost mining shares** and cannot be attributed to the firmware change from this data.
- 29 ICMP ping rounds reported 0% loss. **CAUTION:** The logged ping target is `locahost.host (127.0.0.1)` while observed RTTs are ~70–100 ms, inconsistent with normal loopback. Do **not** present these as verified real pool RTT or proof of 19-hour Wi-Fi stability.
- No Wi-Fi disconnection, reconnection, Stratum error or reset messages appeared in the captured **33-minute** window.
- No direct AP-outage recovery test yet. Uninterrupted device uptime is **not** uninterrupted pool connectivity.

## Overall conclusion and next steps

**Initial reliability: PASS WITH LIMITATIONS.** The custom firmware has operated without a device reboot for approximately 19 hours. Hashrate, power and temperatures are close to the original firmware; four chips continue hashing. In the recent 33-minute log, all 10 submitted shares were accepted and all 134 notifications have timing records. No observed disconnections in that window.

**Not yet established:** measurable performance gain, reduced latency vs original, absence of disconnects during the unlogged ~18.5 hours, or success of the new Wi-Fi retry timer under real access-point loss.

**Open actions:** longer comparative pool-side share statistics, controlled router/AP interruption and recovery test when practical, inspect causes of IP/ARP drops, and verify firmware version label only if user later installs the separate corrected-identifier OTA.

Keep custom firmware monitoring focused on evidence; avoid further code modifications without a reproducible fault.
