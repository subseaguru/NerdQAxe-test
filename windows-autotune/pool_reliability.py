"""Evidence-based Stratum V1 reliability estimates and debounced incidents.

Uses ONLY credential-free observations made by the controller PC. It does not
authorize, submit shares, inspect payouts, mine, or change any settings.

Design informed by independently reviewed projects:
- AxeForge: open sockets are not evidence of work delivery.
- ESP-Miner: subscribe, authorization, work and share acceptance are separate.
- Miner Control: log state transitions instead of every noisy sample.
- Bitaxe Baller: show both live status and rolling historical evidence.
No code has been copied from those projects.
"""
from collections import deque
import csv
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import statistics

MAX_SAMPLES = 48
MAX_AGE = timedelta(days=14)
MAX_FUTURE = timedelta(minutes=5)
MIN_RANKED_SAMPLES = 6
Z95 = 1.96
FAILED = frozenset({
    "transport_error", "unreachable", "no_subscribe_reply", "rejected", "malformed"
})


def _timestamp(raw):
    if not isinstance(raw, str) or not raw:
        return None
    try:
        date = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if date.tzinfo is None:
            return None
        return date.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _flag(raw):
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in ("true", "1")


def endpoint_key(pool):
    """Old history cannot follow a reused ID to a different server or payout."""
    return (str(pool.get("id", "")),
            str(pool.get("host", "")).strip().lower(),
            str(pool.get("port", "")),
            str(pool.get("coin", "")).upper(),
            str(pool.get("algorithm", "")).upper(),
            str(pool.get("payout", "")).lower(),
            str(pool.get("tls", False)).lower() in ("1", "true"))


def _outcome(row):
    status = str(row.get("stratum_status", "")).strip().lower()
    if status == "subscribed" and _flag(row.get("subscribe_ok")):
        return True
    if status in FAILED and not _flag(row.get("subscribe_ok")):
        return False
    # An unrecognized or inconsistent protocol result is neither success nor
    # pool outage; do not inflate the denominator for a false confidence.
    return None


def _valid_row(row, now):
    t = _timestamp(row.get("checked_at"))
    if t is None or t < now - MAX_AGE or t > now + MAX_FUTURE:
        return False
    return True


def _wilson_lower(successes, trials):
    """Two-sided 95% Wilson score lower bound; not a profit prediction."""
    if trials <= 0:
        return None
    p = successes / trials
    z2 = Z95 * Z95
    denominator = 1 + z2 / trials
    center = p + z2 / (2 * trials)
    half = Z95 * math.sqrt((p * (1 - p) + z2 / (4 * trials)) / trials)
    return max(0.0, (center - half) / denominator)


