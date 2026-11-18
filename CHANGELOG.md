## 2026-11-18 — Windows AutoTune v0.2: export all saved diagnostics

- Added a **Download All AutoTune Logs (.zip)** button to the local Windows dashboard.
- New token-protected `GET /download/logs.zip` route creates a ZIP from saved controller logs: `results.csv`, `events.jsonl`, `session.json`, `pool_checks.csv` (when present) and `manifest.json`.
- Export reads only allowlisted local files, excludes `pools.json`, password vault and unknown files, redacts common private fields and limits archive input size; users should review before public sharing.
- New `log_export.py`, updated setup instructions and a privacy/export unit test. **All 7 offline tests passed**. No physical-miner validation of the new endpoint yet; no changes to firmware or tuning algorithm.
- Download package: `NerdQAxe-AutoTune-Windows-v0.2.zip`; **preserve existing Windows `data/` directory** when upgrading so the first 12-candidate sweep remains available.

# CHANGELOG — subseaguru-NerdQAxe++-fix

### Pool-side cross-check — Nov 18

- Source: [DGB SoloPool updated snapshot](benchmarks/2026-11-18-solopool-snapshot.md) (user-provided JSON; no firmware code change).
- Worker online 1/1, `validShares=94`, `invalidShares=0`, `staleShares=0`, `totalBlocks=0`.
- **Critical correction:** SoloPool.org states that displayed worker share counts are **rolling six-hour counts**, not all-time totals. Do not interpret yesterday's 31 versus today's 94 as +63 shares submitted across the overnight run.
- `roundShares` increased by 78,375,000 over ~20 hours between pool last-share timestamps. If cumulative difficulty-weighted work, that implies ~4.67 TH/s accounted by pool (conditional interpretation; not confirmed by site).
- Pool instantaneous and average estimated hashrates fluctuated, while hardware remains ~4.85 TH/s. No basis for calling this a firmware performance regression.
- First snapshot preceded experimental firmware boot by roughly 49 minutes, so the full 20-hour cross-snapshot interval cannot be assigned exclusively to patched firmware.
- No new personal best share or block. Continue monitoring; no source change justified.

## Evaluation — 2026-11-18 — Overnight comparison of first patched build

**Source:** [Overnight vs. original report](benchmarks/2026-11-18-overnight-vs-original.md), prepared from all three user-uploaded diagnostic files. This is a test observation; **no new firmware code change**.

- **Continuous boot session confirmed:** first patched log implies boot on November 17 at 14:00:06 CST; overnight log implies 14:00:05 CST. Approximately **19h07m uptime** and no intervening device reboot. Only **32m55s of recent raw logs** were retained; this is not proof of continuous pool connection overnight.
- **No demonstrated hashrate increase:** original latest 1h 4.854694 TH/s versus overnight latest 1h 4.851121 TH/s (−0.074%). Original latest 10m 4.848915 versus overnight 4.848153 TH/s (−0.016%). The new 1-day measure is incomplete (starred).
- **Comparable power and temperature:** 93.476 vs. 93.928 W mean, 48.366°C vs. 48.789°C mean. The immediate-postflash fan percentage was not the overnight steady-state fan percentage.
- **Share processing:** 10 of 10 `mining.submit` requests accepted in the new 33-minute capture; no rejects, Stratum reconnects or Wi-Fi disconnect messages appeared in that window.
- **Job timing:** 134 external-trigger-to-ASIC-send records, median **5.912 ms**, mean **6.338 ms**, p95 **11.455 ms**, maximum **18.739 ms**. The original firmware lacks the same instrumentation; therefore **do not claim measured latency reduction**.
- **Apparent 134/133 notification discrepancy resolved:** 134 notifications and 134 job-send timing records but only 133 `New Work Received` logs. Successive jobs `ef99` and `ef9a` had the same nTime, and the upstream log prints only if nTime changes. Both notifications still triggered work.
- **WATCH-001 — Unexplained network counters:** IP `drop` rose by 946 and ARP `drop` by 185 across six 5-minute health intervals. TCP and link drops/errors stayed at zero; these counters do **not** demonstrate lost submitted shares. Source attribution unresolved, continue monitoring.
- **WATCH-002 — Invalid ping target for inference:** ICMP output targets `127.0.0.1` while reporting ~75 ms RTT. Do not interpret this number as verified SoloPool latency; validate pool hostname/IP mapping separately.
- **Open:** controlled Wi-Fi AP outage/recovery test, full >=24h pre/post comparable pool-side share data, and hardware validation of the separate build-label correction (`0.1.1`).

