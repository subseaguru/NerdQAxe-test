# NerdQAxe++ cautious AutoTune — Windows controller prototype

**Hardware:** NerdQAxe++ (4 × BM1370), NerdOS v1.1.2.  
**Implementation:** Local Python 3.10+ app; no third-party packages, Docker or cloud.  
**Status:** API verified against upstream source, six offline integration tests passed; **not tested on your actual hardware yet**.

## What works in this prototype

- Displays live ASIC 10-minute hashrate, board power, ASIC temperature and accepted/rejected counters.
- Reads current clock and core voltage using `GET /api/v2/settings` and board-specific permitted choices.
- Conservatively tests downward-only frequency/voltage combinations by `PATCH /api/v2/settings` (no voltage boosts or overclocking).
- Default 12-minute warmup and 20-minute measurement per combination; aborts on excess temperature/power, bad ASIC count, rejected shares, detected reset, or API outage.
- Tests either highest throughput within existing frequency/voltage limits or highest GH/W. Scores performance from smoothed 10-minute hashrate, not share luck.
- Restores original settings on a detected error or STOP. Saves results to CSV, JSON and event logs on Windows.
- Applies the winning setting using the official firmware API. Firmware's own `Config::flush()` persists it; verify on the physical device after testing.
- Adds a read-only **Pool Health Monitor** card: save a list of DigiByte SHA256d Stratum endpoints; schedule DNS/TCP/TLS reachability checks every 1–168 hours, view median connection times, and keep CSV history. **Does not switch pools.**

## Run on Windows

1. Install Python 3.10+ if not installed (`python --version`).
2. Extract the zip. Double-click `START_WINDOWS.bat`.
3. Open `http://127.0.0.1:8765` in your Windows browser.
4. Check the miner IP `192.168.1.171` and click **Connect & Inspect**.
5. Record the current ASIC voltage/frequency and ensure cooling is normal.
6. For pool monitoring, edit the JSON array in the Pool Health Monitor panel (name, host, port, payout, algorithm and `enabled`), click **Save pool list**, and click **Check pools now**. Future scans happen on the configured interval **while the Windows controller is running**. Do not place pool passwords in this prototype; only network reachability is tested.
7. Start the conservative sweep only while physically supervising the first run.

The UI is bound to localhost only. The miner HTTP interface is LAN-only, so keep the Windows PC and miner on a trusted network. **This prototype does not support OTP-protected settings updates**; in that case it will reject the write. Do not disable your OTP just for testing.

## Safety limitations (read before starting)

**There is currently no additional firmware-side safety agent installed.** The controller talks to the miner using its existing NerdOS HTTP telemetry/configuration functions. The manufacturer firmware provides its own overheat protection, but **we have not added a separate watchdog with an automatic rollback deadline**. If your PC shuts down or loses Wi-Fi immediately after a tuning change, it cannot restore the previous values until communications return. In that case, use NerdOS Settings to revert manually. This is why this program is a **supervised pilot**, not yet a set-and-forget optimizer. Do not leave a sweep unattended.

Do not change pool, Wi-Fi, fan, overheat, regulator or other settings while the sweep runs. Low voltage may cause ASIC instability; the program detects this only while the dashboard is available. Avoid restarting or flashing during the test.

## Source-verified API details

NerdOS upstream v1.1.2:
- `main/http_server/v2/handler_v2_dashboard.cpp` — `/api/v2/dashboard` JSON (`performance.hashRate10m`, `performance.sharesAccepted`, `performance.sharesRejected`, `power.watts`, `thermal.asicTemp`, `thermal.vrTemp`, `system.uptime`). Hashrate values in GH/s.
- `main/http_server/v2/handler_v2_settings.cpp` — `GET/PATCH /api/v2/settings`; frequency and core voltage persisted in NVS, board settings reloaded after PATCH; optional OTP validation.
- `main/http_server/handler_system.cpp` — old `/api/system/info` provides optional ASIC and UI details.

## Roadmap for true install-on-miner autonomous safety

For unattended optimization, the miner requires an **additional firmware watchdog** compiled into our custom OTA image: accept a short-lived experimental profile with the original settings and deadline; on missing signed heartbeat, thermal/VR limit, bad shares, ASIC loss, or reboot, automatically restore the original NVS profile and reinitialize subsystems. Only mark a profile permanent after supervised stability validation. Without that watchdog, a PC-only controller is not equivalent to a miner-resident safety agent. This firmware agent **has not been implemented or flashed in this prototype**.

