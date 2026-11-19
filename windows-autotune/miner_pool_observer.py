"""Read-only miner-side Stratum/share correlation for NerdOS v1.1.2.

Source contract (pinned NerdOS 3f738849):
  /api/v2/dashboard: system.uptime/shutdown/boardError,
  performance.hashRate1m/sharesAccepted/sharesRejected,
  stratum.pools[{active,connected,host,port,...}], stratum.usingFallback.

In fallback mode sharesAccepted/rejected on the pool row are SHARED
session counters (stratum_manager_fallback.cpp); in dual mode more than one
pool mines. Therefore this module uses GLOBAL performance counters and NEVER
attributes them to a particular pool across switches, resets, or dual mode.

All output is redacted by construction: pool usernames, wallet addresses and
credentials from the raw dashboard are deliberately never copied or logged.
"""
from collections import deque
from datetime import datetime, timezone
import csv
import math
from pathlib import Path
import threading
import time
from fan_health import FanHealth
from data_retention import append_csv as save_bounded_sample
from baseline_summary import BaselineSummaries

COLUMNS = (
    "checked_at", "miner", "uptime_s", "shutdown", "board_error",
    "hashrate_1m_gh", "hashrate_10m_gh", "input_power_w",
    "asic_temp_c", "vr_temp_c", "efficiency_gh_per_w",
    "fan0_duty_pct", "fan0_rpm", "fan1_duty_pct", "fan1_rpm",
    "shares_accepted", "shares_rejected",
    "delta_accepted", "delta_rejected", "share_attribution",
    "active_pool", "active_port", "active_connected", "active_pool_count",
    "pool_probe_status", "pool_probe_age_s", "evidence", "incident_count"
)


def _number(value, field, *, integer=False):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError(f"Invalid {field}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid {field}")
    if integer and (not isinstance(value, int) or isinstance(value, bool)):
        raise ValueError(f"Invalid integer {field}")
    return int(value) if integer else float(value)


def _bool(value, field):
    if not isinstance(value, bool):
        raise ValueError(f"Missing or invalid {field}")
    return value


def _optional_number(obj, key, field):
    """Optional only when unavailable, not when malformed or non-finite."""
    if not isinstance(obj, dict) or key not in obj:
        return None
    return _number(obj[key], field)


def _host(raw):
    if not isinstance(raw, str):
        return ""
    raw=raw.strip().lower().rstrip(".")
    if not raw or len(raw)>253 or any(c in raw for c in "/@ \t\r\n"):
        return ""
    return raw


def decode(dashboard):
    """Strictly select harmless telemetry fields; discard pool 'user'."""
    if not isinstance(dashboard, dict):
        raise ValueError("Dashboard response must be an object")
    system = dashboard.get("system")
    perf = dashboard.get("performance")
    stratum = dashboard.get("stratum")
    if not all(isinstance(x, dict) for x in (system, perf, stratum)):
        raise ValueError("NerdOS dashboard missing system/performance/stratum")
    pools_raw=stratum.get("pools")
    if not isinstance(pools_raw, list) or not 1 <= len(pools_raw) <= 2:
        raise ValueError("Unsupported/missing pool-state telemetry")
    pools=[]
    for i, raw in enumerate(pools_raw):
        if not isinstance(raw,dict):
            raise ValueError("Invalid miner-side pool state")
        host=_host(raw.get("host"))
        port=_number(raw.get("port"),"stratum.pool.port",integer=True)
        if not host or not 1<=port<=65535:
            raise ValueError("Missing usable host/port in pool telemetry")
        pools.append(dict(index=i,host=host,port=port,
                          active=_bool(raw.get("active"),"stratum.pool.active"),
                          connected=_bool(raw.get("connected"),"stratum.pool.connected")))
    return dict(
        uptime_s=_number(system.get("uptime"),"system.uptime"),
        shutdown=_bool(system.get("shutdown"),"system.shutdown"),
        board_error=_number(system.get("boardError"),"system.boardError",integer=True),
        hashrate_1m_gh=_number(perf.get("hashRate1m"),"performance.hashRate1m"),
        hashrate_10m_gh=_optional_number(perf,"hashRate10m","performance.hashRate10m"),
        input_power_w=_optional_number(dashboard.get("power"),"watts","power.watts"),
        asic_temp_c=_optional_number(dashboard.get("thermal"),"asicTemp","thermal.asicTemp"),
        vr_temp_c=_optional_number(dashboard.get("thermal"),"vrTemp","thermal.vrTemp"),
        shares_accepted=_number(perf.get("sharesAccepted"),"performance.sharesAccepted",integer=True),
        shares_rejected=_number(perf.get("sharesRejected"),"performance.sharesRejected",integer=True),
        pools=pools)


