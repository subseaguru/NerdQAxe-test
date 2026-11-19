"""Offline regression tests for compact persistent hour/day baselines."""
import csv
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import baseline_summary
from baseline_summary import BaselineSummaries
from log_export import build_archive
from miner_pool_observer import Correlator
from test_live_monitor_metrics import dashboard

NOW=datetime(2026,11,19,18,0,tzinfo=timezone.utc)


def sample(at, *, gh=4800, power=89.0, accepted=2, connected=True):
    return {
        "checked_at":at.isoformat(timespec="seconds"),
        "hashrate_1m_gh":gh,"hashrate_10m_gh":gh,
        "input_power_w":power,"asic_temp_c":47.0,
        "vr_temp_c":50.0,"efficiency_gh_per_w":round(gh/power,3),
        "fan0_rpm":1840, "fan0_duty_pct":98,
        "fan1_rpm":0, "fan1_duty_pct":98,
        "delta_accepted":accepted, "delta_rejected":0,
        "incident_count":0,"active_connected":connected,
        # Source values excluded from persisted summaries:
        "miner":"192.168.1.171",
        "user":"dgb1q-private-must-not-persist",
        "raw_stratum":"mining.authorize password secret"
    }


class SummaryTests(unittest.TestCase):
    def test_hourly_and_daily_weighted_means_and_counts(self):
        with tempfile.TemporaryDirectory() as root:
            bs=BaselineSummaries(Path(root)/"baseline_rollups.json")
            bs.set_target("miner-a")
            bs.observe(sample(NOW,gh=4000,power=80,accepted=2))
            bs.observe(sample(NOW+timedelta(minutes=1),gh=6000,power=100,accepted=3,connected=False))
            bs.observe(sample(NOW+timedelta(hours=1),gh=5000,power=90,accepted=None))
            state=bs.public()
            self.assertEqual(len(state["hourly"]),2)
            older=state["hourly"][1]
            self.assertEqual(older["samples"],2)
            self.assertEqual(older["metrics"]["hashrate_10m_gh"]["avg"],5000)
            self.assertEqual(older["metrics"]["input_power_w"]["avg"],90)
            self.assertEqual(older["shares_accepted_delta"],5)
            self.assertEqual(older["share_delta_intervals"],2)
            self.assertEqual(older["connected_samples"],1)
            self.assertEqual(older["sample_coverage_pct"],3.3)
            day=state["daily"][0]
            self.assertEqual(day["samples"],3)
            self.assertEqual(day["shares_accepted_delta"],5)
            self.assertEqual(day["share_delta_intervals"],2)
            self.assertTrue(day["partial"])

    def test_restart_duplicate_minute_not_counted_twice(self):
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/"baseline_rollups.json"
            bs=BaselineSummaries(file);bs.set_target("miner-a")
            self.assertTrue(bs.observe(sample(NOW)))
            bs=BaselineSummaries(file);bs.set_target("miner-a")
            self.assertFalse(bs.observe(sample(NOW+timedelta(seconds=35))))
            self.assertTrue(bs.observe(sample(NOW+timedelta(minutes=1))))
            self.assertEqual(bs.public()["hourly"][0]["samples"],2)
            self.assertEqual(bs.public()["hourly"][0]["shares_accepted_delta"],4)
            payload=file.read_text()
            self.assertNotIn("192.168.1.171",payload)
            self.assertNotIn("private-must-not-persist",payload)
            self.assertNotIn("mining.authorize",payload)

    def test_cross_midnight_and_two_miners_are_isolated(self):
        with tempfile.TemporaryDirectory() as root:
            bs=BaselineSummaries(Path(root)/"baseline_rollups.json")
            bs.set_target("miner-a")
            bs.observe(sample(NOW+timedelta(hours=5,minutes=59)))
            bs.observe(sample(NOW+timedelta(hours=6)))
            self.assertEqual(len(bs.public()["daily"]),2)
            bs.set_target("miner-b")
            self.assertEqual(bs.public()["daily"],[])
            bs.observe(sample(NOW+timedelta(hours=6,minutes=1)))
            self.assertEqual(bs.public()["daily"][0]["samples"],1)
            bs.set_target("miner-a")
            self.assertEqual(len(bs.public()["daily"]),2)

    def test_hard_file_size_cap_evicts_old_hours_first(self):
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/"baseline_rollups.json"
            with patch.object(baseline_summary,"MAX_FILE_BYTES",5000):
                bs=BaselineSummaries(file)
                bs.set_target("miner-a")
                for i in range(45):
                    bs.observe(sample(NOW+timedelta(hours=i)))
                self.assertLessEqual(file.stat().st_size,5000)
                self.assertEqual(bs.public()["hourly"][0]["period_utc"],
                                 (NOW+timedelta(hours=44)).strftime("%Y-%m-%dT%H:00Z"))
                # Daily trends survive after detailed hours have been evicted.
                self.assertGreaterEqual(len(bs.public()["daily"]),1)

    def test_old_compact_minute_csv_seeded_once(self):
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/"miner_pool_checks.csv"
            with file.open("w",encoding="utf-8",newline="") as out:
                fields=["checked_at","miner","hashrate_10m_gh","input_power_w",
                        "delta_accepted","delta_rejected","active_connected","incident_count"]
                writer=csv.DictWriter(out,fieldnames=fields)
                writer.writeheader()
                for i in range(3):
                    writer.writerow({"checked_at":(NOW+timedelta(minutes=i)).isoformat(),
                                     "miner":"miner-a","hashrate_10m_gh":4800+i*10,
                                     "input_power_w":89,"delta_accepted":2,
                                     "delta_rejected":0,"active_connected":"True",
                                     "incident_count":0})
                writer.writerow({"checked_at":(NOW+timedelta(minutes=4)).isoformat(),
                                 "miner":"other", "hashrate_10m_gh":9000,
                                 "input_power_w":190,"delta_accepted":9,
                                 "delta_rejected":0,"active_connected":"True",
                                 "incident_count":0})
            bs=BaselineSummaries(Path(root)/"baseline_rollups.json")
            bs.set_target("miner-a")
            self.assertEqual(bs.import_previous_minute_history(file),3)
            self.assertEqual(bs.import_previous_minute_history(file),0)
            self.assertEqual(bs.public()["hourly"][0]["samples"],3)
            self.assertEqual(bs.public()["hourly"][0]["shares_accepted_delta"],6)
            bs2=BaselineSummaries(Path(root)/"baseline_rollups.json")
            bs2.set_target("miner-a")
            self.assertEqual(bs2.public()["hourly"][0]["samples"],3)

    def test_correlator_persists_and_exports_summaries(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"miner_pool_checks.csv"
            watcher=Correlator(path)
            watcher.set_target("192.168.1.171")
            watcher.observe(dashboard(),now=NOW)
            snapshot=watcher.snapshot()
            self.assertTrue(snapshot["summaries"]["available"])
            row=snapshot["summaries"]["hourly"][0]
            self.assertEqual(row["metrics"]["input_power_w"]["avg"],88.5)
            archive=build_archive(Path(root))
            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                self.assertIn("baseline_rollups.json",z.namelist())
                body=z.read("baseline_rollups.json").decode("utf-8")
                self.assertIn("hourly",body)
                self.assertNotIn("dgb1-secret-wallet",body)


if __name__=="__main__":
    unittest.main()
