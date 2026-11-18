# Pool selection sources and compatibility register

**Project:** NerdQAxe++ (4 × BM1370) / SHA-256d / Windows AutoTune  
**Recorded:** 2026-11-18  
**Status:** Source catalog for a future optional AI-assisted or unattended pool selector. NO automatic switching in v0.1.

## Added discovery source — MiningPoolStats

- Homepage: https://miningpoolstats.stream/
- **DigiByte SHA-256-specific pool listing:** https://miningpoolstats.stream/index2.php?page=digibyte-sha
- Bitcoin SHA-256 listing: https://miningpoolstats.stream/bitcoin
- Purpose: discover candidate pools and compare their reported fees, payout arrangements, pool/network hashrate, network difficulty, blocks found, last block, and historical performance.
- The DGB SHA256 page says it refreshes approximately **every 3 minutes**; this is a page's published cadence, not an API guarantee.
- This page specifically distinguishes the five DGB algorithms: SHA-256, Scrypt, Qubit, Skein, Odocrypt. The NerdQAxe++ can mine **SHA-256d only**. Never suggest any of the other DGB algorithms to this device.
- **Access constraint:** Human-readable pages verified. No official, authenticated, documented machine API for MiningPoolStats was verified. The future software must NOT assume a stable JSON endpoint or scrape aggressively; first determine permitted automation/access/rate limits. If unstructured website data fails to load, record it as unavailable and skip scoring that field.
- MiningPoolStats itself warns that **PPS values are reported by pools and actual earnings may differ**. Use cross-checks against primary pool documentation, miner Stratum data and pool-side share/acceptance observations.
- Keep source provenance (URL, fetch UTC, source timestamp if supplied, currency, units, and data confidence) with every measurement. Never interpret cached/stale pages as real-time.

## Added discovery and machine-data source — Minerstat

- Mining pool catalog: https://minerstat.com/pools
- **Official mining data API documentation:** https://minerstat.com/api-docs
- Developer portal/API-key entry: https://minerstat.com/api-docs (follow the portal link from here).
- Additional mining tools: https://minerstat.com/tools (includes a Stratum endpoint TCP/pool-status checker).
- The live catalog presents **96 listed pools** at the time inspected, their supported coins and fee data, and claims continuous status checking with dead pools delisted. **This is discovery information, not a proof that all pools support DGB/BCH SHA-256d or accept this miner.**
- Minerstat advertises a documented API for **coins, hardware, algorithms, pools, network data, profitability rankings and freshness metadata**. This makes it a stronger candidate for automated machine ingestion than undocumented website scraping.
- **Free tier at inspection:** 100 API requests per month, free responses capped at 20 results. Developer tier advertised at 5,000 requests/month. These are published plan details that can change; check before implementation. At the free limit, polling once every six hours (~120 calls/month) would exceed allowance **even with only one request per scan**; prefer caching, conditional requests if offered and a configurable budget, e.g. <=3 calls/day (~90/month) for one endpoint, leaving headroom.
- Do not build against guessed v3 endpoint paths, credentials or return schemas: inspect official API documentation, authenticate, verify specific endpoint contracts and license/rate limits before enabling.
- Store the API key locally, never in public GitHub or in AI prompts. Track request budgets, expiry, missing fields, stale timestamps, upstream outages, and currency/algorithm consistency.
- Suggested data roles: (1) Minerstat catalog + API for candidate discovery and comparable recent mining economic metrics; (2) MiningPoolStats for independent cross-check; (3) verified official pool terms/configuration for fee/payout/Stratum endpoint; (4) **our actual NerdQAxe++ device and pool-side accepted/stale shares** for operational score.
- **Safety:** An AI may rank candidate pool *IDs*, but cannot invent pool endpoints or replace the operator's approved payout wallet. Only validated, configured SHA-256d destinations may enter the automatic switching process.

### Current primary source websites

1. https://minerstat.com/pools — searchable catalog of pools and supported coins/fees.
2. https://minerstat.com/api-docs — documented mining data API, key registration and usage limits.
3. https://miningpoolstats.stream/ — independent aggregation/discovery.
4. https://miningpoolstats.stream/index2.php?page=digibyte-sha — DGB SHA-256 listings.
5. https://solopool.org/ — SoloPool coin overview; advertised pool fee 2% from Sep 1, 2026 (reconfirm when used).
6. https://dgb-sha.solopool.org/ — DGB SHA256 SoloPool official site.
7. https://bch.solopool.org/ — Bitcoin Cash SoloPool official site.

## Configurations recorded from user's November 18 screenshots

These are **two chain-specific profiles** saved in the physical miner's NerdOS Settings. Do not confuse these with two interchangeable mining servers for the same coin. The usernames in screenshots are **payout wallet addresses**; full wallet/user identifiers are intentionally not committed to this public GitHub repository. Keep them in private local software settings and never transmit them to an arbitrary AI API. Never send wallet seeds, private keys or passwords.

