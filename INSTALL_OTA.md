# Installing the custom NerdQAxe++ firmware over Wi-Fi

**Status: EXPERIMENTAL / HARDWARE TEST.** Build has compiled, but has not yet been tested on this physical NerdQAxe++ (BM1370 ×4). Follow only if you are comfortable recovering an ESP32-S3 device by USB if the OTA update fails.

## Confirmed target

- Hardware: NerdQAxe++ / BM1370, compile target `NERDQAXEPLUS2`.
- Current factory firmware: NerdOS v1.1.2.
- Custom code: this repository's fixes to Wi-Fi reconnection and job-notification timing.
- Upstream release revision: `3f738849c55029351d863a1f4b8fd407001e9ace`.

## Download the exact OTA file (NOT factory image)

**Version-label correction:** The first custom image built on 2026-11-17 inadvertently reported `Firmware: 1` while the installed WWW interface reported `Web-UI: v1.1.2`. That image already demonstrated operational hashing and Stratum communication; the warning was due to omitted firmware build metadata. Use the **newer corrected build** from the [Actions workflow history](https://github.com/subseaguru/NerdQAxe-test/actions/workflows/build-nerdqaxe-plusplus.yml), not the initial run #44155300869, if you need to eliminate that warning.



1. Open the [GitHub Actions workflow](https://github.com/subseaguru/NerdQAxe-test/actions/workflows/build-nerdqaxe-plusplus.yml) and select the **latest successful** build that includes the version-label correction.
2. Under **Artifacts**, download `NerdQAxePP-v112-unvalidated` and extract the ZIP.
3. Locate `subseaguru-NerdQAxePP-fix-v1.1.2-OTA.bin`.
4. **Rename only that file** to exactly `esp-miner-NerdQAxe++.bin` so the existing NerdOS manual upload UI will accept it. This does not modify the contents.
5. Do NOT upload `subseaguru-NerdQAxePP-fix-v1.1.2-FACTORY.bin` to the OTA endpoint.

## Reveal the existing manual updater

**The corrected build writes `v1.1.2` to the embedded firmware metadata before compiling**. The device UI will then show matching firmware and web interface versions after installation; this does not change any runtime mining logic.

The existing Settings screen's **Install from GitHub** button fetches upstream releases; it cannot select this repository's artifact.

1. Open the miner's IP address in a browser and go to **Settings**.
2. Locate the **Mining Settings** card, below Wi-Fi and Stratum settings.
3. Click the **faint warning-triangle icon on the right side of the Mining Settings heading**. A single click enables Advanced mode.
4. Scroll down to the **Legacy** section.
5. In **Manual Firmware Update**, click **Browse** and select `esp-miner-NerdQAxe++.bin`.
6. Verify it is the renamed OTA BIN, NOT the factory BIN and NOT `www.bin`.
7. Click **Flash**. If OTP protection is enabled, follow the authenticator prompt.
8. Do not remove power or interrupt network until the upload completes and the miner has rebooted.

The exact UI code is in upstream `main/http_server/axe-os/src/app/pages/settings/settings.component.html` and `settings.component.ts`. The upload calls `POST /api/system/OTA` in upstream `main/http_server/handler_ota.cpp`, which writes the next OTA app partition and reboots. It is an application-only update; it does not intentionally clear the configuration/NVS partition.

## Before starting

- Save screenshots of Wi-Fi SSID, pool hostname, port, wallet, frequency, voltage, fan and other settings.
- Verify the original [official v1.1.2](https://github.com/shufps/ESP-Miner-NerdQAxePlus/releases/tag/v1.1.2) can be obtained for rollback.
- Confirm the miner is not overheating, and the Wi-Fi network is stable during upload.
- Download the BIN from your own build artifact, not an unrelated upstream image.

## Initial test

- Miner boots and reconnects to Wi-Fi.
- NerdOS dashboard identifies **NerdQAxe++ / 4 BM1370 chips**.
- Confirm DigiByte SHA pool `us1.solopool.org:8004` is connected.
- Compare four-chip hashrate, temperatures, power and pool valid/invalid/stale shares.
- Check logs for `WiFi station disconnected, reason=` and `External trigger to ASIC job send:` diagnostics.
- A code build cannot guarantee hardware stability. If instability occurs, return to official v1.1.2.

## If Advanced / Legacy is not shown

The Advanced button is intentionally very faint. It is located in the **Mining Settings** heading, not in the Release & Update panel. A single click toggles Advanced on/off; a double-click enables Pro mode, which is unnecessary. The UI stores `support-level` in browser local storage. Avoid manually editing storage unless the normal button is inaccessible.

## Files and safety

- **OTA file:** `subseaguru-NerdQAxePP-fix-v1.1.2-OTA.bin`, renamed for upload to `esp-miner-NerdQAxe++.bin`.
- **Factory file:** `subseaguru-NerdQAxePP-fix-v1.1.2-FACTORY.bin`; only for a full serial recovery/flash, **never** for the local OTA uploader.
- **Artifact status:** compiled, unvalidated on hardware.
