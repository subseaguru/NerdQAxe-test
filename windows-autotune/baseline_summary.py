"""Small durable UTC hour/day summaries from already-sanitized miner samples.

No raw Stratum messages, miner JSON, wallets, or private identifiers are
persisted. One atomic JSON state file holds at most 14 days of hourly
buckets, 180 days of daily buckets, two miner fingerprints and <=256 KiB.
Partial buckets remain explicitly partial; missing minutes are not interpolated.
"""
from datetime import datetime, timedelta, timezone
import csv
import hashlib
import json
import math
from pathlib import Path
import threading
from data_retention import _atomic

HOURLY_DAYS = 14
DAILY_DAYS = 180
MAX_TARGETS = 2
MAX_FILE_BYTES = 256 * 1024
METRICS = (
    "hashrate_1m_gh", "hashrate_10m_gh", "input_power_w",
    "asic_temp_c", "vr_temp_c", "efficiency_gh_per_w",
    "fan0_rpm", "fan0_duty_pct", "fan1_rpm", "fan1_duty_pct"
)


def _time(raw):
    if not isinstance(raw, str):
        raise ValueError("Missing timestamp")
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timestamp needs timezone")
    return dt.astimezone(timezone.utc)


def _fingerprint(target):
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Connected miner required")
    return hashlib.sha256(target.strip().lower().encode("utf-8")).hexdigest()[:16]


def _bucket():
    return {
        "samples": 0, "first": None, "last": None, "metrics": {},
        "shares_accepted": 0, "shares_rejected": 0,
        "share_delta_intervals": 0, "connected_samples": 0,
        "incident_samples": 0
    }


def _accumulate(bucket, row, timestamp):
    bucket["samples"] += 1
    bucket["first"] = bucket["first"] or timestamp
    bucket["last"] = timestamp
    for name in METRICS:
        value = row.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if not math.isfinite(value) or value < 0:
            continue
        prior = bucket["metrics"].setdefault(name, [0.0, 0, value, value])
        prior[0] += value
        prior[1] += 1
        prior[2] = min(prior[2], value)
        prior[3] = max(prior[3], value)
    accepted, rejected = row.get("delta_accepted"), row.get("delta_rejected")
    if all(isinstance(n, int) and not isinstance(n, bool) and n >= 0
           for n in (accepted, rejected)):
        bucket["shares_accepted"] += accepted
        bucket["shares_rejected"] += rejected
        bucket["share_delta_intervals"] += 1
    if row.get("active_connected") is True:
        bucket["connected_samples"] += 1
    incident = row.get("incident_count")
    if isinstance(incident, int) and not isinstance(incident, bool) and incident > 0:
        bucket["incident_samples"] += 1


def _public(period, key, bucket):
    values={}
    for name, metric in bucket["metrics"].items():
        if not isinstance(metric, list) or len(metric) != 4 or not metric[1]:
            continue
        values[name] = {
            "avg": round(metric[0] / metric[1], 3),
            "min": round(metric[2], 3),
            "max": round(metric[3], 3),
            "observations": metric[1]
        }
    # Samples are *not* guaranteed to arrive exactly once per minute.
    # Therefore samples/expected is a rough coverage proxy, not uptime.
    expected = 60 if period == "hourly" else 1440
    return {
        "period_utc": key,
        "partial": True,  # still open or discontinuous: never imply completed coverage
        "samples": bucket["samples"],
        "expected_minute_samples": expected,
        "sample_coverage_pct": round(100 * min(1, bucket["samples"] / expected), 1),
        "first_sample_utc": bucket["first"],
        "last_sample_utc": bucket["last"],
        "metrics": values,
        "shares_accepted_delta": bucket["shares_accepted"],
        "shares_rejected_delta": bucket["shares_rejected"],
        "share_delta_intervals": bucket["share_delta_intervals"],
        "connected_samples": bucket["connected_samples"],
        "incident_samples": bucket["incident_samples"],
    }


