# Initial on-hardware test — 2026-11-17, 14:01–14:02 CST

**Firmware:** first custom NerdQAxe++ OTA build (GitHub Actions run [44155300869](https://github.com/subseaguru/NerdQAxe-test/actions/runs/44155300869)).  
**Device:** NerdQAxe++ (4 × BM1370) over Wi-Fi.  
**Evidence:** User-provided screenshot of NerdOS Settings page + `logs_20261117_140203.txt`. No raw Wi-Fi secrets or credentials included in this repository.

## Results

| Test | Result | Evidence / limitation |
| --- | --- | --- |
| ESP32 boot | PASS (initial check) | Web UI accessible and device log operating |
| All four BM1370 hashing | PASS (initial check) | Per-chip hashrate ~1.16–1.28 TH/s |
| Aggregate hashrate | PASS (initial check) | ~4.80–4.89 TH/s, close to prior v1.1.2 baseline |
| Power | ~95 W | No notable change from baseline (~93.5 W) |
| ASIC temperature | ~50.0–50.2°C | Normal during short capture, not a thermal soak test |
| Stratum receive | PASS (initial check) | `mining.notify` jobs `dd48` and `dd49` |
| Notification to sendWork() return | 5,854 µs; 11,179 µs | These are **two samples**, measured inside firmware, not full pool-to-silicon latency |
| Reported network ping | 72.86 ms average | 7 of 7 received, 0% packet loss in short sample; target identification requires verification (see caveat below) |
| ASIC error / disconnection | NONE OBSERVED | Only ~24 seconds of logs; insufficient for multi-hour stability |
| Wi-Fi disconnect recovery | NOT TESTED | A deliberate access-point interruption remains necessary |
| Firmware version label | FAIL (cosmetic) | Device displayed `Firmware: 1`; existing web UI displayed `v1.1.2` |

## Network diagnostic caveat

The ping task logged the destination as `locahost.host (127.0.0.1)`, yet reported 65–80 ms RTT with TTL 42. Those readings are inconsistent with normal localhost loopback behavior. Source inspection confirms the ping task targets the pool's resolved IP; the discrepancy may reflect the configured pool host, a proxy, stale resolved state or other network configuration. Consequently, the 72.86 ms figure is a **reported ICMP measurement**, not yet verified end-to-end latency to SoloPool. This does not disprove actual Stratum operation; the receive logs show successful `mining.notify` processing. Diagnose the hostname/resolved-IP mapping separately before using ICMP readings to assess Wi-Fi quality.

## Corrective action

We traced the version mismatch to a missing `version.txt` in the independent GitHub Actions builder. The official NerdOS release workflow creates that file before running ESP-IDF; ours initially omitted it. We revised the build to create `version.txt` containing `v1.1.2`. Keeping the displayed version equal to the installed web interface is intentional: the application OTA update does not replace the WWW partition.

## Pending before final acceptance

- Test updated image's version string after OTA update.
- Verify connection recovery after Wi-Fi router/access-point outage.
- Run at least 24-hour continuous mining and compare accepted / invalid / stale shares.
- Confirm firmware survives restart and conserves mining pool / Wi-Fi config.
- No performance claims beyond short-log observations.
