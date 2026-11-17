# Verification plan — NerdQAxe++ v1.1.2

**Target:** NerdQAxe++ BM1370, ESP32-S3, `BOARD=NERDQAXEPLUS2`.  
**Upstream:** v1.1.2 commit `3f738849c55029351d863a1f4b8fd407001e9ace`.  
**Pool:** Stratum V1 `us1.solopool.org:8004` (no hard-coded credentials in code).

## Acceptance criteria

### 1. Source and build

- [x] Checkout pinned upstream commit with submodules.
- [x] Apply patch using exact anchors; abort on mismatch.
- [ ] ESP-IDF 5.3.6 / NerdQAxe++ target build succeeds.
- [ ] Application OTA image generated and nonempty.
- [ ] Factory merged image generated and nonempty.
- [ ] Artifact hashes recorded.
- [ ] Check that the newly produced OTA image is an application image, not the factory image.

### 2. Wi-Fi resilience

- [ ] Verify initial association and DHCP under current Wi-Fi configuration.
- [ ] Simulate a 30-60 second AP outage; confirm disconnect reason appears and attempts continue.
- [ ] Restore AP; verify connection recovers and Stratum resumes.
- [ ] Confirm a Wi-Fi scan does not cause unwanted background reconnect loops.
- [ ] Confirm dual network mode, if used, can switch to Ethernet without an endless reconnect loop.
- [ ] Confirm Wi-Fi reconnect event callback does not block the system event loop.

### 3. Mining behavior

- [x] Detect all four BM1370 ASICs (initial test).
- [ ] Preserve frequency (595 MHz) and configured core voltage (1185 mV).
- [x] Receive mining.notify for pool's job; measured 5.854 ms and 11.179 ms in two initial events.
- [ ] Verify pool-side accepted work, rejections, and actual temperature/power.
- [ ] Compare 1h and 24h moving average hashrate with upstream v1.1.2 baseline.
- [ ] Confirm no increase in invalid nonce results, stale work, or connection resets.
- [ ] Ensure fastest observed timestamp is *not* misrepresented as typical latency.

### 4. Recovery

- [ ] Keep known-good official NerdOS v1.1.2 build available for recovery.
- [ ] Save pool hostname, port, and miner tuning settings outside of the device.
- [ ] If device does not reconnect or hashrate remains abnormally low, revert.
- [ ] Do not upload a factory merged image into the app-only OTA updater.
- [ ] Do not claim improved block finding probability without measured increase in unique useful hashrate.

## Source risk / expected gains

These are preventive correctness fixes in the Wi-Fi event callback and mining job-notification condition variable. The small user-provided log excerpt demonstrated near-normal hashrate and no Wi-Fi disconnect; it did **not** establish actual 1.2-second job delay. Any improvement claims must be based on a controlled comparison.

## Initial hardware smoke test

See [2026-11-17 hardware smoke test](benchmarks/2026-11-17-hardware-smoke-test.md). The original custom OTA image booted, reported four active BM1370 chips, and received valid SoloPool work. A build metadata omission produced an incorrect `Firmware: 1` label; a follow-up build corrects this to `v1.1.2` to match the existing web interface. This does not justify claiming 24-hour or AP-outage stability.

## How to inspect the build output

Open the [Build workflow](https://github.com/subseaguru/NerdQAxe-test/actions/workflows/build-nerdqaxe-plusplus.yml). When a run is green, open it and download its `NerdQAxePP-v112-unvalidated` artifact. The artifact is a ZIP with the OTA BIN, factory BIN, patch diff and checksums. Successful compilation alone is not a recommendation to flash immediately.
