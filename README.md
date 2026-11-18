# subseaguru-NerdQAxe++-fix

**Experimental reliability patch for NerdQAxe++ (4 × BM1370 ASIC), based on NerdOS v1.1.2.**

**Hardware test:** First custom build has booted, mined, and successfully processed SoloPool notifications. Its display showed firmware version `1` due to missing build metadata; the corrected workflow embeds `v1.1.2` to match the existing WWW interface. See [hardware smoke test](benchmarks/2026-11-17-hardware-smoke-test.md).

> **NOT READY FOR INSTALLATION UNTIL A SUCCESSFUL CI BUILD AND ON-DEVICE VALIDATION.**
> This repository builds a test artifact; it is not a released or production-verified mining firmware.
> Never flash the raw Python patch file.

## Upstream provenance

- [NerdOS upstream](https://github.com/shufps/ESP-Miner-NerdQAxePlus)
- [Upstream v1.1.2 release](https://github.com/shufps/ESP-Miner-NerdQAxePlus/releases/tag/v1.1.2)
- Pinned commit: `3f738849c55029351d863a1f4b8fd407001e9ace`
- Target compile setting: `BOARD=NERDQAXEPLUS2`, ESP32-S3
- All upstream rights, copyright notices and licenses remain with their respective owners.

This project deliberately stores the **modification script** rather than copying a large upstream codebase. The GitHub Actions workflow checks out the exact upstream release with submodules, applies our patch, and builds it. This prevents accidental changes from later upstream commits.

## Changes

See [CHANGELOG.md](CHANGELOG.md) for detailed motivation, affected files, validation requirements and risks.

- Avoid blocking the shared ESP event loop for 1 second on Wi-Fi disconnection; use a one-shot reconnect timer.
- Report Wi-Fi disconnect reason in logs.
- Correct a lost-wakeup race in mining job creation; measure external notification-to-send latency.
- No changes to BM1370 clock/voltage, power management, mining SHA-256d, user pool or wallet configuration.

## Build / artifact instructions

Open the [GitHub Actions](https://github.com/subseaguru/NerdQAxe-test/actions/workflows/build-nerdqaxe-plusplus.yml) workflow. Use the latest successful build containing the version-string fix; do not use the first 2026-11-17 build which identified itself as firmware version `1`. A push to `main` with changed patch/workflow files triggers the build, or select **Run workflow**.

If the workflow succeeds it produces a downloadable **NerdQAxePP-v112-unvalidated** artifact containing:

- `subseaguru-NerdQAxePP-fix-v1.1.2-OTA.bin` — application image (intended for OTA **only after verification**).
- `subseaguru-NerdQAxePP-fix-v1.1.2-FACTORY.bin` — factory merged image (full flash; not for ordinary OTA).
- `SHA256SUMS.txt` — build output hashes.
- `fix-applied.patch` — exact code changes to review.

The first CI build is a **compile test**, not a successful hardware acceptance test. A working compilation does not show the firmware connects to your particular Wi-Fi AP, preserves miner settings, identifies all BM1370 chips, or performs correctly on SoloPool. Test on controlled hardware and retain a known-good v1.1.2 recovery image.

## Baseline (from user's diagnostics)

At v1.1.2: ~4.85 TH/s, ~93.5W, ~-65dBm Wi-Fi. A short log sample included rapid processing of one `mining.notify`, with no disconnection in that short window. These patches address potential race/event-loop failure modes, **not proven sustained hashrate losses**.

## Status

- [x] Exact upstream version pinned
- [x] Patch script added
- [x] Changelog with rationale
- [x] Board-specific CI workflow added
- [ ] CI compiles successfully
- [ ] OTA image integrity reviewed
- [x] Initial on-device startup, four-chip hashing and Stratum notification processing verified
- [ ] Updated build version confirmed on device and long-term Wi-Fi recovery validated
- [ ] Ready to recommend flashing

## Windows AutoTune Controller — v0.1

The separate [Windows controller source](windows-autotune/README.md) is now maintained in this repository:

- `windows-autotune/autotune.py` — localhost dashboard and supervised conservative ASIC tuning controller
- `windows-autotune/pool_monitor.py` — scheduled read-only pool connectivity checks
- `windows-autotune/START_WINDOWS.bat` — Windows launcher
- `windows-autotune/test_controller.py` — simulated API and safety checks
- `windows-autotune/README.md` — setup, controls, limitations and roadmap

**Important:** This first version is supervised-only. The miner-side recovery watchdog has not been implemented, pool switching is disabled, and AI API integration is deferred. The control and health tests were run offline against simulations, not validated on the physical miner. Never leave the autotuning sweep unattended.