### Additional hardware log — Nov 18 at 09:46 CST

- Added [fourth short capture comparison](benchmarks/2026-11-18-0946-short-hardware-check.md).
- Device uptime **19h46m**, consistent with first patched boot on Nov 17; 4 ASICs hashing, **4.884 TH/s** mean chip-monitor readings, **93.94 W** mean input power, **48.97°C** mean ASIC temperature.
- 3 Stratum notifications had corresponding external-trigger timing records (**5.949, 6.011, 5.994 ms**).
- No Wi-Fi disconnect, Stratum error, device reset or mining submission was recorded in this **24-second** capture. Lack of submissions in such a short window is not a reject.
- The user has launched the Windows controller, but the miner log alone **does not demonstrate that the tuner changed any settings**; controller-side event/results logs are required for attribution.
- No new firmware code change warranted.

## 2026-11-18 — Windows AutoTune v0.1 prototype repository import

- Added [Windows controller](windows-autotune/README.md), Python backend/dashboard, scheduled read-only pool health checker, Windows launcher, and simulated integration tests.
- Program communicates using stock v1.1.2 `/api/v2/dashboard` and `/api/v2/settings` interfaces. No firmware update is needed for this prototype.
- Conservative profile experiments are **supervised only** until a miner-resident watchdog and automatic fail-safe rollback exist. No automatic overclock or core-voltage increase.
- Pool status module does not automatically switch pools, verify payouts, or prove pool profitability; AI provider integration and autonomous pool routing deliberately deferred.
- All five application files are committed in `windows-autotune/`. Historical test data, private configurations, wallet/user identifiers and runtime state are not included in GitHub.

Independent experimental firmware work for **NerdQAxe++ (4 × BM1370)**. Not an official NerdOS release.

## 0.1.1 — 2026-11-17 — Release-version metadata correction

**FIX-003 — Match OTA application version to the installed web UI**

**Affected file:** `.github/workflows/build-nerdqaxe-plusplus.yml`  
**Observed on device:** After the first successful test installation, the NerdOS Settings page displayed `Firmware: 1` and `Web-UI: v1.1.2` with a red "Version mismatch!" warning. The firmware itself was operating, with all BM1370 ASICs detected and pool communications working.  
**Root cause:** Our independent GitHub build did not create upstream's root `version.txt` before invoking ESP-IDF. This caused the default firmware app-description version `1`. The web UI's version remains `v1.1.2` because normal OTA replaces only the application partition.  
**Correction:** Write `v1.1.2` to `upstream/version.txt` before the ESP-IDF build. This matches the existing web UI without requiring a risky separate WWW flash.  
**Why:** Correct identification of the installed app and removal of a false mismatch warning. No network, mining, clock, voltage or thermal logic changes.  
**Caveat:** The version display will match the upstream firmware, so custom-build identification depends on the extra `External trigger to ASIC job send` diagnostic log and repository artifact provenance.  
**Acceptance:** A successful build, test OTA flash, restart, and Settings page displaying `Firmware: v1.1.2` / `Web-UI: v1.1.2`.

