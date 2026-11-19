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

## Stratum V1 pool observation (experimental, read-only)

The pool monitor now performs a bounded Stratum V1 `mining.subscribe`
exchange after the existing DNS/TCP/TLS precheck. It does **not** send
`mining.authorize`, `mining.submit`, pool-switch commands, or a configured
wallet address. This reduces the chance of interfering with the miner's
actual worker connection and avoids transmitting stored pool credentials.

For each enabled DGB SHA256d endpoint it logs:

- DNS/TCP/TLS reachability and median TCP connect time;
- successful Stratum subscription and reply time;
- the number of unsolicited `mining.notify` messages during a short
  passive observation window (without worker authorization);
- errors, a bounded protocol outcome, and timestamps.

The dashboard displays these separately. A Stratum subscription is NOT
proof the miner is receiving valid work, that shares are accepted, or that
the pool will pay. Pools may intentionally wait for authorization before
sending `mining.notify`, so **zero passive notifications are inconclusive**.

The observer only recommends the lowest *subscription latency* among
equivalent coin/algorithm/payout/TLS groups that actually responded to
Stratum V1. It is explicitly **not a profitability recommendation**.
There is no automatic pool switching or reward address modification.

- `data/pool_checks.csv` retains its existing TCP-history schema.
- `data/stratum_checks.csv` stores protocol outcomes separately.
- Both histories are included in the privacy-filtered diagnostics ZIP.
- Existing `data/pools.json` can contain configured pool credentials,
  stored locally in plaintext by the original prototype. Protect the PC
  and data directory. The new passive observer **does not transmit** them.
- The probe runs from the Windows PC, NOT the miner; latency may differ.
- It supports **Stratum V1 only**. Stratum V2 requires a separate authenticated
  protocol implementation and cannot be inferred from an open TCP port.

### External repository research used as design reference

The implementation is newly written for this controller and does not copy
external source code. The following projects were inspected:

