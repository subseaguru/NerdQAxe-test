"""Offline tests for pinned NerdOS v1.1.2 miner/pool telemetry correlation."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import threading
import unittest

from miner_pool_observer import Correlator, decode

NOW = datetime(2026, 11, 19, 3, 0, tzinfo=timezone.utc)


def dashboard(*, uptime=2000, gh=4850, accepted=50, rejected=0,
              host="dgb-a.example", port=3333, active=True, connected=True,
              shutdown=False, board_error=0, dual=False):
    pools=[dict(host=host,port=port,active=active,connected=connected,
                user="dgb1SECRETADDRESSORUSER",verifyBlocked="",
                pingRtt=15,pingLoss=0)]
    if dual:
        pools.append(dict(host="pool-b.example",port=4444,active=True,
                          connected=True,user="dgb1OTHERSECRETADDRESS"))
    return dict(system=dict(uptime=uptime,shutdown=shutdown,boardError=board_error),
                performance=dict(hashRate1m=gh,sharesAccepted=accepted,
                                 sharesRejected=rejected),
                stratum=dict(poolMode=0,activePoolMode=0,usingFallback=False,
                             pools=pools))


def pc_health(host="dgb-a.example",port=3333,status="subscribed",
              at=NOW):
    return dict(results=[dict(host=host,port=port,stratum_status=status,
                              checked_at=at.isoformat(),subscribe_ok=status=="subscribed")])


class TestMinerPoolCorrelation(unittest.TestCase):
    def watch(self):
        events=[]
        with tempfile.TemporaryDirectory() as folder:
            pass
        observer=Correlator(event=lambda lvl,msg:events.append((lvl,msg)))
        observer.set_target("192.168.1.171")
        return observer,events

    def test_contract_and_discard_wallet(self):
        sample=decode(dashboard())
        self.assertEqual(sample["pools"][0]["host"],"dgb-a.example")
        self.assertEqual(sample["pools"][0]["index"],0)
        self.assertNotIn("dgb1SECRET",str(sample))
        self.assertNotIn("user",sample["pools"][0])

    def test_invalid_stratum_missing_not_silent_disconnection(self):
        raw=dashboard()
        del raw["stratum"]
        with self.assertRaisesRegex(ValueError,"stratum"):
            decode(raw)
        raw=dashboard()
        del raw["stratum"]["pools"][0]["connected"]
        with self.assertRaisesRegex(ValueError,"connected"):
            decode(raw)
        raw=dashboard()
        raw["performance"]["sharesAccepted"]=True
        with self.assertRaises(ValueError):
            decode(raw)

    def test_first_sample_never_generates_share_delta(self):
        obs,events=self.watch()
        data=obs.observe(dashboard(),pc_health(),now=NOW)
        self.assertIsNone(data["delta_accepted"])
        self.assertIn("share_quality_not_proven",data["evidence"])
        self.assertEqual(events,[])

    def test_stable_single_pool_global_counter_deltas(self):
        obs,_=self.watch()
        obs.observe(dashboard(),pc_health(),now=NOW)
        row=obs.observe(dashboard(uptime=2060,accepted=54,rejected=1),
                        pc_health(),now=NOW+timedelta(minutes=1))
        self.assertEqual((row["delta_accepted"],row["delta_rejected"]),(4,1))
        self.assertIn("global_counters_not_pool_attributed",row["share_attribution"])

    def test_counter_reset_without_boot_drops_delta(self):
        obs,_=self.watch()
        obs.observe(dashboard(accepted=80),now=NOW)
        row=obs.observe(dashboard(uptime=2060,accepted=0),now=NOW+timedelta(minutes=1))
        self.assertIsNone(row["delta_accepted"])
        self.assertEqual(row["share_attribution"],"counter_reset_or_wrap")

    def test_reboot_never_misreports_share_delta(self):
        obs,_=self.watch()
        obs.observe(dashboard(uptime=2000),now=NOW)
        row=obs.observe(dashboard(uptime=10,accepted=1),now=NOW+timedelta(minutes=1))
        self.assertIsNone(row["delta_accepted"])
        self.assertEqual(row["share_attribution"],"device_reboot;delta_discarded")
        self.assertEqual(obs.snapshot()["active_incidents"],[])

    def test_switch_to_fallback_discards_shared_counter_delta(self):
        obs,_=self.watch()
        obs.observe(dashboard(),now=NOW)
        row=obs.observe(dashboard(host="pool-b.example",port=4444,
                                  uptime=2060,accepted=60),
                        now=NOW+timedelta(minutes=1))
        self.assertIsNone(row["delta_accepted"])
        self.assertEqual(row["share_attribution"],"pool_changed;delta_discarded")
        row=obs.observe(dashboard(host="pool-b.example",port=4444,
                                  uptime=2120,accepted=62),now=NOW+timedelta(minutes=2))
        self.assertEqual(row["delta_accepted"],2)

    def test_dual_pool_never_assigns_per_pool_shares(self):
        obs,_=self.watch()
        obs.observe(dashboard(dual=True),now=NOW)
        row=obs.observe(dashboard(dual=True,uptime=2060,accepted=100),
                        now=NOW+timedelta(minutes=1))
        self.assertEqual(row["active_pool_count"],2)
        self.assertIsNone(row["delta_accepted"])
        self.assertIn("dual_pool",row["share_attribution"])
        self.assertEqual(row["active_pool"],"multiple_or_none")

    def test_no_share_found_is_not_pool_failure(self):
        obs,events=self.watch()
        for i in range(6):
            obs.observe(dashboard(uptime=2000+60*i),now=NOW+timedelta(minutes=i))
        self.assertFalse(any("reject_spike" in msg for _,msg in events))
        self.assertEqual(obs.snapshot()["active_incidents"],[])

    def test_three_disconnections_alert_without_asic_stall(self):
        obs,events=self.watch()
        for i in range(3):
            out=obs.observe(dashboard(uptime=2000+60*i,gh=0,connected=False),
                            pc_health(),now=NOW+timedelta(minutes=i))
        self.assertEqual(out["pool_probe_status"],"subscribed")
        self.assertEqual(out["evidence"],"miner_disconnected_pc_stratum_responds")
        self.assertEqual(obs.snapshot()["active_incidents"],["disconnected"])
        self.assertEqual(sum("disconnected confirmed" in msg for _,msg in events),1)
        self.assertFalse(any("hash_stalled" in msg for _,msg in events))

    def test_hash_stalled_with_connected_pool_and_recovery(self):
        obs,events=self.watch()
        for i in range(3):
            obs.observe(dashboard(uptime=2000+60*i,gh=0),now=NOW+timedelta(minutes=i))
        self.assertIn("hash_stalled",obs.snapshot()["active_incidents"])
        for i in range(2):
            obs.observe(dashboard(uptime=2180+60*i,gh=4900),now=NOW+timedelta(minutes=i+3))
        self.assertNotIn("hash_stalled",obs.snapshot()["active_incidents"])
        self.assertEqual(sum("hash_stalled confirmed" in msg for _,msg in events),1)
        self.assertEqual(sum("hash_stalled." in msg and "cleared" in msg for _,msg in events),1)

    def test_low_uptime_never_causes_pool_alarm(self):
        obs,_=self.watch()
        for i in range(5):
            obs.observe(dashboard(uptime=30+60*i,connected=False,gh=0),
                        now=NOW+timedelta(minutes=i))
        self.assertEqual(obs.snapshot()["active_incidents"],[])

    def test_rejected_share_spike_requires_two_sufficient_windows(self):
        obs,events=self.watch()
        obs.observe(dashboard(),now=NOW)
        obs.observe(dashboard(uptime=2060,accepted=52,rejected=3),
                    now=NOW+timedelta(minutes=1))
        self.assertEqual(obs.snapshot()["active_incidents"],[])
        obs.observe(dashboard(uptime=2120,accepted=54,rejected=6),
                    now=NOW+timedelta(minutes=2))
        self.assertEqual(obs.snapshot()["active_incidents"],["reject_spike"])
        obs.observe(dashboard(uptime=2180,accepted=59,rejected=6),
                    now=NOW+timedelta(minutes=3))
        obs.observe(dashboard(uptime=2240,accepted=64,rejected=6),
                    now=NOW+timedelta(minutes=4))
        self.assertEqual(obs.snapshot()["active_incidents"],[])
        self.assertTrue(any("reject_spike confirmed" in msg for _,msg in events))

    def test_empty_share_windows_cannot_trigger_or_clear_reject_alert(self):
        obs,_=self.watch()
        obs.observe(dashboard(),now=NOW)
        obs.observe(dashboard(uptime=2060,accepted=52,rejected=3),now=NOW+timedelta(minutes=1))
        obs.observe(dashboard(uptime=2120,accepted=54,rejected=6),now=NOW+timedelta(minutes=2))
        obs.observe(dashboard(uptime=2180,accepted=54,rejected=6),now=NOW+timedelta(minutes=3))
        obs.observe(dashboard(uptime=2240,accepted=54,rejected=6),now=NOW+timedelta(minutes=4))
        self.assertIn("reject_spike",obs.snapshot()["active_incidents"])

    def test_no_inference_from_stale_or_nonmatching_pc_probe(self):
        obs,_=self.watch()
        a=obs.observe(dashboard(connected=False),pc_health(at=NOW-timedelta(hours=9)),now=NOW)
        self.assertEqual(a["pool_probe_status"],"not_observed")
        b=obs.observe(dashboard(connected=False,uptime=2060),
                      pc_health(host="other.example"),now=NOW+timedelta(minutes=1))
        self.assertEqual(b["pool_probe_status"],"not_observed")

    def test_lost_dashboard_is_local_telemetry_incident_not_pool_down(self):
        obs,events=self.watch()
        obs.observe(dashboard(),now=NOW)
        for _ in range(3):
            obs.unavailable()
        self.assertEqual(obs.snapshot()["active_incidents"],["telemetry_offline"])
        self.assertFalse(any("pool is down" in msg.lower() for _,msg in events))
        obs.observe(dashboard(uptime=2120),now=NOW+timedelta(minutes=2))
        obs.observe(dashboard(uptime=2180),now=NOW+timedelta(minutes=3))
        self.assertEqual(obs.snapshot()["active_incidents"],[])

    def test_target_change_discards_old_device_state(self):
        obs,_=self.watch()
        obs.observe(dashboard(),now=NOW)
        obs.set_target("192.168.1.172")
        self.assertIsNone(obs.snapshot()["latest"])
        self.assertIsNone(obs.observe(dashboard(),now=NOW,target="192.168.1.171"))
        self.assertIsNone(obs.snapshot()["latest"])

    def test_read_only_poll_and_redacted_log(self):
        with tempfile.TemporaryDirectory() as root:
            events=[]
            watch=Correlator(Path(root)/"miner_pool_checks.csv",
                event=lambda lvl,msg:events.append((lvl,msg)))
            watch.set_target("192.168.1.171")
            calls=[]
            def fetch():
                calls.append("GET")
                return dashboard()
            self.assertTrue(watch.poll(fetch,pc_health()))
            self.assertEqual(calls,["GET"])
            data=(Path(root)/"miner_pool_checks.csv").read_text()
            self.assertNotIn("dgb1SECRET",data)
            self.assertNotIn("user",data)
            self.assertIn("dgb-a.example",data)
            self.assertEqual(watch.snapshot()["mode"],"read_only")
            self.assertFalse(watch.snapshot()["safe_to_switch"])
            self.assertFalse(watch.poll(fetch,pc_health(),is_tuning=lambda:True))

    def test_invalid_dashboard_poll_fails_closed(self):
        obs,_=self.watch()
        self.assertTrue(obs.poll(lambda:{"user":"secret"},{}))
        self.assertEqual(obs.snapshot()["last_error"],"Miner dashboard telemetry unavailable")
        self.assertIsNone(obs.snapshot()["latest"])

    def test_long_data_gap_not_misread_as_per_minute_share_spike(self):
        obs,_=self.watch()
        obs.observe(dashboard(),now=NOW)
        row=obs.observe(dashboard(uptime=2700,accepted=52,rejected=6),
                        now=NOW+timedelta(minutes=12))
        self.assertIsNone(row["delta_rejected"])
        self.assertEqual(row["share_attribution"],"unavailable")

    def test_reconnect_transition_does_not_assign_preconnect_shares(self):
        obs,_=self.watch()
        obs.observe(dashboard(connected=False,accepted=50),now=NOW)
        result=obs.observe(dashboard(connected=True,uptime=2060,accepted=60),
                           now=NOW+timedelta(minutes=1))
        self.assertIsNone(result["delta_accepted"])
        self.assertEqual(result["share_attribution"],"unavailable")
        stable=obs.observe(dashboard(connected=True,uptime=2120,accepted=63),
                           now=NOW+timedelta(minutes=2))
        self.assertEqual(stable["delta_accepted"],3)

    def test_windows_pool_monitor_failure_does_not_count_miner_offline(self):
        obs,_=self.watch()
        def broken_health():
            raise RuntimeError("PC monitor unavailable")
        self.assertTrue(obs.poll(lambda:dashboard(),health=broken_health))
        self.assertIsNone(obs.snapshot()["last_error"])
        self.assertEqual(obs.snapshot()["latest"]["pool_probe_status"],"not_observed")
        self.assertEqual(obs.snapshot()["active_incidents"],[])

    def test_no_automatic_switching_even_with_disconnected_pool(self):
        obs,events=self.watch()
        for i in range(3):
            obs.observe(dashboard(connected=False,uptime=2000+60*i),
                        now=NOW+timedelta(minutes=i))
        self.assertNotIn("switch",obs.snapshot()["latest"]["evidence"])
        self.assertTrue(all("no pool switching" in msg for _,msg in events))


if __name__ == "__main__":
    unittest.main()
