"""Offline Stratum V1 observer tests: local simulated pool only."""
import json
from datetime import datetime, timezone
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import pool_monitor
from stratum_probe import observe


class PoolHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(1)
        buf = b""
        while b"\n" not in buf and len(buf) < 8192:
            try:
                data = self.request.recv(512)
            except TimeoutError:
                return
            if not data:
                return
            buf += data
        if not buf:
            return
        message = json.loads(buf.split(b"\n")[0])
        self.server.messages.append(message)
        mode = self.server.mode
        if mode == "silent":
            return
        if mode == "bad_json":
            self.request.sendall(b"not-json\n")
            return
        if mode == "oversize":
            self.request.sendall(b"z" * 66000)
            return
        if mode == "rejected":
            response = {"id": 1, "result": None, "error": [20, "subscribe denied", None]}
        elif mode == "unrecognized":
            response = {"id": 1, "result": ["bad"], "error": None}
        else:
            response = {"id": 1, "result": [[["mining.notify", "sub1"]], "abcdef01", 4],
                        "error": None}
        line = json.dumps(response).encode() + b"\n"
        self.request.sendall(line[:12])
        self.request.sendall(line[12:])
        if mode == "notify":
            job = json.dumps({"id": None, "method": "mining.notify",
                              "params": ["job123", "prevhash"]}).encode() + b"\n"
            self.request.sendall(job)


class FakePoolServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class TestStratum(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FakePoolServer(("127.0.0.1", 0), PoolHandler)
        cls.server.mode = "ok"
        cls.server.messages = []
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.pool = dict(id="fake", name="Fake local DGB SHA256d", host="127.0.0.1",
                        port=cls.server.server_address[1], tls=False,
                        coin="DGB", algorithm="SHA256d", payout="solo",
                        username="DO-NOT-SEND-WALLET", password="DO-NOT-SEND-PASSWORD")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_subscribe_valid_but_not_authorized(self):
        self.server.mode = "ok"
        before = len(self.server.messages)
        result = observe(self.pool, timeout=.5, observe_seconds=.05)
        self.assertTrue(result["subscribe_ok"])
        self.assertEqual(result["stratum_status"], "subscribed")
        self.assertEqual(result["authorization"], "not_attempted")
        self.assertEqual(result["shares_submitted"], 0)
        self.assertEqual(result["jobs_seen"], 0)
        new_messages = self.server.messages[before:]
        self.assertEqual(len(new_messages), 1)
        self.assertEqual(new_messages[0]["method"], "mining.subscribe")
        self.assertNotIn("DO-NOT-SEND", str(new_messages))

    def test_notify_seen_but_not_share_proof(self):
        self.server.mode = "notify"
        result = observe(self.pool, timeout=.5, observe_seconds=.08)
        self.assertTrue(result["subscribe_ok"])
        self.assertEqual(result["jobs_seen"], 1)
        self.assertEqual(result["work_observation"], "notify_seen_without_authorization")
        self.assertIsNotNone(result["first_job_ms"])
        self.assertEqual(result["shares_submitted"], 0)

    def test_subscription_rejected(self):
        self.server.mode = "rejected"
        result = observe(self.pool, timeout=.3)
        self.assertFalse(result["subscribe_ok"])
        self.assertEqual(result["stratum_status"], "rejected")
        self.assertNotIn("DO-NOT-SEND", str(result))

    def test_unrecognized_response_is_inconclusive(self):
        self.server.mode = "unrecognized"
        result = observe(self.pool, timeout=.3)
        self.assertEqual(result["stratum_status"], "inconclusive")

    def test_malformed_json_is_rejected(self):
        self.server.mode = "bad_json"
        result = observe(self.pool, timeout=.3)
        self.assertEqual(result["stratum_status"], "malformed")

    def test_oversize_line_bounded(self):
        self.server.mode = "oversize"
        result = observe(self.pool, timeout=.3)
        self.assertEqual(result["stratum_status"], "malformed")
        self.assertIn("size limit", result["stratum_error"])

    def test_no_reply_is_not_reported_as_miner_failure(self):
        self.server.mode = "silent"
        result = observe(self.pool, timeout=.15)
        self.assertEqual(result["stratum_status"], "no_subscribe_reply")
        self.assertFalse(result["subscribe_ok"])

    def test_timeout_and_observation_bounds(self):
        with self.assertRaises(ValueError):
            observe(self.pool, timeout=40)
        with self.assertRaises(ValueError):
            observe(self.pool, observe_seconds=-1)

    def test_history_and_recommendations_require_stratum_ack(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with (patch.object(pool_monitor, "CONFIG_PATH", root / "pools.json"),
                  patch.object(pool_monitor, "HISTORY_PATH", root / "pool_checks.csv"),
                  patch.object(pool_monitor, "STRATUM_HISTORY_PATH", root / "stratum_checks.csv"),
                  patch.object(pool_monitor, "probe") as tcp,
                  patch.object(pool_monitor, "observe_stratum") as stratum):
                tcp.return_value = dict(id="fake", name="Fake", host="127.0.0.1", port=self.pool["port"],
                                        checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), dns_ok=True,
                                        reachable=True, successes=3, attempts=3, latency_ms=5,
                                        coin="DGB", algorithm="SHA256d", payout="solo",
                                        tls=False, error="")
                stratum.return_value = dict(subscribe_ok=False, stratum_status="rejected",
                                            stratum_error="denied", subscribe_ms=None,
                                            jobs_seen=0, first_job_ms=None,
                                            authorization="not_attempted", shares_submitted=0)
                m = pool_monitor.Monitor()
                m.set_config(dict(interval_hours=4, pools=[self.pool]))
                m._scan()
                self.assertEqual(m.public()["recommendation"], [])
                stratum.return_value.update(subscribe_ok=True, stratum_status="subscribed",
                                            stratum_error="", subscribe_ms=11.3)
                m._scan()
                self.assertEqual(m.public()["recommendation"], [],
                                 "Two observations cannot establish reliability")
                for _ in range(4):
                    m._scan()
                recommendations = m.public()["recommendation"]
                self.assertEqual(len(recommendations), 1)
                self.assertEqual(recommendations[0]["observed_leader"]["id"], "fake")
                self.assertIn("not a profitability", recommendations[0]["caveat"])
                self.assertEqual(len((root / "stratum_checks.csv").read_text().splitlines()), 7)
                self.assertNotIn("DO-NOT-SEND", (root / "stratum_checks.csv").read_text())
                m.stop.set()


class TestIntegratedPoolIncidents(unittest.TestCase):
    def test_three_failures_and_two_successes_emit_one_event_each(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pool = dict(id="sim", name="Simulated Pool", host="example.invalid",
                        port=3333, tls=False, coin="DGB", algorithm="SHA256d",
                        payout="solo", username="SENSITIVE-USER", password="SENSITIVE-PASSWORD")
            tcp_result = dict(id=pool["id"], name=pool["name"], host=pool["host"],
                              port=pool["port"], tls=False, coin="DGB",
                              algorithm="SHA256d", payout="solo",
                              checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              reachable=True, successes=3, attempts=3,
                              latency_ms=15, dns_ok=True, error="")
            events = []
            with (patch.object(pool_monitor,"CONFIG_PATH",root/"pools.json"),
                  patch.object(pool_monitor,"HISTORY_PATH",root/"tcp.csv"),
                  patch.object(pool_monitor,"STRATUM_HISTORY_PATH",root/"stratum.csv"),
                  patch.object(pool_monitor,"probe", return_value=tcp_result.copy()),
                  patch.object(pool_monitor,"observe_stratum") as observer):
                monitor = pool_monitor.Monitor(
                    write_event=lambda level, message: events.append((level,message)))
                monitor.set_config(dict(interval_hours=4,pools=[pool]))
                failure = dict(subscribe_ok=False,stratum_status="transport_error",
                               stratum_error="no connection",subscribe_ms=None)
                success = dict(subscribe_ok=True,stratum_status="subscribed",
                               stratum_error="",subscribe_ms=20)
                observer.return_value = failure
                for _ in range(4):
                    monitor._scan()
                self.assertEqual(monitor.public()["reliability"]["sim"]["state"],"degraded")
                observer.return_value = success
                monitor._scan()
                self.assertEqual(monitor.public()["reliability"]["sim"]["state"],"degraded")
                monitor._scan()
                self.assertEqual(monitor.public()["reliability"]["sim"]["state"],"responsive")
                alerts = [message for level,message in events if "advisory:" in message]
                self.assertEqual(len(alerts),2)
                self.assertIn("3 consecutive",alerts[0])
                self.assertIn("2 consecutive",alerts[1])
                self.assertNotIn("SENSITIVE-",str(events))
                monitor.stop.set()

    def test_observer_exception_is_inconclusive_not_outage(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pool = dict(id="sim", name="Simulated Pool", host="example.invalid",
                        port=3333, tls=False, coin="DGB", algorithm="SHA256d",
                        payout="solo", username="", password="")
            tcp_result = dict(id=pool["id"], name=pool["name"], host=pool["host"],
                              port=pool["port"], tls=False, coin="DGB",
                              algorithm="SHA256d", payout="solo",
                              checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              reachable=True, successes=3, attempts=3,
                              latency_ms=15, dns_ok=True, error="")
            events = []
            with (patch.object(pool_monitor,"CONFIG_PATH",root/"pools.json"),
                  patch.object(pool_monitor,"HISTORY_PATH",root/"tcp.csv"),
                  patch.object(pool_monitor,"STRATUM_HISTORY_PATH",root/"stratum.csv"),
                  patch.object(pool_monitor,"probe", return_value=tcp_result.copy()),
                  patch.object(pool_monitor,"observe_stratum") as observer):
                monitor=pool_monitor.Monitor(
                    write_event=lambda level,message:events.append((level,message)))
                monitor.set_config(dict(interval_hours=4,pools=[pool]))
                observer.return_value = dict(subscribe_ok=False,
                    stratum_status="no_subscribe_reply",stratum_error="no reply")
                monitor._scan()
                monitor._scan()
                observer.side_effect = RuntimeError("unexpected observer issue")
                monitor._scan()
                self.assertEqual(monitor.public()["reliability"]["sim"]["inconclusive"],1)
                self.assertNotEqual(monitor.public()["reliability"]["sim"]["state"],"degraded")
                self.assertTrue(any("observer exception" in message for _,message in events))
                self.assertFalse(any("3 consecutive" in message for _,message in events))
                monitor.stop.set()


if __name__ == "__main__":
    unittest.main()
