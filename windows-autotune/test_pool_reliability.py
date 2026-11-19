"""Deterministic tests for passive pool reliability scoring and transitions."""
import csv
from datetime import datetime, timedelta, timezone
import tempfile
from pathlib import Path
import unittest

from pool_reliability import Ledger, assess, compare, endpoint_key


NOW = datetime(2026, 11, 19, 2, 0, 0, tzinfo=timezone.utc)


def profile(profile_id="a", host="pool-a.example", payout="solo", **changes):
    p = dict(id=profile_id, name=profile_id.upper(), host=host, port=3333,
             coin="DGB", algorithm="SHA256d", payout=payout, tls=False,
             enabled=True, username="SENSITIVE-WALLET", password="SENSITIVE-PASSWORD")
    return {**p, **changes}


def observation(p, number, status="subscribed", ms=35, when=NOW):
    time = when + timedelta(minutes=number)
    return dict(id=p["id"], name=p["name"], host=p["host"], port=p["port"],
                coin=p["coin"], algorithm=p["algorithm"], payout=p["payout"],
                tls=p["tls"], checked_at=time.isoformat(),
                subscribe_ok=status=="subscribed", stratum_status=status,
                subscribe_ms=ms if status=="subscribed" else None)


class TestReliability(unittest.TestCase):
    def test_one_fast_sample_cannot_qualify(self):
        p=profile()
        stats=assess([observation(p, -10)], NOW)
        self.assertEqual(stats["confidence"], "insufficient")
        self.assertFalse(stats["eligible"])
        self.assertEqual(stats["subscription_success_pct"], 100.0)
        # One success does not imply 100% reliable service.
        self.assertLess(stats["wilson_lower_pct"], 50)

    def test_six_decisive_samples_enable_evidence_comparison(self):
        p=profile()
        rows=[observation(p, -100+i) for i in range(6)]
        stats=assess(rows, NOW)
        self.assertTrue(stats["eligible"])
        self.assertEqual(stats["decisive"], 6)
        self.assertEqual(stats["confidence"], "preliminary")
        self.assertLess(stats["wilson_lower_pct"], 100)

    def test_unrecognized_response_is_not_outage(self):
        p=profile()
        rows=[observation(p, -20, "inconclusive"), observation(p, -19, "rejected"),
              observation(p, -18, "inconclusive"), observation(p, -17, "rejected")]
        stats=assess(rows, NOW)
        self.assertEqual(stats["decisive"], 2)
        self.assertEqual(stats["inconclusive"], 2)
        self.assertNotEqual(stats["state"], "degraded")

    def test_debounced_incident_and_recovery_only_once(self):
        p=profile()
        ledger=Ledger(Path("/does-not-exist/stratum.csv"), [p], NOW)
        for i in range(2):
            self.assertIsNone(ledger.record(p, observation(p,-20+i, "transport_error"), NOW))
        event=ledger.record(p, observation(p, -18,"transport_error"), NOW)
        self.assertEqual(event["kind"], "degraded")
        self.assertIsNone(ledger.record(p, observation(p,-17,"transport_error"), NOW))
        self.assertIsNone(ledger.record(p, observation(p,-16), NOW))
        recovered=ledger.record(p, observation(p,-15),NOW)
        self.assertEqual(recovered["kind"], "recovered")
        self.assertIsNone(ledger.record(p, observation(p,-14), NOW))
        self.assertEqual(ledger.report(p,NOW)["state"], "responsive")

    def test_unknown_breaks_failure_streak(self):
        p=profile()
        ledger=Ledger(Path("/does-not-exist/stratum.csv"), [p], NOW)
        for i,status in enumerate(["rejected","transport_error","inconclusive","rejected"]):
            self.assertIsNone(ledger.record(p, observation(p,-30+i,status), NOW))
        self.assertNotEqual(ledger.report(p,NOW)["state"],"degraded")

    def test_endpoint_identity_prevents_reusing_old_history(self):
        a=profile()
        b=profile(host="other.example")
        self.assertNotEqual(endpoint_key(a),endpoint_key(b))
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"history.csv"
            entry=observation(a,-10)
            with path.open("w",newline="",encoding="utf-8") as file:
                writer=csv.DictWriter(file,fieldnames=entry.keys())
                writer.writeheader()
                for i in range(7):writer.writerow(observation(a,-10+i))
            ledger=Ledger(path,[b],NOW)
            self.assertEqual(ledger.report(b,NOW)["observations"],0)

    def test_restart_preserves_incident_state_and_avoids_duplicate(self):
        p=profile()
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"history.csv"
            entry=observation(p,-10,"unreachable")
            with path.open("w",newline="",encoding="utf-8") as file:
                writer=csv.DictWriter(file,fieldnames=entry.keys())
                writer.writeheader()
                for i in range(3):writer.writerow(observation(p,-10+i,"unreachable"))
            ledger=Ledger(path,[p],NOW)
            self.assertEqual(ledger.report(p,NOW)["state"],"degraded")
            self.assertIsNone(ledger.record(p,observation(p,-5,"unreachable"),NOW))

    def test_no_stale_or_future_data_and_bad_timestamp(self):
        p=profile()
        rows=[observation(p,-30*24*60),observation(p,60),observation(p,-2)]
        rows.append({**observation(p,-1), "checked_at":"unparseable"})
        stats=assess(rows,NOW)
        self.assertEqual(stats["observations"],1)

    def test_latency_invalid_not_counted_but_subscription_is(self):
        p=profile()
        values=[observation(p,-i,ms="NaN") for i in range(6)]
        stats=assess(values,NOW)
        self.assertEqual(stats["decisive"],6)
        self.assertIsNone(stats["median_subscribe_ms"])

    def test_profile_comparison_groups_and_sample_gate(self):
        a=profile("a",host="a.example",payout="solo")
        b=profile("b",host="b.example",payout="solo")
        c=profile("c",host="c.example",payout="pps")
        with tempfile.TemporaryDirectory() as root:
            ledger=Ledger(Path(root)/"empty.csv",[a,b,c],NOW)
            for i in range(12):
                ledger.record(a,observation(a,-20+i),NOW)
                ledger.record(b,observation(b,-20+i,"subscribed" if i%4 else "rejected"),NOW)
                ledger.record(c,observation(c,-20+i),NOW)
            results=compare([a,b,c],ledger,NOW)
            self.assertEqual(len(results),2)
            solo=next(x for x in results if x["payout"]=="solo")
            self.assertEqual(solo["observed_leader"]["id"],"a")
            self.assertEqual(solo["qualifying_endpoints"],2)
            self.assertIn("not a profitability",solo["caveat"])
            self.assertFalse(any("password" in str(x).lower() for x in results))

    def test_unknown_latest_does_not_qualify_for_comparison(self):
        p=profile()
        with tempfile.TemporaryDirectory() as root:
            ledger=Ledger(Path(root)/"history.csv",[p],NOW)
            for i in range(6):
                ledger.record(p,observation(p,-10+i),NOW)
            self.assertEqual(len(compare([p],ledger,NOW)),1)
            ledger.record(p,observation(p,-1,"inconclusive"),NOW)
            self.assertFalse(ledger.report(p,NOW)["eligible"])
            self.assertEqual(compare([p],ledger,NOW),[])

    def test_rolling_limit_and_confidence(self):
        p=profile()
        rows=[observation(p,-1000+i) for i in range(60)]
        stats=assess(rows,NOW)
        self.assertEqual(stats["observations"],48)
        self.assertEqual(stats["confidence"],"moderate")


if __name__=="__main__":
    unittest.main()
