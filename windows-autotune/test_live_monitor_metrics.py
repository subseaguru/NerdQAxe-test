"""Regression tests based on omissions found in the first real miner baseline."""
from datetime import datetime, timedelta, timezone
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autotune
from data_retention import append_csv
from miner_pool_observer import Correlator, COLUMNS

NOW=datetime.now(timezone.utc).replace(second=0,microsecond=0)  # Keep retention tests valid beyond their creation day.


def dashboard(*, watts=88.5, gh10=4846, asic=46.9, vr=49.2, rpm0=1845):
    return {
        "system":{"uptime":20000,"shutdown":False,"boardError":0},
        "performance":{"hashRate1m":4840,"hashRate10m":gh10,"sharesAccepted":728,
                       "sharesRejected":0,"asicCount":4,"frequency":595,
                       "chips":[{"errorHashRate":0} for _ in range(4)]},
        "power":{"watts":watts},
        "thermal":{"asicTemp":asic,"vrTemp":vr,
                   "fans":[{"speed":96,"rpm":rpm0},{"speed":96,"rpm":0}]},
        "stratum":{"pools":[{"host":"test.example","port":3333,
                            "active":True,"connected":True,
                            "user":"dgb1-secret-wallet-never-persist"}]}
    }


class TestLiveBaseline(unittest.TestCase):
    def test_compact_telemetry_contains_actual_power_temperature_efficiency_and_fan(self):
        with tempfile.TemporaryDirectory() as base:
            f=Path(base)/"miner.csv"
            c=Correlator(path=f)
            c.set_target("127.0.0.1")
            row=c.observe(dashboard(),now=NOW)
            self.assertEqual(row["input_power_w"],88.5)
            self.assertEqual(row["hashrate_10m_gh"],4846.0)
            self.assertEqual(row["asic_temp_c"],46.9)
            self.assertEqual(row["vr_temp_c"],49.2)
            self.assertEqual(row["efficiency_gh_per_w"],round(4846/88.5,3))
            self.assertEqual(row["fan0_rpm"],1845)
            self.assertEqual(row["fan1_rpm"],0)
            self.assertEqual(row["fan0_duty_pct"],96)
            csvrows=list(csv.DictReader(f.open()))
            self.assertEqual(len(csvrows),1)
            self.assertEqual(float(csvrows[0]["input_power_w"]),88.5)
            self.assertNotIn("dgb1-secret",f.read_text())

    def test_live_tiles_refresh_on_every_observation_without_raw_payload_retention(self):
        c=Correlator()
        c.set_target("127.0.0.1")
        original=autotune.STATE["latest"]
        try:
            with patch.object(autotune,"persist") as saved:
                self.assertTrue(c.poll(lambda:dashboard(watts=88.3),on_sample=autotune.update_live_snapshot))
                self.assertEqual(autotune.STATE["latest"]["watts"],88.3)
                self.assertTrue(c.poll(lambda:dashboard(watts=89.1),on_sample=autotune.update_live_snapshot))
                self.assertEqual(autotune.STATE["latest"]["watts"],89.1)
                self.assertNotIn("stratum",autotune.STATE["latest"])
                self.assertNotIn("user",autotune.STATE["latest"])
                self.assertEqual(saved.call_count,2)
        finally:
            autotune.STATE["latest"]=original

    def test_ui_update_failure_not_treated_as_miner_pool_loss(self):
        c=Correlator()
        c.set_target("127.0.0.1")
        def fail(_):
            raise ValueError("UI callback unavailable")
        self.assertTrue(c.poll(lambda:dashboard(),on_sample=fail))
        self.assertIsNone(c.snapshot()["last_error"])
        self.assertEqual(c.snapshot()["latest"]["active_connected"],True)

    def test_old_csv_schema_migrates_without_erasing_baseline(self):
        with tempfile.TemporaryDirectory() as base:
            path=Path(base)/"miner.csv"
            old=["checked_at","miner","uptime_s","hashrate_1m_gh"]
            a={"checked_at":(NOW-timedelta(minutes=1)).isoformat(),
               "miner":"127.0.0.1","uptime_s":100,"hashrate_1m_gh":4820}
            with path.open("w",encoding="utf-8",newline="") as f:
                w=csv.DictWriter(f,fieldnames=old)
                w.writeheader()
                w.writerow(a)
            b={"checked_at":NOW.isoformat(),"miner":"127.0.0.1",
               "uptime_s":160,"hashrate_1m_gh":4840,"input_power_w":88.7}
            append_csv(path,COLUMNS,b,identity=("miner",),limit=60,now=NOW)
            rows=list(csv.DictReader(path.open()))
            self.assertEqual(len(rows),2)
            self.assertEqual(float(rows[0]["hashrate_1m_gh"]),4820)
            self.assertEqual(rows[0]["input_power_w"],"")
            self.assertEqual(float(rows[1]["input_power_w"]),88.7)


if __name__=="__main__":unittest.main()
