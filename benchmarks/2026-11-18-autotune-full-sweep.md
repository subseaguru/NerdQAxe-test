# Windows AutoTune v0.1 — completed first 12-candidate sweep

**Date:** 2026-11-18; user screenshot 16:30 CST, activity log UTC. All 12 candidates report PASS. Data recorded from dashboard screenshot; full persisted `data/results.csv` and `data/state.json` have not been independently examined.

|#|MHz|mV|10m GH/s|W|GH/W|Result|
|--:|--:|--:|--:|--:|--:|:--|
|1|595|1185|4851.1215|93.875|51.6764|PASS|
|2|590|1185|4807.7425|92.938|51.7309|PASS|
|3|575|1185|4690.2575|90.5|51.826|PASS|
|4|550|1185|4479.6065|87.75|51.0496|PASS|
|5|525|1185|4279.1655|85.5|50.0487|PASS|
|6|515|1185|4196.3325|84|49.9563|PASS|
|7|500|1185|4076.7515|82.375|49.4902|PASS|
|8|595|1180|4850.2655|93|52.1534|PASS|
|9|595|1170|4851.0455|91.625|52.9446|PASS|
|10|595|1160|4849.2315|89.625|54.1058|PASS|
|11|590|1180|4805.079|93|51.6675|PASS|
|12|590|1170|4800.05|91.625|52.388|PASS|

## Notable result and selection discrepancy

- **Best measured GH/W:** 595 MHz / 1160 mV (**54.1058 GH/W**) vs baseline 595 MHz / 1185 mV (**51.6764 GH/W**): **+4.70% GH/W**, -4.25 W (−4.53%), −1.89 GH/s (−0.039%).
- **Highest measured GH/s:** Original baseline 595 MHz / 1185 mV (**4851.1215 GH/s**). Marginally higher than 595/1170 (**4851.0455 GH/s**), which is within measurement variance.
- Controller activity log: `2026-11-18T22:06:35+00:00 SUCCESS: Best validated setting locked: 595 MHz / 1185 mV`. It re-applied the **original baseline**, even though a more energy-efficient candidate passed.
- **Root-cause hypothesis, source-verified:** `windows-autotune/autotune.py` lines 209–226 score `gh / watts` when `mode == 'efficiency'`, otherwise score `gh`. Lines 280–282 only adopt a new best when it beats current best by >1%. Since baseline has the highest GH/s, a run using **hashrate mode** would select it. An efficiency-mode run should adopt 595/1170 and then 595/1160. The screenshot omits the mode selector. **Do not assert a code bug without inspecting saved `data/state.json` -> `plan.mode`.**
- Recommend adding selected-goal prominently to final dashboard and a final log message explaining why the winner was chosen (objective, score and runner-up). Also consider tying decisions to more repeats and uncertainty than a fixed 1% threshold.
- The screen's `SUCCESS` only means algorithmic selection passed controller checks; it does **not** establish long-term safe voltage/stable shares.
- **Next**: inspect saved plan.mode and run a supervised extended 595/1160 mV test with rollback procedures before changing permanent settings. There is no autonomous miner-side rollback watchdog.

## Verification

Selection logic checked against current GitHub source `windows-autotune/autotune.py`; no runtime access to Windows controller. No changes to firmware or miner were made by this analysis.

## Confirmed selection mode from operator's exported session.json

The exported `session.json` subsequently supplied by the operator explicitly records `plan.mode = "hashrate"`, `status = "locked"`, and `selected = {frequency: 595, coreVoltage: 1185}`. Thus the locked baseline is **expected behavior for the selected hashrate objective**, not evidence of a code defect. The efficiency leader 595 MHz / 1160 mV remains the preferred candidate for a separate supervised efficiency/stability experiment. Keep this distinction visible in future UI and export logs.

## Short hardware capture after sweep — 16:34 CST

Operator-uploaded `logs_20261118_163434.txt` contains only 10 entries around 16:34:32–33 CST. ASIC history: **1m 4866.505 GH/s**, **10m 4843.454 GH/s**, **1h 4824.898 GH/s**, 1d 4791.407 GH/s. Input power **95.50 W** (single measurement), VR output about **1.18 V** rounded, ASIC **50.94°C**, regulator external **53.62°C**, regulator internal **60.5°C**, fan 0 **1922 RPM**, fan 1 reported **0 RPM** with controller requesting 100% for fan 1. Uptime monotonic **95,667.746 sec = 26h34m27.7s**. No Stratum, share, or WiFi diagnostics in the capture. Increased power and temperature vs earlier samples cannot alone be attributed to tuning because environmental and electrical conditions may differ. No fault evident in the brief snippet.
