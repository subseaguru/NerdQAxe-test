"""Release safety checks for both source-mode and frozen read-only launch."""
import os
from pathlib import Path
from http.server import ThreadingHTTPServer
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import autotune
import storage_paths


class TestMonitorRelease(unittest.TestCase):
    def test_bundled_profile_persists_under_localappdata(self):
        with tempfile.TemporaryDirectory() as base:
            with patch.object(storage_paths.sys, "frozen", True, create=True):
                with patch.dict(os.environ, {"LOCALAPPDATA":base}):
                    expected=Path(base)/"NerdQAxeController"/"data"
                    self.assertEqual(storage_paths.data_dir(), expected)
                    self.assertTrue(expected.is_dir())

    def test_source_profile_uses_existing_data_folder(self):
        with patch.object(storage_paths.sys, "frozen", False, create=True):
            directory=storage_paths.data_dir()
            self.assertEqual(directory,Path(storage_paths.__file__).resolve().parent/"data")

    def test_read_only_blocks_low_level_miner_patch(self):
        with patch.object(autotune,"MONITOR_ONLY",True):
            with self.assertRaisesRegex(PermissionError,"blocks miner-setting writes"):
                autotune.api("PATCH","/api/v2/settings",{"frequency":575})
            with self.assertRaisesRegex(PermissionError,"cannot change"):
                autotune.patch(575,1150)

    def test_read_only_post_endpoint_denies_tuning(self):
        with patch.object(autotune,"MONITOR_ONLY",True):
            server=ThreadingHTTPServer(("127.0.0.1",0),autotune.Handler)
            server.daemon_threads=True
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                base=f"http://127.0.0.1:{server.server_address[1]}"
                with urllib.request.urlopen(base+"/",timeout=3) as res:
                    html=res.read().decode("utf-8")
                self.assertIn('id="tuningPanel" style="display:none"',html)
                self.assertIn('MONITOR</span>',html)
                with urllib.request.urlopen(base+"/state",timeout=3) as res:
                    import json
                    self.assertTrue(json.load(res)["monitor_only"])
                request=urllib.request.Request(
                    base+"/action/start",data=b'{"confirmed":true}',
                    headers={"Content-Type":"application/json",
                             "X-Controller-Token":autotune.TOKEN},
                    method="POST")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request,timeout=3)
                self.assertEqual(error.exception.code,403)
            finally:
                server.shutdown()
                server.server_close()


if __name__=="__main__":
    unittest.main()