def assess(rows, now=None):
    """Summarize up to 48 chronological observations for a single endpoint."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    valid = [r for r in rows if _valid_row(r, now)]
    valid.sort(key=lambda r: _timestamp(r["checked_at"]))
    valid = valid[-MAX_SAMPLES:]
    successes = failures = unknowns = 0
    ok_streak = fail_streak = 0
    state = "insufficient"
    timings = []
    for row in valid:
        outcome = _outcome(row)
        if outcome is True:
            successes += 1
            ok_streak += 1
            fail_streak = 0
            try:
                ms = float(row.get("subscribe_ms", ""))
                if math.isfinite(ms) and ms >= 0:
                    timings.append(ms)
            except (TypeError, ValueError):
                pass
            if ok_streak >= 2:
                state = "responsive"
        elif outcome is False:
            failures += 1
            fail_streak += 1
            ok_streak = 0
            if fail_streak >= 3:
                state = "degraded"
        else:
            unknowns += 1
            # Inconclusive observations cannot recover a failed endpoint,
            # or justify a new outage. They interrupt both streaks.
            ok_streak = fail_streak = 0
    decisive = successes + failures
    lower = _wilson_lower(successes, decisive)
    last = valid[-1] if valid else None
    confidence = ("insufficient" if decisive < MIN_RANKED_SAMPLES else
                  "preliminary" if decisive < 18 else "moderate")
    return dict(
        state=state, confidence=confidence, observations=len(valid),
        decisive=decisive, successes=successes, failures=failures,
        inconclusive=unknowns,
        subscription_success_pct=round(100 * successes / decisive, 1) if decisive else None,
        wilson_lower_pct=round(100 * lower, 1) if lower is not None else None,
        median_subscribe_ms=round(statistics.median(timings), 2) if timings else None,
        consecutive_failures=fail_streak, consecutive_successes=ok_streak,
        last_status=str(last.get("stratum_status", "")) if last else None,
        last_checked=str(last.get("checked_at", "")) if last else None,
        last_outcome=(_outcome(last) if last else None),
        eligible=(decisive >= MIN_RANKED_SAMPLES and state == "responsive"
                  and bool(last) and _outcome(last) is True))


class Ledger:
    """Small in-memory window plus an append-only CSV managed by the caller."""

    def __init__(self, path, profiles, now=None):
        self.path = Path(path)
        self.samples = {}
        self.profiles = {}
        self.reset_profiles(profiles, now)

    def reset_profiles(self, profiles, now=None):
        self.profiles = {p["id"]: dict(p) for p in profiles}
        self.samples = {endpoint_key(p): deque(maxlen=MAX_SAMPLES)
                        for p in profiles}
        if not self.path.exists():
            return
        now = now or datetime.now(timezone.utc)
        with self.path.open("r", newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                key = endpoint_key(row)
                if key in self.samples and _valid_row(row, now):
                    self.samples[key].append(row)

    def report(self, profile, now=None):
        return assess(self.samples.get(endpoint_key(profile), ()), now)

    def record(self, profile, row, now=None):
        """Return a status-transition event, if enough evidence now exists."""
        key = endpoint_key(profile)
        # Never attribute a response for a different host/port/profile to this
        # endpoint. This also prevents silently recycling a profile ID.
        if key not in self.samples or endpoint_key(row) != key:
            return None
        now = now or datetime.now(timezone.utc)
        prior = self.report(profile, now)
        if not _valid_row(row, now):
            return None
        self.samples[key].append(dict(row))
        current = self.report(profile, now)
        if current["state"] == "degraded" and prior["state"] != "degraded":
            return dict(kind="degraded", profile_id=profile["id"],
                        name=profile["name"], observations=current["observations"],
                        consecutive_failures=current["consecutive_failures"])
        if prior["state"] == "degraded" and current["state"] == "responsive":
            return dict(kind="recovered", profile_id=profile["id"],
                        name=profile["name"], observations=current["observations"],
                        consecutive_successes=current["consecutive_successes"])
        return None


def compare(profiles, ledger, now=None):
    """Observed Stratum-subscription comparison, grouped by compatible pools.

    Never describes a 'best pool', profit, luck, miner-side service or payout.
    """
    groups = {}
    for profile in profiles:
        if not profile.get("enabled", True):
            continue
        rating = ledger.report(profile, now)
        if not rating["eligible"]:
            continue
        key = (profile["coin"], profile["algorithm"], profile["payout"],
               bool(profile["tls"]))
        groups.setdefault(key, []).append((profile, rating))
    output = []
    for key, rows in sorted(groups.items()):
        # Higher conservative subscription success bound dominates; only
        # break equal-confidence ties with latency measured from controller PC.
        rows.sort(key=lambda x: (-x[1]["wilson_lower_pct"],
                                 x[1]["median_subscribe_ms"] if x[1]["median_subscribe_ms"] is not None else float("inf")))
        best, rating = rows[0]
        output.append(dict(
            coin=key[0], algorithm=key[1], payout=key[2], tls=key[3],
            observed_leader=dict(id=best["id"], name=best["name"],
                                 samples=rating["decisive"],
                                 success_pct=rating["subscription_success_pct"],
                                 lower_bound_pct=rating["wilson_lower_pct"],
                                 median_subscribe_ms=rating["median_subscribe_ms"]),
            qualifying_endpoints=len(rows),
            caveat="Observed Stratum V1 subscription consistency from this Windows PC only; not a profitability, payout or miner-side health recommendation"))
    return output
