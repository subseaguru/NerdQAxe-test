# Build verification — corrected v1.1.2 OTA metadata

**Date:** 2026-11-17  
**GitHub Actions run:** [44165285081](https://github.com/subseaguru/NerdQAxe-test/actions/runs/44165285081) — **success**  
**Artifact ID:** 14364753511  
**Artifact name:** `NerdQAxePP-v112-unvalidated`  
**Base source:** upstream NerdOS v1.1.2, commit `3f738849c55029351d863a1f4b8fd407001e9ace`  
**Board:** `NERDQAXEPLUS2` / ESP32-S3

## Inspected OTA firmware

Original artifact member: `subseaguru-NerdQAxePP-fix-v1.1.2-OTA.bin`  
Upload-required filename: **`esp-miner-NerdQAxe++.bin`** (rename only; identical bytes)  
**Size:** 3,392,768 bytes  
**SHA-256:** `57785fcba1414f2adddb4806a0d3f329a300101088ff45245558a6b6ad9d03ac`

Local artifact inspection confirmed:
- ZIP archive is structurally intact.
- SHA-256 of OTA member matches build's `SHA256SUMS.txt`.
- ESP image first byte is `0xE9` (valid ESP image magic).
- ESP application descriptor magic at offset `0x20` is `0xABCD5432`.
- Application descriptor `version` at offset `0x30` is **`v1.1.2`**, correcting initial build's `1`.
- Application descriptor `project_name` at offset `0x50` is `esp-miner`.

## Evidence and limitations

The first experimental custom OTA already booted and mined successfully on the actual NerdQAxe++ hardware. Its code emitted measured `External trigger to ASIC job send` logs (5,854 µs and 11,179 µs), proving the custom job-notification code was executed.

The **corrected image** differs in embedded release metadata. It has passed CI compilation, image descriptor and checksum checks, but has **not yet been flashed to the user's device**. Endurance, Wi-Fi outage recovery and rollback tests remain open.

**Do not use the FACTORY image for OTA.** Use the 3,392,768-byte application image only. The device's existing manual updater expects exact filename `esp-miner-NerdQAxe++.bin`.
