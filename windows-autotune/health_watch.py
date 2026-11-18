"""Read-only miner health incident detector for NerdQAxe++ AutoTune.

This module does not open sockets, change settings, restart devices or perform
pool failover. The host controller owns polling and persistent event logging.
"""
from collections import deque
from datetime import datetime, timezone
import math
import threading


_RULES = {
    'asic_fault': ('critical', 'ASICs missing or board fault; check power, cooling and miner logs', 2),
    'vr_overtemp': ('critical', 'Voltage regulator is hot; inspect VR airflow and electrical load', 2),
    'asic_overtemp': ('critical', 'ASIC temperature is high; inspect heatsink contact and fan', 2),
    'hash_stalled': ('warning', 'Mining appears stalled; inspect Stratum work and ASIC logs', 3),
    'telemetry_offline': ('warning', 'Miner telemetry unavailable; check network/API and miner logs', 3),
}


class HealthWatch:
    """Debounced read-only incident state machine, separate from autotuning."""

    def __init__(self, asics=4, min_uptime_s=600, min_hash_gh=100,
                 max_asic_temp=65, max_vr_temp=75):
        self.asics = asics
        self.min_uptime_s = min_uptime_s
        self.min_hash_gh = min_hash_gh
        self.max_asic_temp = max_asic_temp
        self.max_vr_temp = max_vr_temp
        self._lock = threading.RLock()
        self._counts = {key: 0 for key in _RULES}
        self._clears = {key: 0 for key in _RULES}
        self._active = {}
        self._history = deque(maxlen=50)
        self._latest = None
        self._last_checked = None
        self._last_seen = None
        self._previous_uptime = None
        self._enabled = False

    def enable(self):
        with self._lock:
            self._enabled = True

    def new_target(self):
        """Reset per-miner state when the operator connects to a different device."""
        with self._lock:
            self._counts = {key: 0 for key in _RULES}
            self._clears = {key: 0 for key in _RULES}
            self._active.clear()
            self._history.clear()
            self._latest = None
            self._last_checked = None
            self._last_seen = None
            self._previous_uptime = None

    def reset(self):
        """Clear in-progress debounce counters after a paused tuning sweep."""
        with self._lock:
            self._counts = {key: 0 for key in _RULES}
            self._clears = {key: 0 for key in _RULES}

    def _transition(self, code, triggered, checked_at):
        severity, advice, required = _RULES[code]
        changed = []
        if triggered:
            self._counts[code] += 1
            self._clears[code] = 0
            if self._counts[code] >= required and code not in self._active:
                incident = dict(at=checked_at, code=code, severity=severity,
                                status='active', message=advice)
                self._active[code] = incident
                self._history.append(incident)
                changed.append(incident)
        else:
            self._counts[code] = 0
            if code in self._active:
                self._clears[code] += 1
                if self._clears[code] >= 2:
                    incident = dict(at=checked_at, code=code, severity='info',
                                    status='cleared', message=f'{code} condition cleared')
                    del self._active[code]
                    self._history.append(incident)
                    changed.append(incident)
                    self._clears[code] = 0
        return changed

    def observe(self, sample, checked_at=None):
        """Observe a sample from autotune.metric(); return incident transitions."""
        at = checked_at or datetime.now(timezone.utc).isoformat(timespec='seconds')
        needed = ('uptime', 'gh1m', 'asics', 'boardError', 'shutdown', 'asic_temp', 'vr_temp')
        if any(k not in sample for k in needed):
            raise ValueError('Missing health telemetry; no decisions made')
        values = (sample['uptime'], sample['gh1m'], sample['asic_temp'], sample['vr_temp'])
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError('Invalid health telemetry; no decisions made')
        with self._lock:
            self._enabled = True
            self._last_checked = at
            self._last_seen = at
            self._latest = {k: sample[k] for k in needed}
            restarted = self._previous_uptime is not None and sample['uptime'] < self._previous_uptime
            self._previous_uptime = sample['uptime']
            if restarted:
                self._counts['hash_stalled'] = 0
                self._clears['hash_stalled'] = 0
            healthy_boot = sample['uptime'] >= self.min_uptime_s
            conditions = {
                'asic_fault': bool(sample['shutdown'] or sample['boardError'] or sample['asics'] != self.asics),
                'vr_overtemp': sample['vr_temp'] >= self.max_vr_temp,
                'asic_overtemp': sample['asic_temp'] >= self.max_asic_temp,
                'hash_stalled': healthy_boot and sample['gh1m'] < self.min_hash_gh,
                'telemetry_offline': False,
            }
            changed = []
            for code, condition in conditions.items():
                changed += self._transition(code, condition, at)
            return changed

    def unavailable(self, checked_at=None):
        """Record inability to poll; never infer a stalled ASIC from network loss."""
        at = checked_at or datetime.now(timezone.utc).isoformat(timespec='seconds')
        with self._lock:
            self._enabled = True
            self._last_checked = at
            self._counts['hash_stalled'] = 0
            return self._transition('telemetry_offline', True, at)

    def snapshot(self):
        with self._lock:
            return dict(enabled=self._enabled, mode='read_only',
                        last_checked=self._last_checked, last_seen=self._last_seen,
                        latest=dict(self._latest) if self._latest else None,
                        active=list(self._active.values()), history=list(self._history))
