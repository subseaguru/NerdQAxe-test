"""Bounded, credential-free Stratum V1 observer.

Only mining.subscribe is sent. No mining.authorize, submit, pool switching,
wallet operations, or commands to a miner. Results reflect this PC's network
path, not the ASIC's accepted-share performance or any payout advantage.

Design references (independently implemented):
- AxeForge pools.cpp: distinguish no-new-work from an open socket
- bitaxeorg/ESP-Miner stratum_v1_client.c: distinguish subscribe / authorize / job
- Bitaxe Baller & Miner Control: history, status and incident transitions
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import socket
import ssl
import time

MAX_LINE_BYTES = 65536
MAX_MESSAGES = 64
PROBE_AGENT = "NerdQAxe-test/StratumObserver-0.1"


def _error(message):
    """Avoid injecting unbounded multi-line remote strings into logs or UI."""
    return str(message).replace("\n", " ").replace("\r", " ")[:160]


def _subscribe_result_valid(value):
    """Stratum V1 subscribe result: [subscriptions, extranonce1, extranonce2_size]."""
    return (isinstance(value, list) and len(value) >= 3 and
            isinstance(value[0], list) and isinstance(value[1], str) and
            isinstance(value[2], int) and not isinstance(value[2], bool) and
            1 <= value[2] <= 32 and len(value[1]) <= 128)


def observe(pool, timeout=3.0, observe_seconds=1.0):
    """Try one TLS/plain Stratum V1 subscription from the Windows PC.

    A passive subscription is intentionally incomplete: some pools require
    authorization before sending work, so absent mining.notify is UNKNOWN,
    never proof that a miner is idle. A responsive endpoint is not evidence of
    profit, payment reliability, or successful authorization.
    """
    if not (0 < timeout <= 10 and 0 <= observe_seconds <= 10):
        raise ValueError("Stratum limits must be timeout (0,10] and observation [0,10]")
    host, port = pool["host"], int(pool["port"])
    started = time.monotonic()
    result = dict(
        stratum_version="v1", subscribe_ok=False, stratum_status="inconclusive",
        stratum_error="", connect_ms=None, tls_ms=None, subscribe_ms=None,
        jobs_seen=0, first_job_ms=None, work_observation="not_proven",
        authorization="not_attempted", shares_submitted=0,
        checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    sock = None
    try:
        # connect_ms measures TCP completion, not DNS-only RTT.
        sock = socket.create_connection((host, port), timeout=timeout)
        result["connect_ms"] = round((time.monotonic()-started)*1000, 2)
        if bool(pool.get("tls", False)):
            tls_begin = time.monotonic()
            ctx = ssl.create_default_context()  # CA validation + hostname checking
            sock = ctx.wrap_socket(sock, server_hostname=host)
            result["tls_ms"] = round((time.monotonic()-tls_begin)*1000, 2)
        with closing(sock):
            sent_at = time.monotonic()
            payload = json.dumps({
                "id": 1, "method": "mining.subscribe", "params": [PROBE_AGENT]
            }, separators=(",", ":")).encode("ascii") + b"\n"
            sock.sendall(payload)
            deadline = sent_at + timeout
            observation_end = None
            pending = b""
            received = 0
            while received < MAX_MESSAGES:
                now = time.monotonic()
                end = observation_end if observation_end is not None else deadline
                if now >= end:
                    break
                sock.settimeout(max(.001, end-now))
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                pending += chunk
                if len(pending) > MAX_LINE_BYTES and b"\n" not in pending:
                    result["stratum_error"] = "Protocol line exceeds size limit"
                    result["stratum_status"] = "malformed"
                    return result
                while b"\n" in pending and received < MAX_MESSAGES:
                    line, pending = pending.split(b"\n", 1)
                    if len(line) > MAX_LINE_BYTES:
                        result["stratum_error"] = "Protocol line exceeds size limit"
                        result["stratum_status"] = "malformed"
                        return result
                    if not line.strip():
                        continue
                    received += 1
                    try:
                        message = json.loads(line.decode("utf-8"))
                    except (UnicodeError, ValueError):
                        result["stratum_error"] = "Malformed JSON in Stratum response"
                        result["stratum_status"] = "malformed"
                        return result
                    if not isinstance(message, dict):
                        continue
                    if message.get("id") == 1:
                        if message.get("error") not in (None, False):
                            result["stratum_status"] = "rejected"
                            result["stratum_error"] = "Pool rejected mining.subscribe"
                            return result
                        if not _subscribe_result_valid(message.get("result")):
                            result["stratum_status"] = "inconclusive"
                            result["stratum_error"] = "Unrecognized subscribe reply"
                            return result
                        result["subscribe_ok"] = True
                        result["subscribe_ms"] = round((time.monotonic()-sent_at)*1000, 2)
                        result["stratum_status"] = "subscribed"
                        if observation_end is None:
                            observation_end = time.monotonic() + observe_seconds
                    elif message.get("method") == "mining.notify":
                        result["jobs_seen"] += 1
                        if result["first_job_ms"] is None:
                            result["first_job_ms"] = round((time.monotonic()-sent_at)*1000, 2)
                if len(pending) > MAX_LINE_BYTES:
                    result["stratum_error"] = "Protocol line exceeds size limit"
                    result["stratum_status"] = "malformed"
                    return result
            if result["subscribe_ok"]:
                result["work_observation"] = (
                    "notify_seen_without_authorization" if result["jobs_seen"] else
                    "not_proven_auth_not_attempted")
            elif not result["stratum_error"]:
                result["stratum_status"] = "no_subscribe_reply"
                result["stratum_error"] = "No valid Stratum subscribe reply received"
    except (OSError, ssl.SSLError) as exc:
        result["stratum_status"] = "transport_error"
        result["stratum_error"] = _error(type(exc).__name__ + ": " + str(exc))
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    return result