class BaselineSummaries:
    """Atomic bounded aggregates shared by observer and status endpoint."""

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else None
        self.lock = threading.RLock()
        self._data = {"version": 1, "order": [], "targets": {}}
        self._current = None
        if self.path is not None and self.path.is_file():
            try:
                if self.path.stat().st_size <= MAX_FILE_BYTES:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    if (isinstance(loaded, dict) and loaded.get("version") == 1
                            and isinstance(loaded.get("targets"), dict)
                            and isinstance(loaded.get("order"), list)):
                        self._data = loaded
            except (OSError, ValueError, TypeError):
                # An invalid previous summary cannot stop live miner monitoring.
                pass

    def set_target(self, target):
        ident = _fingerprint(target)
        with self.lock:
            self._current = ident
            targets = self._data["targets"]
            if ident not in targets:
                targets[ident] = {"last_minute": None, "hourly": {}, "daily": {}}
            order = self._data["order"]
            order[:] = [v for v in order if v != ident] + [ident]
            while len(order) > MAX_TARGETS:
                del targets[order.pop(0)]
            self._save()

    def _save(self):
        if not self.path:
            return
        def encode():
            return json.dumps(self._data, separators=(",", ":"), allow_nan=False)
        body = encode()
        while len(body.encode("utf-8")) > MAX_FILE_BYTES:
            # Evict oldest detail before deleting older long-term trends.
            for collection in ("hourly", "daily"):
                choices = [(key, ident) for ident, data in self._data["targets"].items()
                           for key in data.get(collection, {})]
                if choices:
                    key, ident = min(choices)
                    del self._data["targets"][ident][collection][key]
                    break
            else:
                raise ValueError("Summary metadata exceeds storage budget")
            body = encode()
        _atomic(self.path, body)

    def observe(self, row):
        at = _time(row.get("checked_at"))
        timestamp = at.isoformat(timespec="seconds")
        minute = at.strftime("%Y-%m-%dT%H:%MZ")
        hour = at.strftime("%Y-%m-%dT%H:00Z")
        day = at.strftime("%Y-%m-%d")
        with self.lock:
            if not self._current:
                raise ValueError("Miner target not selected")
            state = self._data["targets"][self._current]
            previous = state.get("last_minute")
            # Reject duplicate or out-of-order minute snapshots, including
            # after restart; never double-count shares.
            if previous and minute <= previous:
                return False
            # Work on an isolated copy: failed disk writes cannot leave an
            # in-memory aggregate inconsistent with the committed file.
            backup = json.loads(json.dumps(state))
            try:
                _accumulate(state["hourly"].setdefault(hour, _bucket()), row, timestamp)
                _accumulate(state["daily"].setdefault(day, _bucket()), row, timestamp)
                state["last_minute"] = minute
                cutoff_h = at - timedelta(days=HOURLY_DAYS)
                cutoff_d = at - timedelta(days=DAILY_DAYS)
                state["hourly"] = {
                    key: val for key, val in state["hourly"].items()
                    if key >= cutoff_h.strftime("%Y-%m-%dT%H:00Z")
                }
                state["daily"] = {
                    key: val for key, val in state["daily"].items()
                    if key >= cutoff_d.strftime("%Y-%m-%d")
                }
                for name, maximum in (("hourly", 24 * HOURLY_DAYS),
                                      ("daily", DAILY_DAYS)):
                    collection = state[name]
                    for key in sorted(collection)[:-maximum]:
                        del collection[key]
                self._save()
            except (OSError, ValueError, TypeError):
                self._data["targets"][self._current] = backup
                raise
        return True

    def import_previous_minute_history(self, filename):
        """Seed a brand-new summary using the already retained minute CSV.

        Import only the previous <=64 KiB window and only matching miner
        entries. This is an in-place migration, not a new raw-data archive.
        """
        with self.lock:
            if not self._current:
                return 0
            current=self._data["targets"].get(self._current)
            if not current or current.get("last_minute"):
                return 0
        source=Path(filename)
        if not source.is_file() or source.stat().st_size > 65536:
            return 0
        imported=0
        numeric=set(METRICS)
        integers={"delta_accepted","delta_rejected","incident_count"}
        with source.open("r",encoding="utf-8",newline="") as stream:
            rows=list(csv.DictReader(stream))
        for entry in rows[-60:]:
            if not isinstance(entry,dict) or not entry.get("checked_at"):
                continue
            try:
                if _fingerprint(entry.get("miner")) != self._current:
                    continue
                row={"checked_at":entry["checked_at"]}
                for key in numeric | integers:
                    raw=entry.get(key)
                    if raw in (None,""):
                        continue
                    value=float(raw)
                    if not math.isfinite(value) or value < 0:
                        continue
                    if key in integers:
                        if not value.is_integer():
                            continue
                        row[key]=int(value)
                    else:
                        row[key]=value
                row["active_connected"]=str(entry.get("active_connected","")).lower()=="true"
                if self.observe(row):
                    imported+=1
            except (ValueError,TypeError):
                continue
        return imported

    def public(self):
        with self.lock:
            state = self._data["targets"].get(self._current) if self._current else None
            if not state:
                return {"available": False, "hourly": [], "daily": []}
            return {
                "available": True,
                "timezone": "UTC",
                "limits": {"hourly_days": HOURLY_DAYS, "daily_days": DAILY_DAYS,
                           "file_max_bytes": MAX_FILE_BYTES},
                "hourly": [
                    _public("hourly", key, state["hourly"][key])
                    for key in sorted(state["hourly"], reverse=True)[:24]
                ],
                "daily": [
                    _public("daily", key, state["daily"][key])
                    for key in sorted(state["daily"], reverse=True)[:14]
                ]
            }
