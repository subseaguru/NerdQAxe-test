# November 18, 2026 — Windows AutoTune v0.2 export validation

**Source:** User-uploaded `NerdQAxe-AutoTune-Logs-2026-11-18.zip` (1026 bytes), read directly and inspected after export. The archive is a real ZIP with three entries, but it **does not contain the original completed 12-candidate sweep**.

| Archive entry | Uncompressed bytes | Finding |
| --- | ---: | --- |
| `events.jsonl` | 122 | Only event: connected to 192.168.1.171 at 2026-11-18T22:37:00Z |
| `session.json` | 734 | `status: idle`; `results: []`; `baseline: null`; `plan: null`; `selected: null` |
| `manifest.json` | 333 | Generated at 2026-11-18T22:37:18Z; reports `results.csv: absent or unsafe` and `pool_checks.csv: absent or unsafe` |
| `results.csv` | — | **Not present** |
| `pool_checks.csv` | — | **Not present** |

## Observation

The export endpoint functions, but the active v0.2 process was reading a dataset that did not include the original v0.1 result files. The v0.1 `session.json` previously supplied in the conversation includes `status: locked`, all 12 passing candidates, `plan.mode: hashrate` and `selected: 595 MHz / 1185 mV`. The new export's session lacks all of these. This is evidence of **different local controller data or overwritten data**; it does not establish which of those occurred.

The new session shows 2026-11-18T22:37:00Z: `gh: 4847.437`, `gh1m: 4838.212`, `watts: 95.625`, `asic_temp: 50.875`, `accepted: 426`, `rejected: 0`, 4 chips.

## Recovery recommendation

1. Stop controller only when no tuning run is active.
2. Search the original Windows folder, e.g. `Downloads\NerdQAxe-AutoTune-Windows-v0.1\nerdqaxe_autotune\data\`, for `results.csv`, `events.jsonl`, `session.json`, and `pool_checks.csv`. Do not overwrite the original.
3. Back up both old and new data folders before merging.
4. Restore the original data files **to the data directory adjacent to the v0.2 `autotune.py`** while controller is stopped, or run the v0.2 code from the original folder while preserving old `data`.
5. Restart v0.2, use Download All AutoTune Logs again; verify ZIP manifest includes results file and JSON results length 12 before considering migration successful.
6. If old files were overwritten, do **not** run another sweep merely to recover this record. The previously supplied v0.1 `results.csv` and `session.json` uploads may be used to reconstruct the preserved records.

## Engineering follow-up

- Provide an explicit existing-data-directory selector or migration wizard with backups, rather than silently creating a new empty session when installing to a second folder.
- Alert clearly in UI when export contains **zero test results**, and show ZIP manifest omitted-file reasons.
- Add a diagnostic route to show active `data` folder and result counts. Do not automatically search user home for private files.
- Export unit tests passed offline, but **the user's real upgrade exposed a data migration / discoverability gap**; do not call v0.2 fully validated until recovery.
