"""Separate GET-only mobile web server, bound to localhost for Tailscale Serve.

No tuning, pool configuration, logs, wallet IDs, miner HTTP host, or controller
token is available through this server. Never bind it to 0.0.0.0 and never
publish through Tailscale Funnel or public port forwarding.
"""
from http.server import BaseHTTPRequestHandler
import json
from urllib.parse import urlsplit

PAGE = r"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0b1322">
<title>NerdQAxe Monitor — Private Mobile</title>
<style>
:root{font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#edf2fc;background:#0b1322}
*{box-sizing:border-box}body{margin:0 auto;max-width:740px;padding:16px}
header{display:flex;align-items:center;justify-content:space-between;gap:12px}
h1{font-size:23px;margin:8px 0}.sub{font-size:13px;color:#a3b7d2;margin:4px 0 18px}
h2{font-size:16px;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.card,.panel{background:#17253c;border:1px solid #2c4160;border-radius:12px;padding:15px}
.panel{margin-top:12px}.key{color:#b4c3d8;font-size:12px}.value{font-size:23px;font-weight:700;margin:5px 0}
.muted{color:#b4c3d8;font-size:12px}.status{font-weight:700;font-size:13px}
.good{color:#7fe6b4}.warn{color:#ffd38a}.bad{color:#ff9b9b}
#blocks{display:grid;gap:10px}.block{border:1px solid #3b5073;border-radius:9px;padding:12px}
.line{display:flex;align-items:center;justify-content:space-between;gap:12px}
.blockrow{font-size:13px;margin-top:6px}.block code{font-size:11px;word-break:break-all;color:#b6d6ff}
a{color:#9bc6ff;text-decoration:none}.fixed{font-variant-numeric:tabular-nums}
@media(min-width:600px){body{padding:28px}.grid{grid-template-columns:repeat(4,minmax(0,1fr))}.value{font-size:22px}}
</style></head><body>
<header><h1>NerdQAxe <span style="color:#86c4ff">Mobile</span></h1><span id="connection" class="status warn">Checking…</span></header>
<p class="sub">Private read-only monitoring. No controls can alter the miner, mining pool, frequency or voltage.</p>
<div class="grid">
<div class="card"><div class="key">10-minute hashrate</div><div id="hash" class="value fixed">—</div></div>
<div class="card"><div class="key">Input power</div><div id="power" class="value fixed">—</div></div>
<div class="card"><div class="key">ASIC / VR temperatures</div><div id="temp" class="value fixed">—</div></div>
<div class="card"><div class="key">Efficiency</div><div id="eff" class="value fixed">—</div></div>
</div>
<section class="panel"><h2>Miner health</h2><div id="health" class="muted">Awaiting miner observations</div><div id="fan" class="muted" style="margin-top:8px"></div>
<div class="muted" id="updated" style="margin-top:8px"></div></section>
<section class="panel"><div class="line"><h2>SoloPool block history</h2><span id="poolstat" class="muted"></span></div>
<p class="muted">Pool-reported blocks, independent chain verification, and reward assigned in the coinbase are separate signals. Rewards are not a pool balance; confirmations and wallet spendability are distinct.</p>
<div id="poolMetrics" class="muted"></div><div id="blocks"><p class="muted">Pool block feed not configured yet</p></div></section>
<section class="panel"><h2>Recent performance</h2><div id="summary" class="muted">Waiting for hourly or daily summary</div></section>
<p class="sub">The Windows controller must remain running at home. This site must be shared only using a private tailnet such as Tailscale Serve, never a public web tunnel.</p>
<script>
'use strict';
const el=id=>document.getElementById(id);
const number=(n,d=1)=>typeof n==='number'&&Number.isFinite(n)?n.toFixed(d):'—';
const date=s=>{if(!s)return'unknown';let d=new Date(s);return Number.isNaN(d.getTime())?'unknown':d.toLocaleString()};
function put(id,value){el(id).textContent=value}
function blockCard(b){
 const box=document.createElement('div');box.className='block';
 const top=document.createElement('div');top.className='line';
 const h=document.createElement('strong');h.textContent='DGB Block '+b.height;
 const status=document.createElement('span');status.className='status';
 if(b.chain_status==='on_chain'){status.classList.add('good');status.textContent='On chain · '+(b.confirmations??'?')+' confirmations'}
 else if(b.chain_status==='orphaned'){status.classList.add('bad');status.textContent='Not on best chain'}
 else{status.classList.add('warn');status.textContent='Pool reported · verification pending'}
 top.append(h,status);box.append(top);
 const detail=document.createElement('div');detail.className='blockrow';
 detail.textContent='Pool found: '+date(b.found_at_utc)+' · Pool-reported miner reward: '+number(b.miner_reward_dgb,8)+' DGB';
 box.append(detail);
 const addition=document.createElement('div');addition.className='blockrow';
 addition.textContent='Chain first verified by monitor: '+date(b.on_chain_seen_utc);
 box.append(addition);
 if(/^[a-f0-9]{64}$/.test(b.hash||'')){
  const link=document.createElement('a');link.href='https://digiexplorer.info/block/'+b.hash;
  link.rel='noopener noreferrer';link.target='_blank';link.textContent='View block on DigiExplorer';
  const wrap=document.createElement('div');wrap.className='blockrow';wrap.append(link);box.append(wrap);
 }
 return box;
}
async function update(){
 try{
 const response=await fetch('/api/status',{cache:'no-store'});
 if(!response.ok)throw Error('monitor endpoint unavailable');
 const data=await response.json();
 const obs=data.miner||{},latest=obs.latest||{},health=data.metrics||{};
 const age=latest.checked_at?Date.now()-Date.parse(latest.checked_at):Infinity;
 const alive=Number.isFinite(age)&&age<180000&&!obs.last_error;
 const connected=alive&&latest.active_connected===true;
 el('connection').className='status '+(connected?'good':'warn');
 put('connection',connected?'● Miner connected':alive?'● Mining pool disconnected':'● Readings stale / offline');
 put('hash',number(health.gh/1000,3)+' TH/s');
 put('power',number(health.watts)+' W');
 put('temp',number(health.asic_temp)+' / '+number(health.vr_temp)+' °C');
 put('eff',typeof health.gh==='number'&&health.watts>0?number(health.gh/health.watts,2)+' GH/W':'—');
 put('health','Pool: '+(latest.active_connected?'Connected':'Not confirmed')+' · 1m: '+number(latest.hashrate_1m_gh,1)+' GH/s · Rejected shares: '+(latest.shares_rejected??'—')+' · Active incidents: '+(obs.active_incidents||[]).length);
 let fans=obs.fans?.fan_channels||[];
 put('fan',fans.map(f=>'Fan '+f.channel+': '+(f.measured_rpm??'—')+' RPM / '+(f.commanded_duty_pct??'—')+'% PWM').join(' · '));
 put('updated','Latest miner sample: '+date(latest.checked_at));
 const pool=data.block_watch||{};
 put('poolstat',pool.configured?'Last checked: '+date(pool.last_polled_utc):'Feed not configured');
 let stats=pool.stats||{};
 put('poolMetrics',pool.configured?'Pool estimated hashrate: '+number(stats.hashrate_th,3)+' TH/s · Workers online: '+(stats.workers_online??'—')+' · Total blocks: '+(stats.total_blocks??'—')+(pool.last_error?' · '+pool.last_error:''):'Configure the SoloPool JSON feed from the desktop monitor. Mobile access remains read-only.');
 const blocks=el('blocks');blocks.replaceChildren();
 for(const block of (pool.blocks||[]).slice(0,10)){blocks.append(blockCard(block))}
 if(!(pool.blocks||[]).length){const note=document.createElement('p');note.className='muted';note.textContent='No pool block records received yet';blocks.append(note)}
 const history=obs.summaries||{};
 const day=history.daily?.[0];const hour=history.hourly?.[0];
 const fmt=(name,b)=>b?name+' '+b.period_utc+' · '+b.samples+' readings · '+number(b.metrics?.hashrate_10m_gh?.avg/1000,3)+' TH/s · '+number(b.metrics?.input_power_w?.avg)+' W · '+number(b.metrics?.efficiency_gh_per_w?.avg,2)+' GH/W':'';
 put('summary',[fmt('Day',day),fmt('Hour',hour)].filter(Boolean).join('\n')||'Waiting for data');
 }catch(e){
 el('connection').className='status bad';put('connection','● Controller unreachable');
 }
}
update();setInterval(update,15000);
</script></body></html>"""


class MobileHandler(BaseHTTPRequestHandler):
    status_supplier = staticmethod(lambda: {"metrics":None,"miner":None,"block_watch":None})
    def log_message(self, fmt, *args):
        pass
    def _headers(self, code, content_type, body):
        self.send_response(code)
        for key,value in (
            ("Content-Type",content_type),
            ("Cache-Control","no-store, no-cache, must-revalidate"),
            ("Referrer-Policy","no-referrer"),
            ("X-Content-Type-Options","nosniff"),
            ("X-Frame-Options","DENY"),
            ("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"),
            ("Content-Length",str(len(body)))
        ):
            self.send_header(key,value)
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ("/","/mobile"):
            content=PAGE.encode("utf-8")
            return self._headers(200,"text/html; charset=utf-8",content)
        if path=="/api/status":
            state=self.status_supplier()
            # Supplier builds an allowlisted, read-only snapshot. No control token.
            content=json.dumps(state,allow_nan=False).encode("utf-8")
            return self._headers(200,"application/json; charset=utf-8",content)
        self._headers(404,"text/plain; charset=utf-8",b"Not found")
    def do_POST(self):
        self._headers(405,"application/json; charset=utf-8",b'{"error":"This service is read-only"}')
    do_PUT=do_POST
    do_DELETE=do_POST
    do_PATCH=do_POST
