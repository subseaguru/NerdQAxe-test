# NerdQAxe++ experimental firmware trial guard — acceptance matrix

**Status: source review / CI only. NOT APPROVED FOR FLASHING.**
Target: NerdOS v1.1.2 pinned at `3f738849c55029351d863a1f4b8fd407001e9ace`, `BOARD=NERDQAXEPLUS2`.
This PR is isolated from the Windows health-watch prototype. It does not change pool credentials, wallet address, fan configuration, or original firmware image installed on the miner.

## Safety policy

- A "trial" is an opt-in request to the existing authenticated `PATCH /api/v2/settings`.
- Only requests with `trialAction: "begin"` enter this mode; ordinary original firmware settings actions are still available **outside** a trial.
- A candidate **cannot increase frequency or core voltage** compared with the active board profile. Frequency minimum 500 MHz; core voltage minimum 1120 mV; timeout 1200–3600 seconds.
- An independent NVS record holds the **original frequency and voltage** and is committed before any candidate setting is applied.
- Any reboot with an active trial triggers restoration **before ASIC startup**.
- The firmware task checks expiry and gross current, ASIC temperature, VR temperature, regulator/board faults and missing sensors. The trial task is separate from the Windows controller.
- Guard caps for this *prototype* are 7.8 A, 60°C ASIC, 65°C VR, plus the board's original max-current constraint (8 A on older profile, 10 A on rev7). These conservative checks **do not establish a safe continuous rating** for barrel connector, fuse holder or traces.
- A successful manual commit is allowed only after at least 15 min, and no detected guard fault; **successful CI is not permission to use the candidate unsupervised**.
- The original stock NerdOS power/thermal protections remain in place.

## Intended API shape (NOT for use on a real miner yet)

```json
{"trialAction":"begin","frequency":550,"coreVoltage":1150,"trialSeconds":1800}
```

Follow with explicit `{"trialAction":"abort"}` to restore, or `{"trialAction":"commit"}` after 15 min of successful validation. The `GET /api/v2/settings` response includes a `tuningTrial` object for observability. Do not expose the miner HTTP API to the internet. Existing OTP and allowed-network checks still apply.

## Required tests before a physical pilot

| Case | Fault injection | Required result |
|---|---|---|
| 1 | No pending trial on clean boot | Original board settings untouched; no extra NVS writes |
| 2 | Fail NVS write before trial begin | Candidate must NOT be applied |
| 3 | Cut power after backup committed, before candidate persisted | Boot restores original profile before mining |
| 4 | Cut power during trial | Boot restores original profile; no persistent candidate |
| 5 | Watchdog deadline passes with no PC connection | Board restores original profile autonomously |
| 6 | Temperature/current/board fault during trial | Restores previous profile, retains platform hardware fault protections |
| 7 | Fail NVS write during rollback | Pending marker remains; repeated boot recovery attempts; ASIC should not start if boot recovery fails |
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
- [ ] Dedicated unit/fault-injection tests for the C++ firmware transaction state machine (not yet present).
- [ ] Baseline backup and full recovery path tested on a **separate spare board**.
- [ ] Physical tests: staged trial, Wi-Fi interruption, power cut, timeout and forced rollback.
- [ ] 24h stable comparison using measured input current, VR temperature, ASIC errors, stable accepted shares and chip detection.
- [ ] Verify exact PCB revision and input connector current rating.
- [ ] Explicit operator acceptance before installing anything on production miner.

**Known limitations:** This prototype does not implement signed host heartbeats, advanced Stratum health diagnosis, on-miner rich incident history, per-chip rollback, or autonomous recovery from a latched electrical/thermal hardware fault. Firmware failure or corrupted trial NVS may require USB recovery; it has NOT been tested for graceful remote recovery. Any trial must be directly supervised until those cases have been validated.


## Native fault-injection CI result

- **16/16 deterministic native C++ tests passed** in GitHub Actions:
  https://github.com/subseaguru/NerdQAxe-test/actions/runs/44431987383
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

A critical thermal/current fault currently restores the previously saved
profile, which could use **more** frequency/voltage than the experimental
profile. That may increase power under an already unsafe condition. The
recovery logic needs a distinct *safe-off / latched fault* path before this
can be treated as a safety system. Build and host-test success do not
close this blocker.

These simulated tests do not cover actual ESP32 power interruption during
an NVS commit, regulator dynamics, connector heating, flash wear, or
on-device hardware recoverability.