**Early hardware test of 0.1.0 (user-provided log at 14:01 CST):**
- Four BM1370 chips hashing at approximately 4.80–4.89 TH/s, power about 95 W, ASIC temperature ~50°C
- Mining job notification-to-ASIC-send measured 5.854 ms and 11.179 ms, for two separate notifications
- Pool ping 72.86 ms average across seven packets; 0% packet loss in this small sample
- No Wi-Fi disconnection or failed Stratum operation visible in the 24-second sample
- No claim of longer-term improvement can yet be made; reconnection under an AP outage remains untested

## 0.1.0 — 2026-11-17 — Initial patch, not yet hardware-validated

**Base:** shufps/ESP-Miner-NerdQAxePlus **v1.1.2**, commit `3f738849c55029351d863a1f4b8fd407001e9ace`  
**Target:** `NERDQAXEPLUS2` / ESP32-S3  
**Use case:** SHA-256d solo mining on DigiByte; remains pool-agnostic.

### FIX-001 — Nonblocking Wi-Fi reconnect

**File:** `main/network/connect.cpp`  
**Previously:** `WIFI_EVENT_STA_DISCONNECTED` called `vTaskDelay(1000)` from the ESP-IDF event callback, blocking the shared event task.  
**Change:** Move one-second retry wait into a one-shot FreeRTOS timer. Log Wi-Fi disconnection reason, cancel retry after reconnection or when starting Wi-Fi scan. Preserve continuing retry behavior.  
**Why:** Other network events should remain responsive while Wi-Fi is attempting to reconnect. Diagnosable reason codes help distinguish access-point/interference faults from other issues.  
**Expected outcome:** Less event-loop blocking on disconnect, *not* faster SHA-256 or guaranteed lower Internet ping.  
**Risks:** Timer creation or scheduling failure; races with deliberate Wi-Fi scanning. Validate reconnection after AP outage and after power cycling router.

### FIX-002 — Reliable mining work notification

**File:** `main/tasks/create_jobs_task.cpp`  
**Previously:** The worker called `pthread_cond_wait()` without a persistent predicate. A signal sent just before the wait could be lost; the next periodic timer would eventually wake it.  
**Change:** Track pending work under the same mutex; use a loop around the condition wait; coalesce redundant wakeups. Add microsecond log for external notification-to-ASIC-send latency.  
**Why:** DigiByte can change valid mining work frequently. Do not introduce unnecessary delays between Stratum notifications and ASIC job delivery.  
**Expected outcome:** Avoid lost notification windows; instrument latency. No claimed improvement in raw hashrate.  
**Risks:** Increased timing sensitivity under heavy events; requires tests with rapid job notifications and dual-pool mode.

### Not changed
- ASIC clock, core voltage, fan control or regulator limits.
- SHA-256d, share targets, pool endpoints, wallet settings or version-rolling rules.
- `WIFI_PS_NONE` (already in upstream), `TCP_NODELAY` (already in upstream).
- Existing UI and settings schema.

### Source integrity and build constraints
- A pinned upstream checkout is patched at build time. This project does **not** include a separately maintained 1,093-file fork.
- Patch anchors fail closed if upstream code differs; build should not continue after failed patching.
- Build only for `NERDQAXEPLUS2` with upstream's ESP-IDF 5.3.6 Docker image.
- CI compilation alone does NOT equal hardware validation.

### Validation gates before recommending installation
- [ ] Patch applies cleanly to exact pinned source
- [ ] ESP-IDF build passes and produces NerdQAxe++ OTA binary
- [ ] Firmware binary verified as proper board target
- [ ] Boots and identifies four BM1370 chips on test hardware
- [ ] Keeps existing Wi-Fi credentials/settings
- [ ] Reconnects after AP outage and server outage
- [ ] Sustains pool connection with no new rejects/stale shares
- [ ] Confirm rollback to original v1.1.2 firmware

### Field baseline
User-supplied log 2026-11-17: ~4.85 TH/s; approximately 93.5 W; Wi-Fi -65 dBm; observed job notification-to-software-recognition ~60 ms. A brief log did **not** demonstrate repeated disconnects, so this work is preventative until measured against longer runs.
