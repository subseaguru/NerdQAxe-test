# SoloPool DigiByte SHA-256 snapshot — 2026-11-18

**Source:** User-provided JSON from their [DGB SHA256d solo-mining worker page](https://dgb-sha.solopool.org/miner/dgb1qm2n4lw7dd7m9689j755v6eewx9rfnm0s3lf54x). Values are copied from the provided snapshot, not independently retrieved. Historical pool baseline: [2026-11-17 snapshot](2026-11-17-solopool-baseline.md).

## Snapshot details

- Worker ID: `0`; onlineWorkers **1**, offlineWorkers **0**, deadWorkers **0**; totalWorkers **1**.
- Instantaneous / current *pool-estimated* hashrate: `3,873,993,351,774 H/s` = **3.873993 TH/s**.
- Average *pool-estimated* hashrate: `5,035,734,052,067 H/s` = **5.035734 TH/s**.
- Worker-reported `validShares`: **94**; `invalidShares`: **0**; `staleShares`: **0**.
- `lastShare`: `1795014791` = **2026-11-18 15:13:11 UTC / 09:13:11 CST**.
- `roundShares`: **85,737,500**.
- `bestShare`: **702,506,977**.
- `totalBlocks`: **0**, `lastBlockTime=null`.
- Worker `port` field: **250,000**, interpreted as assigned share difficulty in this API record, not a TCP port.

## Delta from earlier snapshot

| Item | 2026-11-17, 13:10:57 CST (last share) | 2026-11-18, 09:13:11 CST (last share) | Difference |
| --- | ---: | ---: | ---: |
| Pool instantaneous estimated hashrate | 5.738525 TH/s | 3.873993 TH/s | −32.49% |
| Pool average estimated hashrate | 6.136799 TH/s | 5.035734 TH/s | −17.94% |
| `validShares` | 31 | 94 | **Do not interpret as cumulative +63 shares** |
| `invalidShares` | 0 | 0 | Both snapshots zero |
| `staleShares` | 0 | 0 | Both snapshots zero |
| `roundShares` | 7,362,500 | 85,737,500 | **+78,375,000** |
| `bestShare` | 702,506,977 | 702,506,977 | No new personal-best share |
| `totalBlocks` | 0 | 0 | No blocks reported |

**Time between last-share timestamps:** **72,134 s = 20 h, 2 min, 14 s**. NOTE: these are last-share timestamps, **not necessarily exact capture timestamps**.

## Crucial pool counter interpretation

SoloPool.org's [official FAQ](https://solopool.org/faq) explicitly states that worker share counts shown on the site reflect **the last six hours**, not the miner's lifetime. Thus 31 vs. 94 is a rolling-window comparison, not total accepted shares accumulated between snapshots.

The same FAQ states pool hashrate is estimated from submitted shares and can take up to 30 minutes to stabilize. Short-term pool rates can deviate greatly from the hardware hash rate. The chart includes pool estimates above 10 TH/s while four BM1370 ASICs physically report ~4.85 TH/s, demonstrating that variance.

## Derived work estimate — conditional on `roundShares` meaning

If `roundShares` is the accumulated **difficulty-weighted accepted share contribution**, and is not reset between the snapshots, the increase of **78,375,000** difficulty units is equivalent to **313.5 shares at difficulty 250,000**. Taking the 72,134-second separation between last-share timestamps, this implies an approximately **4.667 TH/s** pool-accounted work rate using `difficulty_units * 2^32 / seconds`. This is about 3.8% under the ASIC's ~4.85 TH/s, broadly plausible given share-arrival noise. **This is an analytical hypothesis, not a verified SoloPool API definition of roundShares**.

Additionally, the first snapshot was at ~13:11 CST on November 17, whereas the experimental firmware booted at ~14:00 CST. Consequently the 20-hour pool counter delta spans roughly **49 minutes before the upgrade** and **19 hours after**; it is *not* a clean post-upgrade-only measurement. For a correct A/B test, distinguish these intervals.

## Chart preservation (selected provided samples)

The user-provided chart uses 10-minute sample timestamps. Selected entries (H/s) are shown below:

```csv
timestamp,estimated_hashrate_hs
1795014600,3873993351774
1795014000,5410793066069
1795013400,7683304644007
1795012800,9068765405405
1795012200,10563432296296
1795008600,4866818465722
1795002000,3217203967041
1794996000,6891796046213
1794990000,7513460600509
1794984000,4931076114811
1794978000,8488077660079
1794972000,4990279584818
1794966000,5605380751740
1794960000,5657890173302
1794954000,2801065627826
1794948000,3785223821387
1794942600,4285172615735
1794937200,3579139413333
1794936600,0
```

**Historical chart recalculation caveat:** Yesterday's snapshot reported `1794942600` as `5,738,525,187,648 H/s`, but today's JSON reports the **same timestamp** as `4,285,172,615,735 H/s`. The chart point is thus not immutable across API calls; do not regard a single chart bucket as a fixed measurement.

## Integrated hardware evidence

See [overnight firmware comparison](2026-11-18-overnight-vs-original.md):
- 19+ hour uninterrupted *device boot session* shown by uptime counters.
- ~4.85 TH/s physical ASIC hashrate, close to original ~4.85 TH/s.
- Four BM1370 chips active; 10 / 10 submitted shares accepted during the recent 33-minute log window.
- No Wi-Fi or Stratum disconnect messages in that log window. The saved capture **does not cover the entire overnight period**.

## Conclusion

**Pool account active and producing accepted shares; no invalid/stale shares reported in either point-in-time snapshot.** The current low pool-estimated hashrate is insufficient evidence of an ASIC hashrate regression. These observations corroborate basic ongoing mining operation, but **do not prove Wi-Fi outage recovery, improvement over original firmware, or uninterrupted pool connectivity throughout all 19 hours**.

No firmware source changes warranted from these statistics alone.
