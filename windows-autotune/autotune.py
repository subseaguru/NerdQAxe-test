#!/usr/bin/env python3
"""NerdQAxe++ cautious local autotune controller. Python 3.10+, stdlib only."""
import argparse
import csv
import datetime as dt
import http.client
import json
import math
import os
import sys
import webbrowser
from pathlib import Path
import secrets
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pool_monitor import Monitor
from miner_pool_observer import Correlator
from block_watch import BlockWatch
from mobile_view import MobileHandler
from data_retention import append_csv as save_bounded_sample, append_event as save_bounded_event
from log_export import build_archive
from storage_paths import data_dir

DATA = data_dir()
# All packaged builds are irrevocably read-only with respect to miner HTTP.
MONITOR_ONLY = bool(getattr(sys, 'frozen', False))
STATE_FILE = DATA / 'session.json'
RESULT_FILE = DATA / 'results.csv'
EVENT_FILE = DATA / 'events.jsonl'
DEFAULT_MINER = '192.168.1.171'
LOCK = threading.RLock()
STATE = dict(status='idle', miner=DEFAULT_MINER, baseline=None, latest=None,
             candidates=[], results=[], selected=None, messages=[], started_at=None,
             last_error=None, applied=None, plan=None, otp_required=False)
STOP = threading.Event()
THREAD = None
TOKEN = secrets.token_urlsafe(24)
POOL_MONITOR = None
MINER_POOL_OBSERVER = None
MINER_POOL_THREAD = None
BLOCK_WATCHER = None
MOBILE_SERVER = None


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def event(level, message, **fields):
    # Keep structured, bounded event summaries only. Arbitrary upstream
    # fields and raw payloads never enter persistent diagnostics.
    item = dict(at=stamp(), level=str(level)[:20], message=str(message)[:400])
    with LOCK:
        STATE['messages'] = ((STATE.get('messages') or []) + [item])[-40:]
        save_bounded_event(EVENT_FILE, item, limit=80, max_bytes=24576)
        persist()


def persist():
    # Compact interactive state; do not store unbounded candidate history.
    STATE['results']=(STATE.get('results') or [])[-40:]
    STATE['messages']=(STATE.get('messages') or [])[-40:]
    temp = STATE_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps(STATE, indent=2), encoding='utf-8')
    temp.replace(STATE_FILE)


def as_host(raw):
    u = urlsplit(raw if '://' in raw else 'http://' + raw)
    if u.scheme != 'http' or not u.hostname or u.username or u.password or u.path not in ('', '/'):
        raise ValueError('Use a plain local HTTP hostname/IP, e.g. 192.168.1.171')
    if u.port and not 1 <= u.port <= 65535:
        raise ValueError('Invalid port')
    return u.hostname, u.port or 80


def api(method, path, payload=None, otp=None, timeout=8):
    if MONITOR_ONLY and method.upper() != 'GET':
        raise PermissionError('Packaged monitor blocks miner-setting writes')
    host, port = as_host(STATE['miner'])
    c = http.client.HTTPConnection(host, port, timeout=timeout)
    headers = {'Accept': 'application/json', 'Connection': 'close'}
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode('utf-8')
    if otp:
        headers['X-TOTP'] = otp
    try:
        c.request(method, path, body=data, headers=headers)
        res = c.getresponse()
        raw = res.read()
        if not 200 <= res.status < 300:
            msg = raw[:300].decode('utf-8', errors='replace')
            if res.status == 401:
                raise RuntimeError('Miner denied request (401): local-network/OTP authorization required')
            raise RuntimeError(f'Miner HTTP {res.status}: {msg}')
        if not raw:
            return {}
        return json.loads(raw.decode('utf-8'))
    finally:
        c.close()


def setting_snapshot():
    d = api('GET', '/api/v2/settings')
    if not isinstance(d, dict):
        raise ValueError('Invalid settings response')
    freq = d.get('frequency')
    volt = d.get('coreVoltage')
    if not isinstance(freq, (float, int)) or not isinstance(volt, (float, int)):
        raise ValueError('Frequency/coreVoltage missing from /api/v2/settings')
    return d


def metric(d):
    for block in ('system', 'performance', 'power', 'thermal'):
        if not isinstance(d.get(block), dict):
            raise ValueError(f'Dashboard missing required {block} telemetry')
    sys = d['system']; perf = d['performance']; power = d['power']; t = d['thermal']
    x = dict(at=stamp(), uptime=float(sys.get('uptime', -1)),
             shutdown=bool(sys.get('shutdown', True)),
             boardError=int(sys.get('boardError', -1)),
             gh=float(perf.get('hashRate10m') or 0),
             gh1m=float(perf.get('hashRate1m') or 0),
             watts=float(power.get('watts') or 0),
             asic_temp=float(t.get('asicTemp') or 0),
             vr_temp=float(t.get('vrTemp') or 0),
             accepted=int(perf.get('sharesAccepted') or 0),
             rejected=int(perf.get('sharesRejected') or 0),
             asics=int(perf.get('asicCount') or 0),
             frequency=int(perf.get('frequency') or 0),
             errors=sum(float(c.get('errorHashRate') or 0) for c in perf.get('chips', []) if isinstance(c, dict)))
    for key in ('uptime', 'gh', 'watts', 'asic_temp', 'vr_temp', 'errors'):
        if not math.isfinite(x[key]):
            raise ValueError('Non-finite telemetry')
    return x


def update_live_snapshot(dashboard):
    """Refresh only selected, credential-free metrics from periodic GET."""
    x = metric(dashboard)
    with LOCK:
        STATE['latest']=x
        persist()


def read_metric():
    x = metric(api('GET', '/api/v2/dashboard'))
    with LOCK:
        STATE['latest'] = x
        persist()
    return x