| Configuration | Primary (slot 0) | Fallback (slot 1) |
| --- | --- | --- |
| Coin | DigiByte (**DGB**, SHA256d) | Bitcoin Cash (**BCH**, SHA256d) |
| Stratum version | V1 | V1 |
| Host | `us1.solopool.org` | `us1.solopool.org` |
| TCP port | `8004` | `8002` |
| Username format | DGB `dgb1...` payout address | BCH cashaddr-style `qq7...` payout address |
| TLS | Off | Off |
| Extranonce subscribe | Off | Off |
| Coinbase verification | Off | Off |
| Password | Masked in screenshot; not recovered | Masked in screenshot; not recovered |
| Intended mode | FAILOVER, primary preferred | FAILOVER, only if primary unusable |
| TCP Keepalive | On, shared setting | On, shared setting |

The SoloPool naming and port configuration for BCH 8002 are corroborated by a separately published hardware setup guide, but reconfirm both coins' official help/config pages before an unattended switch. Never derive coin identity solely from an IP or a port without a trusted pool definition.

## Coin and pool identity resolution — REQUIRED future controller behavior

The operator wants the future AI selector to distinguish coins and mining protocols automatically from **both the configured wallet/Stratum username** and the **pool website + hostname + port**. Implement this as *inference plus deterministic validation*, never guesswork:

1. **Parse the miner's existing primary and fallback configuration** from `GET /api/v2/settings`. Treat each entry as an independent profile with `host, port, username, protocol, tls, password-presence`. Do not expose credentials or full payout addresses to the AI service.
2. **Classify the payout username/address with a chain-aware parser and checksum validation**, handling common pool formats `address.worker`, `account.worker`, pool login names, and explicit chain prefixes. A `dgb1...` SegWit address suggests DigiByte (verify DGB checksum/network and supported address scheme); a bare `qq...` CashAddr payload suggests BCH but is not self-describing without its `bitcoincash:` network prefix and checksum context. Account names and generic shared-format addresses are **ambiguous**, not positive coin identification. Different coins may share address formats or overlapping character patterns; no single regex or leading letters constitute proof of ownership or payout eligibility.
3. **Resolve the pool website, documented coin page and exact Stratum host:port** against a curated, attributed registry. Web domains such as `us1.solopool.org` can serve several coins simultaneously; the **documented endpoint/port mapping is specific to each pool** and may change. DNS resolution, TCP reachability and website title alone are not authoritative chain identification. Verify from an operator-approved official source and record `verified_at`.
4. **Cross-check both signals; reject temporarily and investigate automatically.** If the wallet evidence and documented endpoint disagree, are incomplete, or cannot be validated, set the candidate to `PENDING_INVESTIGATION` and **reject that candidate for the current switch cycle**. This is not a permanent ban and must **not** disrupt the existing, working miner configuration. Queue independent confirmation from the pool's official website/documentation, authenticated Stratum work details, block template/coinbase and network difficulty where available, and a second reliable source if possible. Re-evaluate when evidence arrives; log the sources, timestamps, contradictions and decision. Escalate to operator review only if evidence remains contradictory or the pool/wallet association cannot be established. In particular, a successful `mining.subscribe`/`mining.authorize` exchange does *not* prove that shares will receive the intended coin payout.
5. **Enforce hardware algorithm separately**: the four BM1370 ASICs support SHA-256d, not every coin appearing on MiningPoolStats or Minerstat. The same ASIC can potentially mine BTC, BCH, DGB-SHA256 etc., but the target chain, payout network and economics differ.
6. **Preserve operator-approved wallet per chain.** Maintain an encrypted/local-only address allowlist keyed by `coin + network + payout_method`; the AI only receives masked identifiers and a verified candidate profile ID, and cannot generate or overwrite the wallet. Never silently convert addresses or substitute pool registration accounts.
7. **Classify uncertainty explicitly**: `VERIFIED` (valid payout format + documented endpoint + compatible algorithm + configured authorization + chain verification), `PROBABLE` (consistent but missing independent evidence), `PENDING_INVESTIGATION` (automatic switch temporarily rejected while an evidence-gathering workflow runs), `AMBIGUOUS`, `CONFLICT`, `INVALID`. Only `VERIFIED` configurations may be considered by an automatic switcher. `AMBIGUOUS`/`CONFLICT` results should be moved into `PENDING_INVESTIGATION` for independent source checks rather than silently discarded. If confirmation resolves the discrepancy, reclassify and retry eligibility on the next decision cycle; if unresolved, hold the candidate and report why. Failing a post-switch accepted-share and payout/coinbase check triggers rollback.
8. **Support intentional multi-coin switching** only after operator opt-in, wallet registration for each coin, and defensible net-reward comparisons. Do not assume a lower-difficulty coin gives better economic value or makes solo work less risky; compare expected reward value, fees and volatility/variance, and record policy.

### Evidence already supplied from NerdOS screenshots

