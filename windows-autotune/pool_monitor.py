"""Conservative, local pool monitoring / advisory for a NerdOS controller.

Network measurements are made at the Windows PC, not the miner. No automatic
pool changing; switching is an explicit operator action with rollback.
"""
import csv
import datetime as dt
import json
from pathlib import Path
import socket
import ssl
import statistics
import threading
import time
from urllib.parse import urlsplit
from stratum_probe import observe as observe_stratum
from pool_reliability import Ledger, compare

DATA = Path(__file__).resolve().parent / 'data'
DATA.mkdir(exist_ok=True)
CONFIG_PATH = DATA / 'pools.json'
HISTORY_PATH = DATA / 'pool_checks.csv'
STRATUM_HISTORY_PATH = DATA / 'stratum_checks.csv'

DEFAULT = {
    'interval_hours': 4,
    'pools': [
        # Grounded in the user's existing configured pool; no guessed alternatives.
        {'id': 'current-solopool', 'name':'DigiByte SoloPool US',
         'host':'us1.solopool.org', 'port':8004, 'tls':False,
         'coin':'DGB', 'algorithm':'SHA256d', 'payout':'solo',
         'username':'', 'password':'', 'enabled':True}
    ]
}


def valid_pool(p, require_credentials=False):
    if not isinstance(p,dict): raise ValueError('Pool profile must be an object')
    name = str(p.get('name','')).strip()[:80]
    host = str(p.get('host','')).strip().lower()
    if not name or not host or len(host)>253 or '/' in host or ':' in host or '@' in host:
        raise ValueError('Pool name or host invalid (host must not contain URL scheme, path or port)')
    try:
        port = int(p.get('port',0))
    except (TypeError, ValueError):
        raise ValueError('Pool port must be numeric')
    if not 1<=port<=65535: raise ValueError('Port must be between 1 and 65535')
    coin = str(p.get('coin','')).strip().upper()
    algorithm = str(p.get('algorithm','')).strip().upper()
    payout = str(p.get('payout','')).strip().lower()
    if coin!='DGB' or algorithm not in ('SHA256D','SHA-256D','SHA256'):
        raise ValueError('This controller only monitors DigiByte SHA256d pools')
    if payout not in ('solo','pplns','pps','fpPS'.lower()):
        raise ValueError('Payout method must be solo, pplns, pps or fpps')
    user = str(p.get('username','')).strip()
    pw = str(p.get('password',''))
    if len(user)>255 or len(pw)>255 or len(user)==0 and require_credentials:
        raise ValueError('Complete the Stratum username (wallet.worker) before switching')
    profile_id=str(p.get('id','')).strip()
    if not profile_id or len(profile_id)>80 or not all(c.isalnum() or c in '-_' for c in profile_id):
        raise ValueError('Profile ID must contain letters, digits, dashes or underscores')
    return dict(id=profile_id,name=name,host=host,port=port,tls=bool(p.get('tls',False)),
                coin=coin,algorithm='SHA256d',payout=payout,username=user,password=pw,
                enabled=bool(p.get('enabled',True)),notes=str(p.get('notes',''))[:300])


def probe(pool, timeout=3, samples=3):
    """Checks actual DNS+TCP reachability; a connection alone is NOT mining authorization."""
    host,port=pool['host'],int(pool['port'])
    item=dict(id=pool['id'],name=pool['name'],host=host,port=port,checked_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
              reachable=False,successes=0,attempts=samples,latency_ms=None,latencies_ms=[],dns_ok=False,error='',
              algorithm=pool['algorithm'],coin=pool['coin'],payout=pool['payout'],tls=pool['tls'])
    try:
        records=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
        if not records: raise OSError('No DNS records')
        item['dns_ok']=True
    except Exception as e:
        item['error']=f'DNS: {str(e)[:160]}'
        return item
    for _ in range(samples):
        t=time.monotonic()
        try:
            with socket.create_connection((host,port),timeout=timeout) as s:
                if pool['tls']:
                    ctx=ssl.create_default_context()
                    with ctx.wrap_socket(s,server_hostname=host) as wrapped:
                        wrapped.settimeout(timeout)
                elapsed=1000*(time.monotonic()-t)
                item['latencies_ms'].append(round(elapsed,2))
                item['successes']+=1
        except (OSError,ssl.SSLError) as e:
            item['error']=str(e)[:160]
        if samples>1: time.sleep(.15)
    item['reachable']=(item['successes']==samples)
    if item['latencies_ms']:
        item['latency_ms']=round(statistics.median(item['latencies_ms']),2)
    if item['reachable']: item['error']=''
    return item


