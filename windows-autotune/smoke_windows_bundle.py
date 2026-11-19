"""Windows CI smoke test for the actual packaged .exe, not Python source."""
from pathlib import Path
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import io


def request(url, *, token=None, data=None):
    headers={}
    if token:
        headers["X-Controller-Token"]=token
    if data is not None:
        headers["Content-Type"]="application/json"
    req=urllib.request.Request(url,data=data,headers=headers,
                               method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req,timeout=2) as res:
        return res.read(),res.status


def main():
    exe=Path(sys.argv[1]).resolve()
    assert exe.exists(),exe
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    with tempfile.TemporaryDirectory() as base:
        env=dict(os.environ)
        env["LOCALAPPDATA"]=base
        command=[str(exe),"--port",str(port),"--no-browser","--miner","127.0.0.1"]
        proc=subprocess.Popen(command,env=env,stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT,text=True)
        try:
            url=f"http://127.0.0.1:{port}"
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Packaged EXE exited early: {proc.communicate()[0][-1500:]}")
                try:
                    raw,status=request(url+"/state")
                    if status==200:
                        break
                except (urllib.error.URLError,OSError,TimeoutError):
                    pass
                time.sleep(.25)
            else:
                raise RuntimeError("Packaged EXE did not start localhost HTTP server")
            state=json.loads(raw)
            assert state["monitor_only"] is True,state
            page,_=request(url+"/")
            html=page.decode("utf-8")
            assert 'id="tuningPanel" style="display:none"' in html
            match=re.search(r'window\.autotuneToken\s*=\s*("[^"]+")',html)
            assert match,"Expected authenticated local UI"
            token=json.loads(match.group(1))
            try:
                request(url+"/action/start",token=token,data=b'{"confirmed":true}')
                raise AssertionError("Packaged EXE erroneously allows tuning")
            except urllib.error.HTTPError as error:
                assert error.code==403,error.code
            zipped,_=request(url+"/download/logs.zip",token=token)
            with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
                assert "manifest.json" in archive.namelist()
            state_path=Path(base)/"NerdQAxeController"/"data"/"session.json"
            assert state_path.exists(),state_path
            assert not (exe.parent/"data").exists(),"EXE should not write beside program files"
            print("PASS: Windows EXE boots, serves dashboard, blocks tuning, writes AppData, exports compact logs",flush=True)
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)


if __name__=="__main__":
    main()
