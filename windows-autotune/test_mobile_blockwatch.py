"""Private travel dashboard and SoloPool block tracker regression tests."""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import zipfile

import autotune
from block_watch import BlockWatch, source_url, verify_on_chain
from log_export import build_archive
from mobile_view import MobileHandler

HASH="000000000000000043d4303fba45e98ef17d5982a76f97f10c1ddecaf5564b96"
HEIGHT=24587125
WALLET="dgb1qabcprivatewalletnotforexport"

def pool(blocks=True):
    return {
        "hashrate":6218581992278,"averageHashrate":3828315754551,
        "onlineWorkers":1,"offlineWorkers":0,"totalBlocks":1,
        "lastShare":1795115491,
        "workers":{"0":{"validShares":80,"invalidShares":0,"staleShares":0,"user":WALLET}},
        "miner":WALLET,
        "blocks":[{
            "height":HEIGHT,"hash":HASH,"timestamp":1795037889,
            "minerReward":24026009699,"blockReward":24516336428,
            "state":1,"miner":WALLET,"worker":"0"
        }] if blocks else []
    }


class BlockWatchTests(unittest.TestCase):
    def test_url_restricted_to_fixed_https_pool_api(self):
        good="https://dgb-sha.solopool.org/api/miner/"+WALLET
        self.assertEqual(source_url(good),good)
        for bad in [
            "http://dgb-sha.solopool.org/api/miner/x",
            "https://dgb-sha.solopool.org/blocks",
            "https://dgb-sha.solopool.org.evil.com/api/miner/x",
            "https://localhost/api/miner/x",
            "https://127.0.0.1/api/miner/x",
            "https://dgb-sha.solopool.org:8080/api/miner/x",
            "https://user:pass@dgb-sha.solopool.org/api/miner/x",
            "https://dgb-sha.solopool.org/api/x#fragment",
        ]:
            with self.subTest(url=bad),self.assertRaises(ValueError):
                source_url(bad)

    def test_pool_parse_and_storage_never_persist_wallet_or_raw_json(self):
        with tempfile.TemporaryDirectory() as root:
            w=BlockWatch(root)
            self.assertEqual(w.ingest(pool()),1)
            public=w.public()
            self.assertEqual(public["stats"]["hashrate_th"],6.219)
            self.assertEqual(public["stats"]["workers_online"],1)
            self.assertEqual(public["stats"]["total_blocks"],1)
            self.assertEqual(public["blocks"][0]["height"],HEIGHT)
            self.assertEqual(public["blocks"][0]["miner_reward_dgb"],240.26009699)
            self.assertEqual(public["blocks"][0]["chain_status"],"unverified")
            stored=(Path(root)/"blockwatch_history.json").read_text()
            self.assertNotIn(WALLET,stored)
            self.assertNotIn('"workers":',stored)
            self.assertNotIn("raw_stratum",stored)
            self.assertLessEqual(len(stored.encode()),65536)

    def test_first_seen_and_block_reconciliation_survive_restart(self):
        with tempfile.TemporaryDirectory() as root:
            w=BlockWatch(root)
            w.ingest(pool())
            seen=w.public()["blocks"][0]["first_seen_utc"]
            w=BlockWatch(root)
            w.ingest(pool())
            self.assertEqual(len(w.public()["blocks"]),1)
            self.assertEqual(w.public()["blocks"][0]["first_seen_utc"],seen)

    def test_config_is_never_in_public_output_or_logs(self):
        with tempfile.TemporaryDirectory() as root:
            w=BlockWatch(root)
            url="https://dgb-sha.solopool.org/api/miner/"+WALLET
            w.configure(url)
            self.assertTrue(w.public()["configured"])
            self.assertNotIn(WALLET,json.dumps(w.public()))
            self.assertIn(WALLET,(Path(root)/"blockwatch_config.json").read_text())
            w.ingest(pool())
            with zipfile.ZipFile(io.BytesIO(build_archive(root))) as z:
                self.assertIn("blockwatch_history.json",z.namelist())
                self.assertNotIn("blockwatch_config.json",z.namelist())
                for name in z.namelist():
                    self.assertNotIn(WALLET,z.read(name).decode("utf-8"))

    def test_changing_pool_source_clears_cross_wallet_history(self):
        with tempfile.TemporaryDirectory() as root:
            w=BlockWatch(root)
            w.configure("https://dgb-sha.solopool.org/api/miner/old")
            w.ingest(pool())
            w.configure("https://dgb-sha.solopool.org/api/miner/new")
            self.assertEqual(w.public()["blocks"],[])
            self.assertFalse(w.initialized)

    def test_independent_chain_verification_requires_best_chain_status(self):
        urls=[]
        def fetch(url):
            urls.append(url)
            if url.endswith("/status"):
                return {"in_best_chain":True}
            if url.endswith("/blocks/tip/height"):
                return HEIGHT+10
            return {"id":HASH,"height":HEIGHT}
        result=verify_on_chain(HASH,HEIGHT,fetch)
        self.assertEqual(result,{"status":"on_chain","confirmations":11})
        self.assertEqual(len(urls),3)
        def missing_status(url):
            if url.endswith("/status"): return {}
            return fetch(url)
        self.assertEqual(verify_on_chain(HASH,HEIGHT,missing_status)["status"],"unverified")
        def orphan(url):
            if url.endswith("/status"): return {"in_best_chain":False}
            return fetch(url)
        self.assertEqual(verify_on_chain(HASH,HEIGHT,orphan)["status"],"orphaned")
        def inconsistent(url):
            return {"id":HASH,"height":HEIGHT+1}
        self.assertEqual(verify_on_chain(HASH,HEIGHT,inconsistent)["status"],"unverified")

    def test_confirmations_update_until_mature_and_never_infer_credits(self):
        with tempfile.TemporaryDirectory() as root:
            calls=[]
            def verify(h,height):
                calls.append(h)
                return {"status":"on_chain","confirmations":4 if len(calls)==1 else 102}
            w=BlockWatch(root,verifier=verify)
            w.ingest(pool())
            w.check_chain()
            self.assertEqual(w.public()["blocks"][0]["confirmations"],4)
            self.assertIsNotNone(w.public()["blocks"][0]["on_chain_seen_utc"])
            w.check_chain()
            self.assertEqual(w.public()["blocks"][0]["confirmations"],102)
            w.check_chain()
            self.assertEqual(len(calls),2)

    def test_remote_pool_failure_does_not_implicate_miner(self):
        with tempfile.TemporaryDirectory() as root:
            def fails(_): raise ValueError("api user/password secret wallet")
            w=BlockWatch(root,fetch=fails)
            w.configure("https://dgb-sha.solopool.org/api/miner/abc")
            self.assertFalse(w.poll())
            self.assertNotIn("secret",str(w.public()))
            self.assertIn("unavailable",w.public()["last_error"])


