# CHANGELOG — subseaguru-NerdQAxe++-fix

Independent experimental firmware work for **NerdQAxe++ (4 × BM1370)**. Not an official NerdOS release.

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
