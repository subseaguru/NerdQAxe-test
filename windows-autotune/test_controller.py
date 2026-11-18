"""Offline tests. Run: python -m unittest -v test_controller.py"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import autotune
from pool_monitor import valid_pool, probe

class SimulatedMiner(BaseHTTPRequestHandler):
    data = {'frequency': 595, 'coreVoltage': 1185, 'otp': False,
            'frequencyOptions':[525,550,575,600,625],
            'voltageOptions':[1100,1150,1166,1200,1250]}
    def log_message(self,*args): pass
    def do_GET(self):
        if self.path == '/api/v2/settings': value = self.data
        elif self.path == '/api/v2/dashboard':
            value = {'system': {'uptime': 2000, 'shutdown': False, 'boardError':0},
                     'performance': {'hashRate10m':4850, 'hashRate1m':4850,
                                     'asicCount':4, 'frequency':self.data['frequency'],
                                     'sharesAccepted':50, 'sharesRejected':0,
                                     'chips':[{'hashRate':1212,'errorHashRate':0} for _ in range(4)]},
                     'power':{'watts':94},
                     'thermal':{'asicTemp':48, 'vrTemp':51}}
        else:
            self.send_error(404);return
        b=json.dumps(value).encode();self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_PATCH(self):
        if self.path!='/api/v2/settings': self.send_error(404);return
        update=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if any(k not in ('frequency','coreVoltage') for k in update): self.send_error(400);return
        self.data.update(update)
        self.send_response(204);self.send_header('Content-Length','0');self.end_headers()

class TestController(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),SimulatedMiner)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        autotune.STATE['miner']=f'127.0.0.1:{cls.server.server_address[1]}'
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close()
    def test_real_api_contract_stub(self):
        x=autotune.setting_snapshot();self.assertEqual(x['frequency'],595)
        m=autotune.read_metric();self.assertEqual(m['asics'],4)
        self.assertEqual(m['gh'],4850)
    def test_candidates_never_above_initial_settings(self):
        b=autotune.setting_snapshot();c=autotune.plan_candidates(b)
        self.assertEqual(c[0], {'frequency':595,'coreVoltage':1185})
        self.assertTrue(all(x['frequency']<=595 and x['coreVoltage']<=1185 for x in c))
        self.assertTrue(all(x['frequency']>=495 and x['coreVoltage']>=1160 for x in c))
    def test_patch_and_restore(self):
        with patch.object(autotune.time,'sleep'):
            autotune.patch(575,1185)
            self.assertEqual(autotune.setting_snapshot()['frequency'],575)
            autotune.patch(595,1185)
        self.assertEqual(autotune.setting_snapshot()['frequency'],595)
    def test_bad_asic_count_aborts(self):
        x=autotune.read_metric();x['asics']=3
        with self.assertRaisesRegex(RuntimeError,'ASIC shutdown'):
            autotune.safety(x,{'asics':4,'max_watts':105,'max_asic_temp':60,'max_vr_temp':75,'max_error_gh':150})
    def test_pool_validation(self):
        x=valid_pool({'id':'dgb-a','name':'Test','host':'127.0.0.1','port':3333,
                      'coin':'DGB','algorithm':'SHA256d','payout':'solo'})
        self.assertEqual(x['coin'],'DGB')
        with self.assertRaises(ValueError):
            valid_pool({'id':'btc','name':'Wrong coin','host':'127.0.0.1','port':3333,
                        'coin':'BTC','algorithm':'SHA256d','payout':'solo'})
    def test_pool_probe_local_socket(self):
        x=probe({'id':'miner','name':'Fake server','host':'127.0.0.1','port':self.server.server_address[1],
                 'coin':'DGB','algorithm':'SHA256d','payout':'solo','tls':False},timeout=1,samples=2)
        self.assertTrue(x['reachable']);self.assertEqual(x['successes'],2)

if __name__=='__main__':unittest.main()

class TestLogExport(unittest.TestCase):
    def test_all_persisted_log_data_exported_and_sensitive_data_redacted(self):
        import io, tempfile, zipfile
        from pathlib import Path
        from log_export import build_archive
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'events.jsonl').write_text(json.dumps({'message':'connect password=abc123','username':'myuser'})+'\n',encoding='utf-8')
            (p/'results.csv').write_text('frequency,coreVoltage,score\n595,1160,54.11\n',encoding='utf-8')
            (p/'session.json').write_text(json.dumps({'plan':{'mode':'efficiency'},'password':'secret123'}),encoding='utf-8')
            (p/'pool_checks.csv').write_text('name,reachable\nSoloPool,True\n',encoding='utf-8')
            (p/'pools.json').write_text('my-dont-export-this-credential',encoding='utf-8')
            archive=zipfile.ZipFile(io.BytesIO(build_archive(p)))
            self.assertTrue(set(('results.csv','events.jsonl','session.json','pool_checks.csv','manifest.json')).issubset(archive.namelist()))
            self.assertNotIn('pools.json',archive.namelist())
            data=' '.join(archive.read(name).decode() for name in archive.namelist())
            self.assertNotIn('abc123',data)
            self.assertNotIn('secret123',data)
            self.assertNotIn('myuser',data)
            self.assertIn('efficiency',data)
            self.assertIn('54.11',data)