| Reference | Relevant design pattern | Adoption |
|---|---|---|
| [AxeForge](https://github.com/IsSasoriDev/AxeForge/blob/main/main/stratum/pools.cpp) (GPL-3.0) | Work-idle detection, pool reconnect state, block-tip lag across pools | Future miner-side diagnostics; avoid treating TCP connection as work delivery |
| [ESP-Miner](https://github.com/bitaxeorg/ESP-Miner/blob/master/main/tasks/stratum_v1_client.c) (GPL-3.0) | Separate subscribe, authorize, notify and submitted-share handling | Protocol stage distinctions; never claim a passive probe authenticated a miner |
| [Bitaxe Baller](https://github.com/465media/bitaxe-baller) (MIT) | Dashboard trends, device telemetry history and manual tuning context | Separate history CSV and readable per-pool status |
| [Miner Control](https://github.com/KBTechAndCrypto/miner-control/blob/main/app/pool.js) (GPL-3.0) | Historical status changes, stalled pool/node detection, explicit recovery events | Future incident engine and evidence-based operator alerts |

**Future work, not implemented:** miner-side accepted/stale share deltas,
validated pool-job timing, pool fees and payout comparison with reliable
sources, repeated-observation incident debounce, Stratum V2 capability
negotiation, AI advisory recommendations and rule-based failover with rollback.

### Historical pool subscription reliability (advisory only)

Repeated observations are scored in the controller's **rolling last 14 days,
up to 48 most recent per endpoint**. History is keyed by the full pool
identity (ID, hostname, port, coin, hashing algorithm, payout, TLS). Reusing
a profile ID for another endpoint does **not** recycle its evidence.

- **Three consecutive failed Stratum probes** trigger a *degraded* incident.
- **Two consecutive valid subscriptions** after degradation trigger a
  *recovered* incident.
- Inconclusive protocol responses reset both streaks; these do not prove
  either an outage or a recovery.
- Incidents are stored in the existing controller event log. Restarting the
  controller reconstructs the state from the CSV history and does not
  reannounce an already-recorded outage on the next failed check.
- The dashboard reports decisive sample counts, successful subscriptions,
  the **95% Wilson lower confidence bound**, and current evidence state.
- At least **six decisive recent observations**, the last being successful,
  are required before an endpoint is eligible for *comparative observations*.
- Compatible coin, algorithm, payout and TLS groups are compared separately.
  Lower-bound subscription success is ranked before median subscribe latency.
  This is a **protocol reliability estimate only**, not proof of usable work,
  accepted shares, honest payouts or mining profitability.
- Old timestamps, dates in the future, malformed rows and evidence from
  different endpoints are ignored. No miner settings or pool credentials
  are touched by this feature.

Status labels (*insufficient*, *responsive*, *degraded*) describe **the
controller's Stratum probe observations**, never the physical miner's health.
A new controller starts with insufficient evidence and must collect samples.
No pool switching or autonomous action has been added.

### Offline testing

Run `python -m unittest -v test_controller.py test_stratum_probe.py test_pool_reliability.py`
from the `windows-autotune/` directory. Tests use a loopback fake Stratum
server; they never contact a real mining pool.


## Miner-side pool/share evidence correlation (experimental)

After the operator presses **Connect & Inspect** in the existing Windows
controller, a read-only watcher queries the miner's
`GET /api/v2/dashboard` at most once each 60 seconds. The dashboard also
provides a manual **Read miner pool state now** button. Sampling pauses
during an active Windows tuning sweep. No tuning or pool settings are
modified by the watcher.

These values are directly supported by the pinned NerdOS firmware
`shufps/ESP-Miner-NerdQAxePlus` at commit
`3f738849c55029351d863a1f4b8fd407001e9ace`:

- `main/http_server/v2/handler_v2_dashboard.cpp`: system uptime, shutdown,
  board errors; `performance.hashRate1m` and global accepted/rejected share
  counters; `stratum.pools[]` with pool host/port, `active`, `connected`.
- `main/stratum/stratum_manager_fallback.cpp`: **fallback-mode
  accepted/rejected counters are shared across pools**, and appear on the
  active row. These must not be treated as independent pool accounting.
- `main/stratum/stratum_manager_dual_pool.cpp`: dual-pool operation can
  report **two simultaneously active connections**.

### What the correlated evidence means

- The monitor identifies active, connected miner-side pool endpoints and
  may join them with **exact** matching host/port entries in the Windows
  Stratum observer's most recent scan (maximum eight-hour age).
- **Three consecutive disconnected active-pool samples** (after ten minutes
  of miner uptime) generate a *miner-side disconnect* advisory.
- **Three consecutive low one-minute hashrate samples**, only while a pool
  is connected, generate a *hash-stalled* advisory.
- If the exact same **single active, connected endpoint** is observed across
  samples, with unchanged uptime and monotonically increasing GLOBAL share
  counters, the observer can show **global share deltas**. These are
  *not* credited to that specific pool for accounting purposes.
- A rejected-share spike advisory requires **at least five submissions,
  at least three rejected, and at least 30% rejected in two consecutive
  qualifying observation windows**. Sparse solo-mining shares cannot
  establish a rejection rate.
- Pool switching, dual-pool activity, miner reboot, counter resets and gaps
  longer than five minutes all invalidate per-interval share comparisons.
- Two subsequent healthy readings clear a previously confirmed advisory.
- Failed miner API reads generate an *unavailable telemetry* advisory after
  three attempts; an unavailable Windows endpoint does **not** prove a remote
  pool outage. A successfully connected miner can coexist with a failed
  Windows Stratum probe because the network paths are different.

The panel exposes recent evidence and incident statuses, **not an
automatic switching policy**. It deliberately does not infer:
pool payout reliability; the number of valid blocks; whether an ASIC's
hashrate comes from accepted shares; exact work-delivery freshness; or
comparative profitability. Miner-side `stratum.pools.user` may contain the
reward wallet and **is never copied** into the observer's public state,
event history, or CSV.

The host-local `data/miner_pool_checks.csv` contains only selected
noncredential telemetry and is included in the redacted diagnostics ZIP.
A change of miner clears in-memory baselines. This is observation software,
not a substitute for firmware-resident thermal/current shutdown.

### Verified source references (external)

- [NerdOS v2 dashboard](https://github.com/shufps/ESP-Miner-NerdQAxePlus/blob/3f738849c55029351d863a1f4b8fd407001e9ace/main/http_server/v2/handler_v2_dashboard.cpp)
- [NerdOS fallback pool counters](https://github.com/shufps/ESP-Miner-NerdQAxePlus/blob/3f738849c55029351d863a1f4b8fd407001e9ace/main/stratum/stratum_manager_fallback.cpp)
- [NerdOS dual-pool metrics](https://github.com/shufps/ESP-Miner-NerdQAxePlus/blob/3f738849c55029351d863a1f4b8fd407001e9ace/main/stratum/stratum_manager_dual_pool.cpp)
- [AxeForge work-idle monitoring](https://github.com/IsSasoriDev/AxeForge/blob/main/main/stratum/pools.cpp)
- [Bitaxe Baller dashboard](https://github.com/465media/bitaxe-baller)
- [Miner Control incident history](https://github.com/KBTechAndCrypto/miner-control/blob/main/app/pool.js)

### Validation

Run:
`python -m unittest -v test_controller.py test_stratum_probe.py
test_pool_reliability.py test_miner_pool_observer.py`
from `windows-autotune/`. These tests use simulated miner dashboards
and mock Stratum pools; they do not authenticate, mine, or submit shares.


### Fan command / tach feedback (read-only)

Pinned NerdOS exposes `thermal.fans[].speed` as the PWM **commanded
percentage** and `thermal.fans[].rpm` as the measured tachometer speed.
The board source labels channel 0 **M2 (ASIC fan)** and channel 1
**M1 (VR fan)**. Neither field proves voltage at the header.

Example from the operator's November 19 log: channel 0 reports approximately
1,700–1,800 RPM, while channel 1 reports 0 RPM at 84–93% command. This
**does not by itself prove a failed second fan**; there may be no fan
connected to that header.

The observer learns fan presence **only after a channel reports valid
tachometer RPM** (at least 200). A previously observed running fan that
falls below 200 RPM with at least a 35% command for three successive
readings produces one no-tach advisory, clearing after two good readings.
An always-silent channel is shown as *presence unverified*, not *failed*.
Missing telemetry is not interpreted as recovery. A change of miner resets
the learned channel assignments.

Limitation: a physically connected fan whose tach signal has **never**
been reported cannot be distinguished from an empty header automatically.
Actual header voltage needs physical measurement or dedicated electrical
sensing; no software-only PWM/RPM observation verifies it.