- **Primary slot:** `us1.solopool.org:8004` + DGB `dgb1...` payout-format username; website shown `dgb-sha.solopool.org`; **DGB SHA-256d profile**. Current source confidence: user screenshot configuration plus referenced pool website.
- **Fallback slot:** `us1.solopool.org:8002` + BCH CashAddr-style `qq...` username; website `bch.solopool.org`; **BCH SHA-256d profile**, *not* a second DGB endpoint. Bare CashAddr requires prefix-aware network validation for conclusive checksum.
- Both slots reuse the same hostname and Stratum V1 protocol, illustrating why hostname-only classification is unsound.
- Screenshots reveal only masked passwords. No keys/private wallet material were extracted or should be placed in GitHub.
- A pool profile's displayed wallet and endpoint are user-entered settings, not independent evidence of actual payout; verify supported coin and intended reward distribution before autonomous operation.

### Suggested internal output (example, no real wallet)

```json
{
  "profile_id": "primary-solopool-dgb",
  "coin": "DGB",
  "network": "mainnet",
  "algorithm": "SHA256d",
  "pool_host": "us1.solopool.org",
  "pool_port": 8004,
  "address_type": "DGB-segwit",
  "wallet_match": "valid-format-pending-chain-check",
  "endpoint_match": "documented-pool-mapping-pending-current-check",
  "identity_status": "PROBABLE",
  "safe_to_auto_switch": false,
  "reasons": ["Wallet prefix and port indicate DGB; independent endpoint and payout verification required"]
}
```

**Implementation status:** This is a specification recorded for later work, **not yet implemented in the Windows AutoTune controller**. Current v0.1 pool monitoring remains advisory-only.

## Pool scoring model (future feature only)

### Stage 1: eligibility filters (non-negotiable)

1. Hardware-compatible **SHA256d** chain and authorized coin. Chain may change only if the operator explicitly enables multi-coin operation and has provided/verified a correct payout address for that coin.
2. Verified, reachable Stratum V1 or other protocol actually supported by the installed firmware; correct endpoint/port/TLS and suitable share difficulty.
3. Verified payout conditions: wallet chain format, fee, coinbase handling, minimum payout where applicable, payout custody and reputation. Confirm that direct-to-wallet solo reward handling is supported for a solo profile.
4. No external source or AI model may supply or replace payout addresses. Operator maintains a private, per-coin **wallet allowlist**; candidate configurations must preserve the allowlisted address for the chosen coin.
5. Pool must pass actual Stratum subscribe/authorize/job sanity checks, not merely a successful TCP connect. Miner-side accepted/rejected/stale shares and interruptions must be considered.
6. Reject records with stale, missing or contradictory measurements; avoid switching based only on an LLM-generated ranking.

### Stage 2: compare *eligible* pools

- Measured miner-to-pool (not just Windows-to-pool) connection stability, reconnect count, TCP/Stratum availability, job latency and rejected/stale share rate.
- Advertised and independently checked fee, solo/pooled payout model, settlement reliability, reward attribution/coinbase verification, minimum threshold.
- Network difficulty and block rewards/prices, but include variance and the **very low** solo block probability at ~4.85 TH/s. A pool with more hashrate does not make a solo ASIC mathematically more likely to solve a given chain's block unless the change also changes coin, reward policy, fees or share processing.
- Expected net value **per unit time / power** when (and only when) comparable dependable price, reward, difficulty and fee inputs exist.
- Confidence interval, repeated observations, minimum stay/cooldown, switching downtime/cost and hysteresis.

### Stage 3: controlled switch

- Mode off by default; never enabled merely because this source file exists.
- AI may propose a **candidate ID** and plain-English rationale only; deterministic software validates it against approved pool profiles, wallet allowlist, protocol, schedule and safety constraints. Unknown/conflicting coin identity suspends **that candidate** while the controller investigates, rather than stopping all mining or discarding it forever.
- Snapshot both original pool configurations including all original fields. Preserve the operator's privacy and passwords; restore original profile on connectivity/auth/accepted-share failure.
- Do not overwrite both primary and fallback with unverified pools. Have a last-known-good fallback, miner-resident safeguards, and a separate user-visible event record.
- Separate *ASIC tuning* from *pool switching* so observed hashrate or accepted-share changes can be attributed to one change at a time.
- Automatic action must be auditable with timestamps, source URLs, scores, applied changes, and rollback results.

## User-supplied mining source intake format (template)

```json
{
  "id": "unique-pool-profile",
  "coin": "DGB",
  "algorithm": "SHA256d",
  "pool_name": "Pool name",
  "pool_web_url": "https://...",
  "source_stats_url": "https://miningpoolstats.stream/...",
  "stratum_host": "hostname.example",
  "stratum_port": 0,
  "protocol": "stratum-v1",
  "tls": false,
  "mode": "solo",
  "fee_percent": null,
  "share_difficulty": null,
  "verified_wallet_chain": false,
  "payout_type": "unknown",
  "region": "unknown",
  "operator_approved": false,
  "source_verified_at_utc": null,
  "notes": ""
}
```

**Documentation only:** The Windows AutoTune v0.1 pool checker remains read-only. This register does NOT change the miner's primary/fallback configuration, install AI support, add a MiningPoolStats API, or change firmware.
