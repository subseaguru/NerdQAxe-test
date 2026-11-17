# DigiByte SoloPool baseline — 2026-11-17

**Status:** User-supplied SoloPool API snapshot, not independently refreshed. This is a pre-test observation for the upstream **NerdOS v1.1.2** NerdQAxe++ with four BM1370 chips.

**Miner page:** https://dgb-sha.solopool.org/miner/dgb1qm2n4lw7dd7m9689j755v6eewx9rfnm0s3lf54x

## Pool-side snapshot

| Key | Value |
| --- | ---: |
| hashrate | 5,738,525,187,648 H/s (5.738525 TH/s) |
| averageHashrate | 6,136,798,772,861 H/s (6.136799 TH/s) |
| totalWorkers | 1 |
| onlineWorkers | 1 |
| offlineWorkers | 0 |
| deadWorkers | 0 |
| validShares | 31 |
| invalidShares | 0 |
| staleShares | 0 |
| lastShare | 1794942657 = 2026-11-17 19:10:57 UTC |
| roundShares | 7,362,500 |
| bestShare | 702,506,977 (share difficulty) |
| totalBlocks | 0 |
| lastBlockTime | null |
| worker identifier | 0 |
| worker.port field | 250,000 (difficulty reported by worker API; **not a TCP port number**) |
| worker.geo | US |

## Chart samples (UTC; estimated H/s)

The most recent thirteen reported points are preserved below. The remaining historical chart positions supplied in the snapshot were zero; this may reflect chart lookback before the miner came online, rather than a disconnect.

```csv
timestamp,estimated_hashrate_hs
1794942600,5738525187648
1794942000,5667845405279
1794941400,7832767105167
1794940800,7855173726505
1794940200,8618663470234
1794939600,7034639704586
1794939000,6695668970522
1794938400,5308983060569
1794937800,3668821722096
1794937200,3579139413333
1794936600,0
1794936000,0
1794935400,0
```

## Corresponding device-side baseline

From the user-provided NerdOS v1.1.2 logs: ~4.85 TH/s, ~93.5 W, ASIC temperature ~48.4°C and Wi-Fi RSSI ~-65 dBm; system configured at 595 MHz / 1,185 mV.

## Interpretation and evaluation rules

1. Pool estimated hashrate is derived from observed shares, so it can deviate substantially from measured ASIC hashrate over short windows; **6.137 TH/s is not evidence of additional physical chip output**.
2. Zero invalid and stale shares in 31 reported valid shares is promising, but not a statistically powerful guarantee that Wi-Fi/Stratum has no intermittent problems.
3. Share-difficulty 250,000 does not alter the probability of finding a valid DigiByte block with a given number of distinct SHA-256d attempts.
4. Compare **24-hour or longer** like-for-like periods before/after installing a tested firmware build, tracking uptime, ASIC hashrate, per-chip errors, pool-side valid/invalid/stale shares, and wattage.
5. Logs containing mining job data or session configuration should be sanitized before publishing into this public repository. Never publish Wi-Fi passwords or wallet private keys.

**Preservation note:** The worker address is a public receiving identifier; this baseline contains no authentication secrets.