class Monitor:
    def __init__(self, write_event=lambda *_:None):
        self.lock=threading.RLock()
        self.write_event=write_event
        self.config=self._load()
        self.ledger=Ledger(STRATUM_HISTORY_PATH, self.config['pools'])
        self.results=[]
        self.last_scan=None
        self.running=False
        self.stop=threading.Event()
        self.thread=None
        self.scheduler=threading.Thread(target=self._schedule,daemon=True,name='pool-scheduler')
        self.scheduler.start()

    def _load(self):
        if CONFIG_PATH.exists():
            raw=json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
        else:
            raw=DEFAULT
        pools=[valid_pool(x) for x in raw.get('pools',[])]
        hours=int(raw.get('interval_hours',4))
        if not 1<=hours<=168: hours=4
        return {'interval_hours':hours,'pools':pools}

    def _save(self):
        tmp=CONFIG_PATH.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.config,indent=2),encoding='utf-8')
        tmp.replace(CONFIG_PATH)

    def public(self):
        with self.lock:
            cfg=dict(self.config)
            cfg['pools']=[{k:v for k,v in p.items() if k!='password'}|{'has_password':bool(p['password'])} for p in self.config['pools']]
            reliability={p['id']:self.ledger.report(p) for p in self.config['pools']}
            return {'config':cfg,'results':list(self.results),'last_scan':self.last_scan,'running':self.running,
                    'reliability':reliability, 'recommendation':self._recommendation()}

    def _recommendation(self):
        # Require repeated eligible observations; never rank a one-off TCP/Stratum
        # connection as evidence of a good pool. Comparisons are read-only.
        return compare(self.config['pools'], self.ledger)

    def set_config(self, cfg):
        with self.lock:
            if self.running: raise ValueError('Cannot modify pool profiles during an active scan')
            hours=int(cfg.get('interval_hours',self.config['interval_hours']))
            if not 1<=hours<=168: raise ValueError('Check interval must be 1 to 168 hours')
            pools=cfg.get('pools',self.config['pools'])
            if not isinstance(pools,list) or len(pools)>30: raise ValueError('Maximum 30 pools')
            old={p['id']:p for p in self.config['pools']}
            clean=[]
            for p in pools:
                if not isinstance(p,dict): raise ValueError('Invalid pool')
                if p.get('password') is None:
                    p={**p,'password':old.get(p.get('id'),{}).get('password','')}
                clean.append(valid_pool(p))
            if len({x['id'] for x in clean})!=len(clean): raise ValueError('Duplicate pool ID')
            self.config={'interval_hours':hours,'pools':clean}
            self._save()
            self.ledger.reset_profiles(clean)
        self.write_event('info','Pool profiles updated; automatic switching remains disabled')

    def get_profile(self, profile_id):
        with self.lock:
            for p in self.config['pools']:
                if p['id']==profile_id: return dict(p)
        raise ValueError('Unknown pool profile')

    def launch(self):
        with self.lock:
            if self.running: return False
            self.running=True
        self.thread=threading.Thread(target=self._scan,daemon=True,name='pool-check')
        self.thread.start()
        return True

    def _scan(self):
        try:
            with self.lock:
                pools=[dict(p) for p in self.config['pools'] if p['enabled']]
            if not pools:
                self.write_event('warning','No enabled pool profiles to test')
            results=[]
            for pool in pools:
                if self.stop.is_set(): break
                r=probe(pool)
                # Separate one bounded Stratum subscription from the TCP checks.
                # No mining.authorize or mining.submit (even if credentials exist).
                if r['successes'] > 0:
                    try:
                        sr=observe_stratum(pool, timeout=3.0, observe_seconds=1.0)
                    except Exception as exc:
                        # An exception inside our observer is NOT evidence that
                        # a remote pool is down. Keep the sample inconclusive.
                        sr=dict(subscribe_ok=False, stratum_status='observer_error',
                                stratum_error='Local observer error',
                                subscribe_ms=None, jobs_seen=0, first_job_ms=None,
                                authorization='not_attempted', shares_submitted=0,
                                work_observation='not_proven')
                        self.write_event('error',
                            f"Stratum observer exception for profile {pool['id']}: {type(exc).__name__}")
                else:
                    sr=dict(subscribe_ok=False, stratum_status='unreachable',
                            stratum_error='DNS/TCP precheck did not succeed',
                            subscribe_ms=None, jobs_seen=0, first_job_ms=None,
                            authorization='not_attempted', shares_submitted=0,
                            work_observation='not_proven')
                r.update(sr)
                results.append(r)
                with HISTORY_PATH.open('a',newline='',encoding='utf-8') as f:
                    cols=['checked_at','id','name','host','port','dns_ok','reachable','successes','attempts','latency_ms','coin','algorithm','payout','tls','error']
                    w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore')
                    if f.tell()==0:w.writeheader()
                    w.writerow(r)
                with STRATUM_HISTORY_PATH.open('a',newline='',encoding='utf-8') as f:
                    cols=['checked_at','id','name','host','port','coin','algorithm','payout','tls',
                          'stratum_version','subscribe_ok','stratum_status','subscribe_ms',
                          'jobs_seen','first_job_ms','work_observation','authorization',
                          'shares_submitted','stratum_error']
                    w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore')
                    if f.tell()==0:w.writeheader()
                    w.writerow(r)
                with self.lock:
                    transition=self.ledger.record(pool,r)
                if transition:
                    if transition['kind']=='degraded':
                        self.write_event('warning',
                            f"Pool {pool['name']} advisory: 3 consecutive Stratum probe failures; "
                            "the Windows endpoint may be degraded. No pool switch made.")
                    else:
                        self.write_event('info',
                            f"Pool {pool['name']} advisory: 2 consecutive successful Stratum subscriptions "
                            "after an earlier degraded state. No pool switch made.")
            with self.lock:
                self.results=results
                self.last_scan=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
                self._save()
            self.write_event('info',f'Pool checks completed: {sum(r["reachable"] for r in results)}/{len(results)} TCP reachable, {sum(r.get("subscribe_ok",False) for r in results)}/{len(results)} Stratum subscribed. No pool settings changed.')
        except Exception as e:
            self.write_event('error',f'Pool monitor error: {e}')
        finally:
            with self.lock:self.running=False

    def _schedule(self):
        while not self.stop.wait(45):
            with self.lock:
                last=self.last_scan; interval=self.config['interval_hours']
            due=(last is None)
            if last:
                try: due=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(last)).total_seconds()>interval*3600
                except (ValueError,TypeError): due=True
            if due: self.launch()