## Pool measurement limitations and future features

- Measurements originate from the **Windows PC**, which may have different latency and routing from the miner's Wi-Fi connection. TCP success alone does not verify Stratum authorization, share acceptance, payout validity or actual mining profitability.
- Pool profiles are saved in plaintext in `data/pools.json`. **Do not add passwords or API keys.** These are placeholders for a future operator-controlled integration.
- No arbitrary AI API integration, automatic pool switching, model selection, reward scoring, on-miner watchdog or autonomous voltage optimization is included in this build. Those were deferred at the user's request.
- Pool monitoring is advisory-only, and the initial list includes only the already-established DigiByte SoloPool US endpoint; add other real pool endpoints after verifying their SHA256d compatibility and payout terms.

## Offline tests

`python -m unittest -v test_controller.py`

Tests use a simulated NerdOS API and a local TCP endpoint. They never contact your actual miner. These passing checks are not real-hardware proof.

## Download all AutoTune logs (v0.2)

The dashboard includes **Download All AutoTune Logs (.zip)**, which downloads:
- `results.csv`: all saved per-candidate tuning outcomes across runs.
- `events.jsonl`: complete controller activity history (not just the last 35 visible messages).
- `session.json`: the latest persisted controller state, selection objective, last results and settings (sensitive fields redacted).
- `pool_checks.csv`: saved DNS/TCP pool reachability checks, when present.
- `manifest.json`: export timestamp and any missing/oversize files.

The ZIP does **not** include a private credential vault, pool passwords, raw firmware miner logs, the pool credential/configuration file `pools.json`, or arbitrary files. Common wallet and credential values are redacted as defense in depth. Review before publicly sharing; do not use the ZIP as secure secret storage. The endpoint requires the local dashboard's per-process access token. Logs are generated on the **Windows PC**, so this export cannot recover history that the controller never recorded. Files over 20 MB individually or 50 MB combined are omitted and noted in the manifest.

**Updating the existing installation:** close the Windows controller **only after a tuning sweep has finished**, then replace the `.py` files and README in the existing `nerdqaxe_autotune` directory with this release's files. **Do not delete your existing `data/` directory**—it contains the real sweep results and full activity history. Relaunch `START_WINDOWS.bat`. No need to flash miner firmware.

## Miner health watch (experimental, read-only)

The Windows dashboard includes a **Miner health watch** panel. This is the first
stage of the autonomous recovery roadmap; it **does not recover, restart,
overclock, change pools, or alter any miner settings**.

- After the operator selects **Connect & Inspect**, the controller begins
  polling the existing NerdOS dashboard GET endpoint every 30 seconds.
- Monitoring pauses for an active tuning sweep; the tuning workflow is unchanged.
- The watch distinguishes temporary telemetry failures from incidents by
  requiring repeated observations: 3 missing telemetry polls, 3 very-low
  1-minute hashrate polls after 10 minutes of uptime, or 2 ASIC/VR fault samples.
- Reference warning thresholds are 65°C ASIC and 75°C voltage regulator;
  **these are advisory observations, not verified electrical limits for this
  Power Mining board**. Do not use a software warning threshold to justify
  operating above the PCB, input jack, fuse-holder or regulator ratings.
- Active incidents and transitions appear in the panel; transitions are
  appended to the existing persistent events.jsonl file. Monitoring history
  inside the panel is in memory and clears when the controller restarts.
- Pool share counts are deliberately **not** treated as proof of a stalled
  ASIC: variable share difficulty and luck make a zero-share interval ambiguous.
- Network failures are labeled as unavailable telemetry, not as a confirmed
  ASIC failure. Connected status alone is not proof a Stratum pool is sending
  useful work.

**Limitations:** polling is Windows-hosted, so it stops if the PC/controller
stops or its connection fails. The firmware-side rollback watchdog is still
not built. This is not an unattended hardware safety system; existing firmware
protection and verified electrical ratings remain essential. No separate
software package, cloud account, or on-miner installation is needed to review
this source branch.

**Local simulated checks:** run
\`python -m unittest -v test_health_watch.py\` from \`windows-autotune/\`.
These tests use synthesized telemetry and do not contact the miner.
