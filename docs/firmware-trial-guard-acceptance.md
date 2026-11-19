# NerdQAxe++ experimental firmware trial guard — acceptance matrix

**Status: source review / CI only. NOT APPROVED FOR FLASHING.**
Target: NerdOS v1.1.2 pinned at `3f738849c55029351d863a1f4b8fd407001e9ace`, `BOARD=NERDQAXEPLUS2`.
This PR is isolated from the Windows health-watch prototype. It does not change pool credentials, wallet address, fan configuration, or original firmware image installed on the miner.

## Safety policy

- A "trial" is an opt-in request to the existing authenticated `PATCH /api/v2/settings`.
- Only requests with `trialAction: "begin"` enter this mode; ordinary original firmware settings actions are still available **outside** a trial.
- A candidate **cannot increase frequency or core voltage** compared with the active board profile. Frequency minimum 500 MHz; core voltage minimum 1120 mV; timeout 1200–3600 seconds.
- An independent NVS record holds the **original frequency and voltage** and is committed before any candidate setting is applied.
- Any reboot with a pending trial enters **network-only safe mode** without ASIC initialization, whether the current config was already written or not. The original profile remains in the durable backup marker; a separate explicit recovery acknowledgement and reboot are needed.
- The firmware task checks expiry, gross current, ASIC temperature, VR temperature, regulator/board faults and missing sensors independently of Windows. **Critical faults trigger PowerManagementTask::shutdown() and latch ASIC power OFF without restoring the potentially higher-power original profile.** Ordinary deadline expiry can restore the original profile only when the current telemetry reports no active fault.
- Guard caps for this *prototype* are 7.8 A, 60°C ASIC, 65°C VR, plus the board's reported max-current display-scale values (8 A on older profile, 10 A on rev7). These are **software warning/guard values, not independent electrical ratings** of the connector, fuse holder or traces.
- A successful manual commit is allowed only after at least 15 min, and no detected guard fault; **successful CI is not permission to use the candidate unsupervised**.
- The original stock NerdOS power/thermal protections remain in place.

## Intended API shape (NOT for use on a real miner yet)

```json
{"trialAction":"begin","frequency":550,"coreVoltage":1150,"trialSeconds":1800}
```

Follow with explicit `{"trialAction":"abort"}` to restore only while the trial remains healthy, or `{"trialAction":"commit"}` after 15 min of successful validation. After a critical fault or interrupted reboot, inspect the hardware and send `{"trialAction":"clearLockout","inspectedHardware":true}` through the **existing network/OTP-protected** settings handler, then initiate a separate operator-controlled reboot. No API action may remotely power the ASICs back on in the lockout boot. `GET /api/v2/settings` includes `tuningTrial.active` and `tuningTrial.lockout`. Do not expose this API to the internet.

## Required tests before a physical pilot

| Case | Fault injection | Required result |
|---|---|---|
| 1 | No pending trial on clean boot | Original board settings untouched; no extra NVS writes |
| 2 | Fail NVS write before trial begin | Candidate must NOT be applied |
| 3 | Cut power after backup committed, before candidate persisted | Safe-mode network boot; ASICs remain disabled; manual acknowledgement then reboot restores original profile |
| 4 | Cut power during trial | Safe-mode network boot; no ASIC initialization until original profile is durably acknowledged and a separate reboot occurs |
| 5 | Watchdog deadline passes with no PC connection | Board restores original profile autonomously |
| 6 | Temperature/current/board fault during trial | ASIC power latched OFF; **does not restore higher-power original profile** under active fault; NVS marker retained |
| 7 | Fail NVS write during rollback | Pending marker remains; any subsequent boot stays in safe mode; explicit recovery may retry storage write |
| 8 | Attempt frequency/voltage increase or simultaneous normal settings edit | Rejected before any setting changes |
| 9 | Attempt commit before 15 minutes, or after fault | Must reject; original saved record stays available |
| 10 | Explicit abort vs commit after 15 minutes | Abort restores previous settings; commit persists candidate then removes marker |
| 11 | OTP-protected miner | Trial action requires same OTP validation as other settings changes |
| 12 | Repeated fault and power cycles | No boot loop at unverified candidate settings; safety NVS audit coherent |
| 13 | Settings source does not match pinned upstream | Patch application aborts; no firmware image is issued |
| 14 | Real 8 A barrel-input board | Independent electrical assessment performed before any power-raising changes |

## Release gates

- [ ] ESP-IDF compilation succeeds.
- [ ] Independent security and source review (including HTTP authentication, NVS failure modes, flash-wear, and watchdog timing).
- [x] 21 deterministic native unit/fault-injection tests passed for the C++ firmware transaction state machine (host-simulated NVS and sensors; **not hardware**).
- [ ] Baseline backup and full recovery path tested on a **separate spare board**.
- [ ] Physical tests: staged trial, Wi-Fi interruption, power cut, timeout and forced rollback.
- [ ] 24h stable comparison using measured input current, VR temperature, ASIC errors, stable accepted shares and chip detection.
- [ ] Verify exact PCB revision and input connector current rating.
- [ ] Explicit operator acceptance before installing anything on production miner.

**Known limitations:** This prototype does not implement signed host heartbeats, advanced Stratum diagnosis, durable rich event history, per-chip rollback or automatic recovery from a latched electrical/thermal fault. Deliberate safe mode means an interrupted trial requires operator acknowledgement before mining resumes. A corrupt NVS record or OTP initialization failure may require USB service. Native tests do not establish that the device will continue serving the recovery UI on actual hardware. Direct supervision remains required.


## Native fault-injection CI result

- **20/21 deterministic native C++ tests passed** in GitHub Actions:
  https://github.com/subseaguru/NerdQAxe-test/actions/runs/44433983179
- Test source: `tools/firmware/tests/test_trial_guard.cpp`. It compiles
  the actual `tools/firmware/trial_guard.cpp` against an in-memory
  ESP-IDF shim. No hardware, flash chip or miner are connected.
- Covered: clean boot; failed record commit; power cut before and after an
  asynchronous config flush; timeout; overcurrent; thermal fault; missing
  sensor; failed restoration and failed marker removal; invalid settings;
  commit hold-time; operator abort; corrupted marker; unavailable mutex;
  and read-only status during a trial.

**Release-blocking design issue:**
https://github.com/subseaguru/NerdQAxe-test/issues/3

**Source-level correction committed:** critical electrical, thermal, sensor and board faults now request ASIC power shutdown and latch the saved backup marker. Any interrupted trial produces a network-only safe boot with no ASIC initialization. The operator must acknowledge hardware inspection, explicitly clear the lockout and separately reboot. This source-level correction passed host simulation; the issue remains **open** pending successful full ESP-IDF compilation and instrumented hardware fault validation.

These simulated tests do not cover actual ESP32 power interruption during
an NVS commit, regulator dynamics, connector heating, flash wear, or
on-device hardware recoverability.