def safety(x, limits, previous=None):
    if x['shutdown'] or x['boardError'] or x['asics'] != limits['asics']:
        raise RuntimeError(f'ASIC shutdown, board error or missing chips: {x}')
    if x['watts'] <= 1 or x['watts'] > limits['max_watts']:
        raise RuntimeError(f'Power out of allowed range: {x["watts"]:.2f} W')
    if x['asic_temp'] <= 1 or x['asic_temp'] > limits['max_asic_temp']:
        raise RuntimeError(f'ASIC temperature out of allowed range: {x["asic_temp"]:.2f} C')
    if x['vr_temp'] > limits['max_vr_temp']:
        raise RuntimeError(f'VR temperature out of allowed range: {x["vr_temp"]:.2f} C')
    if previous and x['uptime'] < previous['uptime']:
        raise RuntimeError('Miner rebooted during test')
    if previous and x['rejected'] > previous['rejected']:
        raise RuntimeError('Rejected share detected during test')
    if previous and x['accepted'] < previous['accepted']:
        raise RuntimeError('Share counters reset during test')
    if x['gh1m'] < 0 or x['gh'] <= 0:
        raise RuntimeError('ASIC hashrate missing or invalid during test')
    if x['errors'] > limits['max_error_gh']:
        raise RuntimeError(f'ASIC error-rate exceeds cap: {x["errors"]:.1f} GH/s')


def patch(freq, volt, otp=None):
    if MONITOR_ONLY:
        raise PermissionError('Read-only monitor cannot change frequency or voltage')
    api('PATCH', '/api/v2/settings', {'frequency': int(freq), 'coreVoltage': int(volt)}, otp=otp)
    time.sleep(2)
    s = setting_snapshot()
    if int(s['frequency']) != int(freq) or int(s['coreVoltage']) != int(volt):
        raise RuntimeError(f'Miner did not confirm settings: requested {freq}/{volt}, got {s["frequency"]}/{s["coreVoltage"]}')
    with LOCK:
        STATE['applied'] = dict(frequency=int(freq), coreVoltage=int(volt))
        persist()
    event('info', f'Confirmed setting: {freq} MHz, {volt} mV')


def guard_rest(seconds, limits, period=10, collect=True):
    samples = []
    previous = None
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if STOP.is_set():
            raise RuntimeError('User stopped tuning')
        x = read_metric()
        safety(x, limits, previous)
        previous = x
        if collect:
            samples.append(x)
        time.sleep(min(period, max(0.1, deadline - time.monotonic())))
    return samples


def plan_candidates(settings, max_drop_mhz=100, max_drop_mv=25, max_candidates=12):
    """Never go higher than current frequency or voltage. Conservative options."""
    f0, v0 = int(settings['frequency']), int(settings['coreVoltage'])
    freqs = sorted({int(x) for x in settings.get('frequencyOptions', []) if isinstance(x, (float, int))})
    volts = sorted({int(x) for x in settings.get('voltageOptions', []) if isinstance(x, (float, int))})
    if not freqs or not volts:
        raise RuntimeError('Miner did not supply supported frequency/voltage options; no automatic tuning')
    # Avoid any frequency beyond the currently validated operating point.
    freqs = [x for x in freqs if f0 - max_drop_mhz <= x <= f0]
    volts = [x for x in volts if v0 - max_drop_mv <= x <= v0]
    if not freqs or not volts:
        raise RuntimeError('No safe manufacturer-listed alternatives; no automatic tuning')
    # Device current value may not be in manufacturer dropdown, but it is our tested baseline.
    combos = [(f0, v0)]
    for freq in sorted(freqs, reverse=True):
        if freq != f0:
            combos.append((freq, v0))
    for volt in sorted(volts, reverse=True):
        if volt != v0:
            combos.append((f0, volt))
    # After an axis sweep, do only the nearest low-voltage/low-frequency pairs.
    for freq in sorted(freqs, reverse=True):
        for volt in sorted(volts, reverse=True):
            if freq < f0 and volt < v0:
                combos.append((freq, volt))
    return [dict(frequency=f, coreVoltage=v) for f, v in list(dict.fromkeys(combos))[:max_candidates]]


def score(samples, base, mode, limits):
    if len(samples) < 3:
        raise RuntimeError('Not enough telemetry samples to grade')
    gh = statistics.median(x['gh'] for x in samples)
    watts = statistics.median(x['watts'] for x in samples)
    err = statistics.median(x['errors'] for x in samples)
    # hashRate10m is smoothed; the caller must allow enough dwell time.
    if gh < base['gh'] * 0.70:
        raise RuntimeError('Hashrate declined more than 30% from baseline')
    if any(x['rejected'] > samples[0]['rejected'] for x in samples):
        raise RuntimeError('Rejected shares increased')
    if max(x['asic_temp'] for x in samples) > limits['max_asic_temp']:
        raise RuntimeError('ASIC temperature limit exceeded')
    score_value = (gh / watts) if mode == 'efficiency' else gh
    return dict(gh=round(gh, 4), watts=round(watts, 3), gh_per_w=round(gh/watts, 4),
                max_asic_temp=round(max(x['asic_temp'] for x in samples), 2),
                max_vr_temp=round(max(x['vr_temp'] for x in samples), 2),
                error_gh=round(err, 3), score=round(score_value, 5),
                samples=len(samples))


def append_csv(row):
    fields = ['timestamp', 'frequency', 'coreVoltage', 'ok', 'score', 'gh', 'watts', 'gh_per_w', 'max_asic_temp', 'max_vr_temp', 'error_gh', 'samples', 'reason']
    save_bounded_sample(RESULT_FILE,fields,row,limit=60,identity=(),
                        max_age_days=30,max_bytes=32768)