class MobileTests(unittest.TestCase):
    def test_mobile_server_get_only_no_tuning_endpoints(self):
        MobileHandler.status_supplier=staticmethod(lambda:{
            "read_only":True,
            "metrics":{"gh":4840,"watts":89},
            "miner":{"latest":{"active_connected":True}},
            "block_watch":{"configured":False,"blocks":[]}
        })
        server=ThreadingHTTPServer(("127.0.0.1",0),MobileHandler)
        server.daemon_threads=True
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            base=f"http://127.0.0.1:{server.server_address[1]}"
            with urllib.request.urlopen(base+"/",timeout=3) as res:
                page=res.read().decode()
                self.assertIn("NerdQAxe",page)
                self.assertIn("SoloPool",page)
                self.assertEqual(res.headers["X-Frame-Options"],"DENY")
            with urllib.request.urlopen(base+"/api/status",timeout=3) as res:
                self.assertTrue(json.load(res)["read_only"])
            for endpoint in ("/action/start","/download/logs.zip","/action/block-watch-config"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base+endpoint,timeout=3)
                self.assertEqual(ctx.exception.code,404)
            request=urllib.request.Request(base+"/api/status",data=b"{}",
                                           method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(request,timeout=3)
            self.assertEqual(ctx.exception.code,405)
        finally:
            server.shutdown()
            server.server_close()

    def test_mobile_supplier_excludes_private_control_state(self):
        private="dgb1PRIVATEWALLET"
        class Obs:
            def snapshot(self):
                return {"target":"192.168.1.171",
                        "latest":{"checked_at":"2026-11-20T15:00:00+00:00",
                                  "active_pool":"pool-secret.example",
                                  "active_connected":True,
                                  "hashrate_1m_gh":4843},
                        "fans":{"fan_channels":[{"channel":0,"measured_rpm":1860,
                                                "private":"password"}]},
                        "summaries":{"available":True,"hourly":[],"daily":[]}}
        class Pool:
            def public(self):
                return {"configured":True,"stats":None,"blocks":[]}
        with patch.object(autotune,"MINER_POOL_OBSERVER",Obs()),patch.object(
            autotune,"BLOCK_WATCHER",Pool()):
            response=autotune.mobile_snapshot()
        body=json.dumps(response)
        self.assertNotIn(autotune.TOKEN,body)
        self.assertNotIn(autotune.DEFAULT_MINER,body)
        self.assertNotIn("pool-secret",body)
        self.assertNotIn("password",body)
        self.assertNotIn(private,body)
        self.assertTrue(response["read_only"])


if __name__=="__main__":
    unittest.main()