def _timestamp(value):
    if not isinstance(value,str) or not value:
        return None
    try:
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo is not None else None
    except ValueError:
        return None


def _pool_probe(pool, health, now):
    """Find a *matching endpoint*, never infer sameness from similar names."""
    if not isinstance(health,dict):
        return dict(status="not_observed",age_s=None)
    results=health.get("results") or []
    for row in results:
        if not isinstance(row,dict):
            continue
        if (_host(row.get("host"))!=pool["host"] or
            str(row.get("port"))!=str(pool["port"])):
            continue
        when=_timestamp(row.get("checked_at"))
        if when is None:
            continue
        age=(now-when).total_seconds()
        if age < -300 or age > 8*3600:
            continue
        # Stratum subscription is informational only. Some pools do not
        # send jobs until authorized; this PC isn't the miner's network path.
        return dict(status=str(row.get("stratum_status") or "unknown")[:40],
                    age_s=int(max(0,age)))
    return dict(status="not_observed",age_s=None)


class Correlator:
    """Thread-safe state machine; caller supplies GET data and pool observations."""

    def __init__(self, path=None, event=None):
        self.path=Path(path) if path is not None else None
        self.event=event or (lambda level,message: None)
        self.lock=threading.RLock()
        self.target=None
        self.last=None
        self.last_checked=None
        self.last_error=None
        self.samples=deque(maxlen=60)
        self.fails={"disconnected":0,"hash_stalled":0,"reject_spike":0,"telemetry_offline":0}
        self.clears={code:0 for code in self.fails}
        self.active=set()
        self._busy=False
        self.stop=threading.Event()
        self.fans=FanHealth()
        rollup_path=self.path.with_name('baseline_rollups.json') if self.path else None
        self.summaries=BaselineSummaries(rollup_path)
        self.summary_error=None

    def set_target(self, target):
        """Changing miners must discard all previous baselines and incidents."""
        if not isinstance(target,str) or not target.strip():
            raise ValueError("Target must be a nonempty local miner address")
        with self.lock:
            self.target=target.strip()
            self.last=None
            self.last_checked=None
            self.last_error=None
            self.samples.clear()
            self.fails={key:0 for key in self.fails}
            self.clears={key:0 for key in self.clears}
            self.active.clear()
            self.fans.reset()
            try:
                self.summaries.set_target(self.target)
                if self.path and self.path.is_file():
                    self.summaries.import_previous_minute_history(self.path)
                self.summary_error=None
            except (OSError,ValueError,TypeError):
                self.summary_error='Hourly/daily summary storage unavailable'

    def snapshot(self):
        with self.lock:
            return dict(target=self.target,last_checked=self.last_checked,
                        last_error=self.last_error,busy=self._busy,
                        latest=dict(self.samples[-1]) if self.samples else None,
                        history=list(self.samples)[-20:],
                        active_incidents=sorted(self.active),
                        fans=self.fans.public(),
                        summaries=self.summaries.public(),
                        summary_error=self.summary_error,
                        mode="read_only",safe_to_switch=False)

    def _transitions(self, conditions):
        actions=[]
        for code, triggered in conditions.items():
            if triggered is None:
                self.fails[code]=0
                self.clears[code]=0
                continue
            if triggered:
                self.fails[code]+=1
                self.clears[code]=0
                needed=2 if code=="reject_spike" else 3
                if self.fails[code]>=needed and code not in self.active:
                    self.active.add(code)
                    actions.append(("warning",f"Miner-side advisory: {code} confirmed across repeated samples. Diagnosis required; no pool switching."))
            else:
                self.fails[code]=0
                if code in self.active:
                    self.clears[code]+=1
                    if self.clears[code]>=2:
                        self.active.remove(code)
                        self.clears[code]=0
                        actions.append(("info",f"Miner-side advisory cleared: {code}."))
        return actions

    def observe(self, dashboard, pool_health=None, now=None, target=None):
        now=now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("Timestamp must be timezone-aware")
        m=decode(dashboard)
        with self.lock:
            if target is not None and target!=self.target:
                return None
            if self.target is None:
                raise ValueError("Connect a miner before collecting observations")
            previous=self.last
            # If firmware restarted, counters are no longer comparable.
            restarted=bool(previous and m["uptime_s"] < previous["uptime_s"])
            if restarted:
                previous=None
                self.fails={"disconnected":0,"hash_stalled":0,"reject_spike":0,"telemetry_offline":0}
                self.clears={key:0 for key in self.fails}
                self.active.clear()
            active=[p for p in m["pools"] if p["active"]]
            connected=[p for p in active if p["connected"]]
            active_key=tuple(sorted((p["host"],p["port"]) for p in active))
            prior_key=tuple(sorted((p["host"],p["port"]) for p in previous["pools"] if p["active"])) if previous else None
            prior_connected=bool(previous and len([p for p in previous["pools"]
                              if p["active"] and p["connected"]])==1)
            interval_ok=bool(previous and m["uptime_s"] > previous["uptime_s"]
                             and m["uptime_s"]-previous["uptime_s"]<=300
                             and prior_key==active_key and len(active)==1 and
                             len(connected)==1 and prior_connected
                             and not m["shutdown"] and not previous["shutdown"])
            accepted=rejected=None
            attribution="unavailable"
            if interval_ok:
                a=m["shares_accepted"]-previous["shares_accepted"]
                r=m["shares_rejected"]-previous["shares_rejected"]
                if a>=0 and r>=0:
                    accepted,rejected=a,r
                    attribution="active_endpoint_unchanged;global_counters_not_pool_attributed"
                else:
                    attribution="counter_reset_or_wrap"
            elif len(active)>1:
                attribution="dual_pool;no_per_pool_attribution"
            elif previous and prior_key!=active_key:
                attribution="pool_changed;delta_discarded"
            elif restarted:
                attribution="device_reboot;delta_discarded"

            probe=_pool_probe(active[0],pool_health,now) if len(active)==1 else dict(status="not_observed",age_s=None)
            conditions={
                "disconnected":(len(connected)==0 if m["uptime_s"]>=600 and not m["shutdown"] and not m["board_error"] else None),
                "hash_stalled":(m["hashrate_1m_gh"] < 100 if m["uptime_s"]>=600 and connected and not m["shutdown"] and not m["board_error"] else None),
                "reject_spike": ((rejected>=3 and rejected/(accepted+rejected)>=.3)
                                 if accepted is not None and rejected is not None and accepted+rejected>=5 else None),
                "telemetry_offline":False,
            }
            actions=self._transitions(conditions)
            actions+=self.fans.observe(dashboard)
            fan_channels={row["channel"]:row for row in self.fans.public()["fan_channels"]}
            h10=m["hashrate_10m_gh"]
            watts=m["input_power_w"]
            gh_per_w=round(h10/watts,3) if h10 is not None and watts and h10>0 else None
            evidence=(
                "miner_shutdown" if m["shutdown"] else
                "board_fault" if m["board_error"] else
                "miner_disconnected_pc_stratum_responds"
                    if len(connected)==0 and probe["status"]=="subscribed" else
                "miner_disconnected_pool_probe_unknown" if len(connected)==0 else
                "connected_hashrate_low" if m["hashrate_1m_gh"]<100 else
                "miner_connected_hashing;share_quality_not_proven")
            item=dict(
                checked_at=now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                miner=self.target,uptime_s=m["uptime_s"],
                shutdown=m["shutdown"],board_error=m["board_error"],
                hashrate_1m_gh=m["hashrate_1m_gh"],
                hashrate_10m_gh=h10,input_power_w=watts,
                asic_temp_c=m["asic_temp_c"],vr_temp_c=m["vr_temp_c"],
                efficiency_gh_per_w=gh_per_w,
                fan0_duty_pct=fan_channels.get(0,{}).get("commanded_duty_pct"),
                fan0_rpm=fan_channels.get(0,{}).get("measured_rpm"),
                fan1_duty_pct=fan_channels.get(1,{}).get("commanded_duty_pct"),
                fan1_rpm=fan_channels.get(1,{}).get("measured_rpm"),
                shares_accepted=m["shares_accepted"],shares_rejected=m["shares_rejected"],
                delta_accepted=accepted,delta_rejected=rejected,share_attribution=attribution,
                active_pool=active[0]["host"] if len(active)==1 else "multiple_or_none",
                active_port=active[0]["port"] if len(active)==1 else None,
                active_connected=bool(connected),
                active_pool_count=len(active),pool_probe_status=probe["status"],
                pool_probe_age_s=probe["age_s"],evidence=evidence,
                incident_count=len(self.active))
            self.last=m
            self.last_checked=item["checked_at"]
            self.last_error=None
            self.samples.append(item)
            if self.path:
                self.path.parent.mkdir(parents=True,exist_ok=True)
                save_bounded_sample(self.path,COLUMNS,item,limit=60,
                                    identity=("miner",),max_age_days=2)
            try:
                self.summaries.observe(item)
                self.summary_error=None
            except (OSError,ValueError,TypeError):
                # Local rollup I/O trouble does not mean the ASIC/pool is offline.
                self.summary_error='Hourly/daily summary storage unavailable'
        for level,message in actions:
            self.event(level,message)
        return item

    def unavailable(self, *, target=None):
        """A failed GET is not a pool outage or evidence of stalled hashing."""
        with self.lock:
            if target is not None and target!=self.target:
                return None
            self.last_error="Miner dashboard telemetry unavailable"
            self.last_checked=datetime.now(timezone.utc).isoformat(timespec="seconds")
            actions=self._transitions(dict(
                disconnected=None,hash_stalled=None,reject_spike=None,
                telemetry_offline=True))
        for level,message in actions:
            self.event(level,message)
        return self.last_error

    def poll(self, fetch, health=None, is_tuning=lambda:False, on_sample=None):
        with self.lock:
            if not self.target or self._busy or is_tuning():
                return False
            self._busy=True
            target=self.target
        try:
            try:
                data=fetch()
                if is_tuning():return False
                try:
                    pc_health=health() if callable(health) else health
                except Exception:
                    # Windows-side observer failure is NOT miner telemetry loss.
                    # Continue using only the authenticated miner dashboard.
                    pc_health=None
                observed=self.observe(data,pc_health,target=target)
                if observed is not None and callable(on_sample):
                    # A failure to update UI tiles is NOT a miner/pool outage.
                    try:
                        on_sample(data)
                    except Exception:
                        pass
            except Exception:
                # Restrict errors to a generic status to avoid untrusted
                # miner response strings or credentials leaking into events.
                self.unavailable(target=target)
            return True
        finally:
            with self.lock:
                self._busy=False

    def run(self, fetch, health=None, is_tuning=lambda:False, period=60,
            on_sample=None):
        if not 30<=period<=3600:
            raise ValueError("Minimum periodic sampling interval is 30 seconds")
        while not self.stop.wait(period):
            self.poll(fetch,health,is_tuning,on_sample=on_sample)