def run_tune(params):
    otp = params.get('totp') or None
    with LOCK:
        STATE.update(status='preflight', results=[], selected=None, started_at=stamp(), last_error=None)
        persist()
    baseline = None
    best = None
    try:
        baseline = setting_snapshot()
        b0 = read_metric()
        limits = dict(asics=b0['asics'], max_watts=float(params.get('max_watts', 105)),
                      max_asic_temp=float(params.get('max_asic_temp', 60)),
                      max_vr_temp=float(params.get('max_vr_temp', 75)),
                      max_error_gh=float(params.get('max_error_gh', 150)))
        if baseline.get('otp'):
            raise RuntimeError('OTP is enabled on the miner: unattended settings updates are unsupported')
        if b0['asics'] != 4:
            raise RuntimeError(f'Expected exactly four BM1370 chips; reported {b0["asics"]}')
        safety(b0, limits)
        candidates = plan_candidates(baseline)
        with LOCK:
            STATE.update(baseline={'frequency':int(baseline['frequency']), 'coreVoltage':int(baseline['coreVoltage'])},
                         candidates=candidates, plan=dict(limits=limits,mode=params['mode'],
                         dwell_seconds=int(params['dwell_seconds']),warmup_seconds=int(params['warmup_seconds'])))
            persist()
        event('info', f'Saved original settings: {baseline["frequency"]} MHz / {baseline["coreVoltage"]} mV; {len(candidates)} candidates')
        # Warmup and dwell defaults are 12+20 minutes; 10m average needs time to settle.
        for idx,c in enumerate(candidates):
            if STOP.is_set():
                raise RuntimeError('User stopped tuning')
            event('info', f'Testing {idx+1}/{len(candidates)}: {c["frequency"]} MHz / {c["coreVoltage"]} mV')
            with LOCK:
                STATE['status'] = f'testing {idx+1}/{len(candidates)}'
                persist()
            row = dict(timestamp=stamp(), **c, ok=False)
            try:
                patch(c['frequency'], c['coreVoltage'], otp)
                guard_rest(int(params['warmup_seconds']), limits, collect=False)
                ss=guard_rest(int(params['dwell_seconds']), limits)
                evaluation=score(ss, b0, params['mode'], limits)
                row.update(evaluation,ok=True)
                # Avoid selecting tiny apparent gains: baseline is the tie-breaker.
                if best is None or evaluation['score'] > best['score']*1.01:
                    best=dict(**c, **evaluation)
                event('info', f'Pass: {evaluation["gh"]:.1f} GH/s, {evaluation["watts"]:.1f} W, {evaluation["gh_per_w"]:.2f} GH/W')
            except Exception as exc:
                row['reason']=str(exc)
                event('warning', f'Candidate failed: {str(exc)}')
                # Revert before testing other candidates; an unreachable miner is fatal.
                patch(baseline['frequency'],baseline['coreVoltage'],otp)
                # Conservative: fail entire test on hard telemetry limits, user abort, or API failure.
                if any(term in str(exc) for term in ('Power out', 'temperature out', 'Board', 'ASIC shutdown','Miner rebooted','Rejected', 'User stopped', 'Miner HTTP', 'timed out', 'refused', 'settings', 'board error', 'missing chips','counters reset','hashrate missing','ASIC error-rate')):
                    raise
            finally:
                with LOCK:
                    STATE['results'].append(row)
                    persist()
                append_csv(row)
        if best is None:
            raise RuntimeError('No candidate passed validation')
        patch(best['frequency'],best['coreVoltage'],otp)
        # Ensure the selected profile is stable after final application.
        last_check=read_metric()
        safety(last_check, limits)
        with LOCK:
            STATE.update(status='locked',selected=best)
            persist()
        event('success', f'Best validated setting locked: {best["frequency"]} MHz / {best["coreVoltage"]} mV')
    except Exception as exc:
        event('error', f'Autotune stopped: {exc}')
        with LOCK:
            STATE['last_error'] = str(exc)
            STATE['status'] = 'rollback'
            persist()
        if baseline:
            try:
                patch(baseline['frequency'],baseline['coreVoltage'],otp)
                event('warning','Original settings restored')
            except Exception as recover:
                event('error', f'AUTOMATIC ROLLBACK FAILED: {recover}; restore original in NerdOS Settings immediately')
        with LOCK:
            STATE['status'] = 'stopped'
            persist()
    finally:
        STOP.clear()


PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>NerdQAxe++ AutoTune</title><style>
:root{font-family:system-ui,Segoe UI,sans-serif;color:#e3e8f5;background:#0d1322}*{box-sizing:border-box}body{margin:0 auto;max-width:1120px;padding:24px}
h1{font-size:26px;margin:0 0 8px}.muted{color:#9daac3}.line{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.panel{background:#172238;border:1px solid #2a3b57;border-radius:12px;padding:18px;margin-top:14px}
small{font-size:12px}.value{font-size:28px;font-weight:700}label{display:block;margin:10px 0 5px;color:#b7c4df;font-size:14px}
input,select,textarea{background:#0c1527;color:#e3e8f5;border:1px solid #3b5073;border-radius:7px;padding:10px;width:100%;max-width:320px}
button{border:0;background:#3486e8;color:white;padding:11px 16px;border-radius:8px;cursor:pointer;font-weight:650}button.secondary{background:#35445e}button.danger{background:#a34243}
button:disabled{opacity:.5}table{width:100%;border-collapse:collapse}td,th{padding:10px 8px;text-align:left;border-bottom:1px solid #33445a;font-size:13px}pre{max-height:280px;overflow:auto;white-space:pre-wrap;color:#bac6dc} .warning{color:#ffd38a}
</style></head><body><h1>NERDQAXE++ <span style="color:#69aefc">AUTOTUNE</span></h1><p class="muted">Local controller · No cloud connection · Changes are applied through official NerdOS v1.1.2 APIs</p>
<div class="panel"><div class="line"><label>Miner IP <input id="miner" value="192.168.1.171"></label><button onclick="connectMiner()">Connect & Inspect</button><span id="status">Idle</span></div><p class="muted" id="baseline"></p></div>
<div class="grid"><div class="panel"><div class="muted">10m hashrate</div><div class="value" id="hash">—</div></div><div class="panel"><div class="muted">Power</div><div class="value" id="power">—</div></div><div class="panel"><div class="muted">ASIC temperature</div><div class="value" id="temp">—</div></div><div class="panel"><div class="muted">Share acceptance</div><div class="value" id="shares">—</div></div></div>
<div class="panel" id="tuningPanel"><h2>Automatic conservative sweep</h2><p class="warning">Safety policy: only test frequency and voltage at or BELOW their current levels. This optimizes efficiency at reduced settings; it is not an overclocking tool. Do not run unattended during initial hardware validation. Firmware-side autonomous rollback is NOT installed.</p>
<div class="grid"><div><label>Goal</label><select id="mode"><option value="efficiency">Best efficiency (GH/W)</option><option value="hashrate">Highest hashrate within current cap</option></select></div><div><label>Warm-up per candidate (minutes)</label><input type="number" id="warmup" min="10" max="60" value="12"></div><div><label>Measure per candidate (minutes)</label><input type="number" id="dwell" min="15" max="120" value="20"></div><div><label>Maximum power (W)</label><input type="number" id="watts" min="50" max="150" value="105"></div><div><label>ASIC cutoff (°C)</label><input type="number" id="asictemp" min="45" max="70" value="60"></div><div><label>Voltage-regulator cutoff (°C)</label><input type="number" id="vrtemp" min="45" max="85" value="75"></div></div>
<p><label><input id="confirm" type="checkbox" style="width:auto"> I understand tuning changes miner settings and that this Windows computer must stay on.</label></p>
<div class="line"><button onclick="start()">Start controlled sweep</button><button class="danger" onclick="stop()">STOP / Restore original</button><button class="secondary" onclick="refresh()">Refresh</button></div><p class="muted">Results and log events are saved in this program's <code>data/</code> folder. Pool profile credentials, if entered, are stored locally in data/pools.json. The passive Stratum observer does not transmit them.</p></div>
<div class="panel"><h2>Pool health monitor (advisory only)</h2><p class="muted">Scheduled DNS, TCP/TLS and read-only Stratum V1 <code>mining.subscribe</code> checks from this Windows PC. Does not authorize workers or submit shares. Successful subscription does not establish useful work, payout, miner-side latency or profit. Pool switching disabled.</p>
<div class="line"><label>Check interval (hours) <input type="number" id="poolHours" min="1" max="168" value="4"></label><button class="secondary" onclick="poolCheck()">Check pools now</button><button class="secondary" onclick="savePools()">Save pool list</button></div>
<label>Pool profiles (JSON array; coin DGB, algorithm SHA256d)</label><textarea id="poolList" rows="8" spellcheck="false"></textarea>
<p id="poolStatus" class="muted"></p><table><thead><tr><th>Pool</th><th>Endpoint</th><th>DNS</th><th>TCP/TLS</th><th>Median connect</th><th>Stratum V1</th><th>Subscribe</th><th>History</th><th>95% lower</th><th>Evidence state</th><th>Jobs seen*</th><th>Last checked</th></tr></thead><tbody id="poolRows"></tbody></table>
<p id="poolCompare" class="muted">Awaiting repeated Stratum observations.</p><p class="muted">Reliability: rolling 14 days / up to 48 probes. A conservative 95% Wilson lower bound is shown only for protocol subscription success. A minimum of six decisive samples is required before comparisons; no payout or miner-side share claim.</p><p class="muted">*Job notifications are observed passively, without authorization; zero notifications does NOT mean a pool stopped serving actual miners. Server may require authorization before sending work.</p><p class="warning">Stratum subscription latency is not a profitability metric. Automatic pool switching is intentionally NOT enabled in this version.</p></div>
<div class="panel"><h2>Actual miner-side pool/share evidence (read-only)</h2><p class="muted">NerdOS dashboard data from the miner every 60 seconds after Connect &amp; Inspect. Reports active pool and connection status, 1m hashrate, global share deltas only with unchanged single-pool context, and possible incidents. No wallet usernames retained. Distinguishes miner connection from Windows Stratum probes. No pool switching.</p><button class="secondary" onclick="minerPoolCheck()">Read miner pool state now</button><p id="minerPoolState" class="muted">Not connected</p><pre id="minerPoolIncidents">No observations</pre></div>
<div class="panel"><h2>Fan feedback verification</h2><p class="muted">Compares fan duty commands with tachometer RPM across repeated samples. Fan-header voltage is not measured; a connector might be unused. No fan settings are changed.</p><pre id="fanHealthState">Awaiting fan telemetry</pre></div>
<div class="panel"><h2>Hourly &amp; daily baselines (UTC)</h2><p class="muted">Compact aggregates persist across restarts. Counts show actual samples collected, not continuous uptime. A low sample count means partial coverage; no missing readings are inferred.</p><pre id="rollupStatus">Waiting for a connected miner and the first summary sample</pre></div>
<div class="panel"><h2>Block finder &amp; chain status (DigiByte, read-only)</h2><p class="muted">When configured with SoloPool's public miner JSON API URL, this watcher checks every 3 minutes. Displays blocks reported by the pool, rewards assigned in coinbase, and independent blockchain verification (where the explorer supports it). A pool report is not yet chain verification, and solo rewards are not pool credits. Wallet identifiers and API URL stay on this PC, never in diagnostic exports or the phone view.</p>
<div class="line"><label>SoloPool JSON API URL <input id="blockUrl" type="url" placeholder="https://dgb-sha.solopool.org/api/…" autocomplete="off"></label><button class="secondary" onclick="saveBlockWatch()">Save feed</button><button class="secondary" onclick="checkBlocks()">Check blocks now</button><button class="secondary" onclick="clearBlockWatch()">Disable feed</button></div><p class="muted" id="blockWatchStatus">Feed not configured. Configure only after verifying the pool's actual public JSON URL.</p>
<p class="muted">The separate mobile dashboard runs at <code>http://127.0.0.1:8766</code> by default. Access remotely only through private Tailscale Serve (never Funnel or router port forwarding).</p></div>
<div class="panel"><h2>Download diagnostics</h2><p class="muted">Export compact recent baseline summaries, incidents, TCP/Stratum measurements and miner telemetry. Raw logs are not retained. The export does not include credentials, wallet addresses or raw miner firmware logs.</p><button class="secondary" onclick="downloadLogs()">Download All AutoTune Logs (.zip)</button><span id="downloadStatus" class="muted" style="margin-left:12px"></span></div>
<div class="panel"><h2>Results</h2><table><thead><tr><th>Frequency</th><th>Voltage</th><th>10m hashrate</th><th>Power</th><th>GH/W</th><th>Outcome</th></tr></thead><tbody id="rows"></tbody></table></div><div class="panel"><h2>Activity log</h2><pre id="log"></pre></div>
<script>
async function request(path,body){let o=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Controller-Token':window.autotuneToken},body:JSON.stringify(body)};let r=await fetch(path,o);let x=await r.json();if(!r.ok)throw Error(x.error||r.statusText);return x}
async function downloadLogs(){const status=document.getElementById('downloadStatus');try{status.textContent='Preparing archive…';const r=await fetch('/download/logs.zip',{headers:{'X-Controller-Token':window.autotuneToken},cache:'no-store'});if(!r.ok){const err=await r.json();throw Error(err.error||r.statusText)}const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='NerdQAxe-AutoTune-Logs-'+new Date().toISOString().slice(0,10)+'.zip';document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);status.textContent='Archive downloaded';}catch(e){status.textContent='Download failed: '+e.message}}
async function connectMiner(){try{let x=await request('/action/connect',{miner:document.getElementById('miner').value});alert(`Connected: ${x.frequency} MHz, ${x.coreVoltage} mV`);refresh()}catch(e){alert(e.message)}}
async function start(){if(!document.getElementById('confirm').checked){alert('Confirm the risk acknowledgement first.');return}let p={mode:document.getElementById('mode').value,warmup_seconds:60*Number(document.getElementById('warmup').value),dwell_seconds:60*Number(document.getElementById('dwell').value),max_watts:Number(document.getElementById('watts').value),max_asic_temp:Number(document.getElementById('asictemp').value),max_vr_temp:Number(document.getElementById('vrtemp').value),confirmed:true};try{await request('/action/start',p);refresh()}catch(e){alert(e.message)}}
async function stop(){try{await request('/action/stop',{});refresh()}catch(e){alert(e.message)}}
async function poolCheck(){try{await request('/action/pool-scan',{});refresh()}catch(e){alert(e.message)}}
async function minerPoolCheck(){try{let result=await request('/action/miner-pool-check',{});if(!result.started)alert('Miner pool observer busy or no connected miner.');refresh()}catch(e){alert(e.message)}}
async function saveBlockWatch(){try{await request('/action/block-watch-config',{url:document.getElementById('blockUrl').value.trim()});document.getElementById('blockUrl').value='';refresh()}catch(e){alert(e.message)}}
async function clearBlockWatch(){if(!confirm('Disable automatic pool block feed? Existing block history remains local.'))return;try{await request('/action/block-watch-config',{url:''});refresh()}catch(e){alert(e.message)}}
async function checkBlocks(){try{await request('/action/block-watch-check',{});setTimeout(refresh,1000)}catch(e){alert(e.message)}}
async function savePools(){try{const pools=JSON.parse(document.getElementById('poolList').value);await request('/action/pool-config',{interval_hours:Number(document.getElementById('poolHours').value),pools});document.getElementById('poolList').dataset.edited='';alert('Pool list saved. Settings on miner unchanged.');refresh()}catch(e){alert(e.message)}}
async function refresh(){try{let x=await request('/state');document.getElementById('status').textContent=x.status; if(document.activeElement.id!=='miner')document.getElementById('miner').value=x.miner;
if(x.baseline)document.getElementById('baseline').textContent='Original: '+x.baseline.frequency+' MHz / '+x.baseline.coreVoltage+' mV. Selected: '+(x.selected?x.selected.frequency+' MHz / '+x.selected.coreVoltage+' mV':'not locked');
let m=x.latest;if(m){document.getElementById('hash').textContent=(m.gh/1000).toFixed(3)+' TH/s';document.getElementById('power').textContent=m.watts.toFixed(1)+' W';document.getElementById('temp').textContent=m.asic_temp.toFixed(1)+' °C';document.getElementById('shares').textContent=m.accepted+' / '+m.rejected}
document.getElementById('rows').innerHTML=(x.results||[]).map(r=>'<tr><td>'+r.frequency+' MHz</td><td>'+r.coreVoltage+' mV</td><td>'+(r.gh||'—')+'</td><td>'+(r.watts||'—')+'</td><td>'+(r.gh_per_w||'—')+'</td><td>'+(r.ok?'PASS':r.reason||'FAIL')+'</td></tr>').join('');document.getElementById('log').textContent=(x.messages||[]).slice(-35).map(m=>m.at+' '+m.level.toUpperCase()+': '+m.message).join('\n');
let p=x.pool_monitor;if(p){document.getElementById('poolStatus').textContent='Scan: '+(p.running?'IN PROGRESS':p.last_scan||'not yet completed')+' · Profiles: '+p.config.pools.length+' · Advisory only';
if(document.activeElement.id!=='poolList' && !document.getElementById('poolList').dataset.edited){document.getElementById('poolList').value=JSON.stringify(p.config.pools.map(y=>{let z={...y};delete z.has_password;return z}),null,2)}
if(document.activeElement.id!=='poolHours')document.getElementById('poolHours').value=p.config.interval_hours;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const scores=p.reliability||{};
const leader=(p.recommendation||[]).map(group=>group.coin+'/'+group.algorithm+' '+group.payout+': '+group.observed_leader.name+' — '+group.observed_leader.success_pct+'% successful subscriptions across '+group.observed_leader.samples+' checks (95% lower bound '+group.observed_leader.lower_bound_pct+'%)');
document.getElementById('poolCompare').textContent=leader.length?'Observed subscription leaders (advisory only): '+leader.join(' | '):'Not enough repeated successful Stratum observations to compare endpoints.';
document.getElementById('poolRows').innerHTML=p.results.map(y=>{const h=scores[y.id]||{};return '<tr><td>'+esc(y.name)+'</td><td>'+esc(y.host)+':'+esc(y.port)+'</td><td>'+(y.dns_ok?'OK':'FAIL')+'</td><td>'+(y.reachable?'OK':'FAIL')+'</td><td>'+esc(y.latency_ms??'—')+' ms</td><td>'+esc(y.stratum_status||'not checked')+'</td><td>'+esc(y.subscribe_ms??'—')+' ms</td><td>'+esc(h.successes??0)+' / '+esc(h.decisive??0)+'</td><td>'+esc(h.wilson_lower_pct??'—')+'%</td><td>'+esc(h.state||'insufficient')+' ('+esc(h.confidence||'insufficient')+')</td><td>'+esc(y.jobs_seen??'—')+'</td><td>'+esc(y.checked_at)+'</td></tr>'}).join('');}
let watch=x.block_watch||{};
document.getElementById('blockWatchStatus').textContent=watch.configured?'Block feed configured · last checked '+(watch.last_polled_utc||'not yet')+' · miner blocks '+(watch.stats?.total_blocks??'unknown')+' · '+(watch.blocks||[]).length+' retained · '+(watch.last_error||'no reported API error'):'Block feed not configured. Your miner and mobile dashboard continue functioning without it.';
let obs=x.miner_pool_observer;
if(obs){const h=obs.latest;document.getElementById('minerPoolState').textContent=obs.last_error?obs.last_error:h?('Miner active pool: '+h.active_pool+':'+(h.active_port??'—')+' · connected: '+h.active_connected+' · 1m: '+h.hashrate_1m_gh.toFixed(1)+' GH/s · share deltas: '+(h.delta_accepted??'unknown')+' accepted / '+(h.delta_rejected??'unknown')+' rejected · Windows Stratum: '+h.pool_probe_status+' · observation: '+h.evidence):'Waiting for first read-only sample';
document.getElementById('minerPoolIncidents').textContent=(obs.active_incidents||[]).length?'Advisories: '+obs.active_incidents.join(', '):'No active advisories (not proof of problem-free mining)';
const fh=obs.fans||{};
document.getElementById('fanHealthState').textContent=fh.available?(fh.fan_channels||[]).map(f=>'Channel '+f.channel+': '+f.commanded_duty_pct+'% commanded; '+f.measured_rpm+' RPM; '+f.observation+(f.advisory_active?' (NO TACH ADVISORY)':'')).join('\n'):'No validated fan readings yet';
const summary=obs.summaries||{};
const metric=(row,key)=>row?.metrics?.[key]?.avg;
const fmt=(v,n=2)=>typeof v==='number'&&Number.isFinite(v)?v.toFixed(n):'—';
const display=(tag,rows)=>rows.slice(0,tag==='Hour'?6:7).map(r=>tag+' '+r.period_utc+' · '+r.samples+'/'+r.expected_minute_samples+' readings ('+r.sample_coverage_pct+'% estimated) · '+fmt(metric(r,'hashrate_10m_gh')/1000,3)+' TH/s · '+fmt(metric(r,'input_power_w'))+' W · '+fmt(metric(r,'efficiency_gh_per_w'))+' GH/W · '+fmt(metric(r,'asic_temp_c'))+'°C ASIC · +'+r.shares_accepted_delta+' accepted, +'+r.shares_rejected_delta+' rejected ('+r.share_delta_intervals+' comparable intervals)').join('\n');
document.getElementById('rollupStatus').textContent=obs.summary_error||!summary.available?'Summaries unavailable or not yet initialized':(display('Hour',summary.hourly||[])+'\n\n'+display('Day',summary.daily||[]))||'Waiting for the first sample';
}
}catch(e){console.error(e)}}
document.getElementById('poolList').addEventListener('input',()=>{document.getElementById('poolList').dataset.edited='1'});
refresh();setInterval(refresh,5000);
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        b=json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == '/':
            page = PAGE
            if MONITOR_ONLY:
                page = page.replace('id="tuningPanel"', 'id="tuningPanel" style="display:none"')
                page = page.replace('Local controller · No cloud connection · Changes are applied through official NerdOS v1.1.2 APIs',
                                    'READ-ONLY Windows monitoring release · miner settings cannot be changed')
                page = page.replace('NERDQAXE++ <span style="color:#69aefc">AUTOTUNE</span>',
                                    'NERDQAXE++ <span style="color:#69aefc">MONITOR</span>')
            b=page.replace('window.autotuneToken}', f'window.autotuneToken}}').encode('utf-8')
            # Per-process token placed in page, not persisted in files.
            b=b.replace(b'<script>\nasync function request',f'<script>\nwindow.autotuneToken={json.dumps(TOKEN)};\nasync function request'.encode())
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Security-Policy', "default-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; base-uri 'none'")
            self.send_header('Content-Length',str(len(b)))
            self.end_headers();self.wfile.write(b)
        elif self.path == '/download/logs.zip':
            if self.headers.get('X-Controller-Token') != TOKEN:
                return self.send_json({'error':'Controller token required'},403)
            try:
                with LOCK:
                    body = build_archive(DATA)
                self.send_response(200)
                self.send_header('Content-Type','application/zip')
                self.send_header('Content-Disposition','attachment; filename="NerdQAxe-AutoTune-Logs.zip"')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (OSError, ValueError, UnicodeError) as exc:
                self.send_json({'error':'Export failed: ' + str(exc)},500)
        elif self.path == '/state':
            with LOCK:
                state=STATE.copy()
            state['pool_monitor']=POOL_MONITOR.public() if POOL_MONITOR else None
            state['miner_pool_observer']=MINER_POOL_OBSERVER.snapshot() if MINER_POOL_OBSERVER else None
            state['monitor_only']=MONITOR_ONLY
            state['block_watch']=BLOCK_WATCHER.public() if BLOCK_WATCHER else None
            state['mobile_port']=MOBILE_SERVER.server_address[1] if MOBILE_SERVER else None
            self.send_json(state)
        else:
            self.send_json({'error':'Not found'},404)

    def do_POST(self):
        global THREAD
        if self.headers.get('X-Controller-Token') != TOKEN:
            return self.send_json({'error':'Controller token required'},403)
        try:
            if int(self.headers.get('Content-Length','0'))>10000:
                return self.send_json({'error':'Body too large'},413)
            data=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))) or b'{}')
            if self.path == '/action/connect':
                if THREAD and THREAD.is_alive():
                    raise ValueError('Cannot change miner during active tuning')
                host,port=as_host(data.get('miner',''))
                with LOCK:
                    STATE['miner']=host+((':'+str(port)) if port != 80 else '')
                    persist()
                s=setting_snapshot()
                x=read_metric()
                MINER_POOL_OBSERVER.set_target(STATE['miner'])
                # Correlation uses the same source-verified read-only dashboard.
                # No miner PATCH/setting change is initiated by this observer.
                MINER_POOL_OBSERVER.poll(lambda:api('GET','/api/v2/dashboard',timeout=5),
                                         health=lambda:POOL_MONITOR.public() if POOL_MONITOR else None,
                                         is_tuning=lambda:THREAD is not None and THREAD.is_alive(),
                                         on_sample=update_live_snapshot)
                event('info',f'Connected to {host}: {s["frequency"]} MHz / {s["coreVoltage"]} mV, {x["asics"]} chips')
                return self.send_json({'frequency':s['frequency'],'coreVoltage':s['coreVoltage']})
            if self.path == '/action/start':
                if MONITOR_ONLY:
                    return self.send_json({'error':'Read-only release: tuning disabled'},403)
                if THREAD and THREAD.is_alive():
                    raise ValueError('A tuning run is already active')
                if not data.get('confirmed') or data.get('mode') not in ('efficiency','hashrate'):
                    raise ValueError('Risk acknowledgement and optimization objective required')
                if not 600<=int(data.get('warmup_seconds',0))<=3600 or not 900<=int(data.get('dwell_seconds',0))<=7200:
                    raise ValueError('Warmup must be 10-60min and measurement 15-120min')
                if not 50<=float(data.get('max_watts',0))<=150 or not 45<=float(data.get('max_asic_temp',0))<=70 or not 45<=float(data.get('max_vr_temp',0))<=85:
                    raise ValueError('Safety limits outside supported ranges')
                STOP.clear()
                THREAD=threading.Thread(target=run_tune,args=(data,),daemon=True)
                THREAD.start()
                return self.send_json({'started':True})
            if self.path == '/action/pool-config':
                POOL_MONITOR.set_config(data)
                return self.send_json({'saved':True})
            if self.path == '/action/pool-scan':
                return self.send_json({'launched':POOL_MONITOR.launch()})
            if self.path == '/action/block-watch-config':
                url=data.get('url')
                if url is None:
                    raise ValueError('Enter a verified SoloPool DGB API JSON URL')
                if not isinstance(url,str):
                    raise ValueError('Invalid block watch URL')
                if not url.strip():
                    BLOCK_WATCHER.clear_config()
                    return self.send_json({'saved':True,'configured':False})
                BLOCK_WATCHER.configure(url)
                return self.send_json({'saved':True,'configured':True})
            if self.path == '/action/block-watch-check':
                BLOCK_WATCHER.kick.set()
                return self.send_json({'started':True})
            if self.path == '/action/miner-pool-check':
                ok=MINER_POOL_OBSERVER.poll(
                    lambda:api('GET','/api/v2/dashboard',timeout=5),
                    health=lambda:POOL_MONITOR.public() if POOL_MONITOR else None,
                    is_tuning=lambda:THREAD is not None and THREAD.is_alive(),
                    on_sample=update_live_snapshot)
                return self.send_json({'started':ok})
            if self.path == '/action/stop':
                if MONITOR_ONLY:
                    return self.send_json({'error':'Read-only release: no tuning is running'},403)
                STOP.set();event('warning','STOP requested; restore will occur when worker reads flag')
                return self.send_json({'stopping':True})
            raise ValueError('Unknown action')
        except Exception as exc:
            return self.send_json({'error':str(exc)},400)


def mobile_snapshot():
    """All fields deliberately selected; no control token or LAN IP disclosed."""
    with LOCK:
        latest=STATE.get('latest') or {}
        metrics={k:latest.get(k) for k in (
            'at','gh','gh1m','watts','asic_temp','vr_temp',
            'accepted','rejected','uptime','shutdown','boardError')}
    observer=MINER_POOL_OBSERVER.snapshot() if MINER_POOL_OBSERVER else {}
    recent=observer.get('latest') or {}
    public_recent={k:recent.get(k) for k in (
        'checked_at','hashrate_1m_gh','hashrate_10m_gh',
        'shares_accepted','shares_rejected','active_connected',
        'incident_count')}
    fans=observer.get('fans') or {}
    sanitized_fans=[{k:x.get(k) for k in ('channel','measured_rpm',
                      'commanded_duty_pct','observation')} for x in
                      fans.get('fan_channels',[]) if isinstance(x,dict)]
    return {
        'read_only':True,
        'metrics':metrics,
        'miner':{
            'latest':public_recent,
            'last_error':observer.get('last_error'),
            'active_incidents':observer.get('active_incidents') or [],
            'fans':{'fan_channels':sanitized_fans},
            'summaries':observer.get('summaries') or {}
        },
        'block_watch':BLOCK_WATCHER.public() if BLOCK_WATCHER else
                      {'configured':False,'stats':None,'blocks':[]}
    }


def main():
    global POOL_MONITOR, MINER_POOL_OBSERVER, MINER_POOL_THREAD, BLOCK_WATCHER, MOBILE_SERVER
    p=argparse.ArgumentParser()
    p.add_argument('--miner',default=DEFAULT_MINER)
    p.add_argument('--port',default=8765,type=int)
    p.add_argument('--mobile-port',default=8766,type=int,
                   help='Separate local-only, GET-only phone dashboard port')
    p.add_argument('--no-mobile',action='store_true',
                   help='Disable the local-only mobile dashboard')
    p.add_argument('--monitor-only',action='store_true',help='Disable miner writes in source mode')
    p.add_argument('--no-browser',action='store_true',help='Do not launch default browser')
    args=p.parse_args()
    global MONITOR_ONLY
    MONITOR_ONLY = MONITOR_ONLY or args.monitor_only
    with LOCK:
        if STATE_FILE.exists():
            try:
                old=json.loads(STATE_FILE.read_text(encoding='utf-8'))
                STATE['messages']=old.get('messages',[])[-40:]
                STATE['results']=old.get('results',[])[-40:]
                # Deliberately DO NOT restart tuning after a controller crash.
                if old.get('status','idle') not in ('idle','locked','stopped'):
                    STATE['status']='interrupted'
                    STATE['last_error']='Previous controller ended during tuning. Review the miner settings before restarting.'
                    STATE['baseline']=old.get('baseline')
                    STATE['selected']=old.get('selected')
                    STATE['applied']=old.get('applied')
            except (OSError,ValueError):
                pass
        STATE['miner']=args.miner
        persist()
    POOL_MONITOR=Monitor(write_event=lambda level,message: event(level,message))
    BLOCK_WATCHER=BlockWatch(DATA,event=lambda level,message: event(level,message))
    threading.Thread(target=BLOCK_WATCHER.run,daemon=True,
                     name='read-only-pool-blockwatch').start()
    MINER_POOL_OBSERVER=Correlator(DATA/'miner_pool_checks.csv',
                                  event=lambda level,message:event(level,message))
    MINER_POOL_THREAD=threading.Thread(
        target=MINER_POOL_OBSERVER.run,
        kwargs=dict(fetch=lambda:api('GET','/api/v2/dashboard',timeout=5),
                    health=lambda:POOL_MONITOR.public() if POOL_MONITOR else None,
                    is_tuning=lambda:THREAD is not None and THREAD.is_alive(),
                    period=60,on_sample=update_live_snapshot),
        daemon=True,name='miner-pool-readonly-observer')
    MINER_POOL_THREAD.start()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    if not args.no_mobile:
        try:
            MobileHandler.status_supplier=staticmethod(mobile_snapshot)
            MOBILE_SERVER=ThreadingHTTPServer(('127.0.0.1',args.mobile_port),MobileHandler)
            MOBILE_SERVER.daemon_threads=True
            threading.Thread(target=MOBILE_SERVER.serve_forever,
                             name='private-mobile-view',daemon=True).start()
            print(f'Private mobile view (localhost only): http://127.0.0.1:{args.mobile_port}',flush=True)
            print('To access while traveling, use a private Tailscale Serve tunnel to this port; never open a router port.',flush=True)
        except OSError:
            MOBILE_SERVER=None
            print('Private mobile viewer unavailable: local port in use; desktop monitor still running.',flush=True)
    address=f'http://127.0.0.1:{server.server_address[1]}'
    print('NerdQAxe++ Monitor:' if MONITOR_ONLY else 'NerdQAxe++ AutoTune:', address, flush=True)
    if MONITOR_ONLY:
        print('READ ONLY: frequency, voltage and miner pool settings cannot be changed.', flush=True)
    if not args.no_browser:
        threading.Thread(target=lambda: webbrowser.open(address),
                         name='open-dashboard-browser',daemon=True).start()
    print('Local only. Close browser does not stop tuning; keep this console and PC running.')
    print('If script/PC is killed mid-tune, firmware has no autonomous revert. Verify settings.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('Stopping (CTRL-C).')
        STOP.set()
        if THREAD and THREAD.is_alive():
            print('Restoring original settings; keep this console open until complete...')
            THREAD.join()
        if POOL_MONITOR: POOL_MONITOR.stop.set()
        if MINER_POOL_OBSERVER: MINER_POOL_OBSERVER.stop.set()
        if BLOCK_WATCHER: BLOCK_WATCHER.stop.set(); BLOCK_WATCHER.kick.set()
        if MOBILE_SERVER: MOBILE_SERVER.shutdown(); MOBILE_SERVER.server_close()
        server.server_close()

if __name__=='__main__':
    main()