"""Strict, loss-aware local diagnostic retention.

Keep just enough *selected metrics* for baselines and incident evidence. No
raw miner HTTP JSON, source log text, wallet, or Stratum packet captures are
written by this module. Existing CSV/JSONL files are compacted in place on the
next write. Rotation is atomic (same-filesystem os.replace).

The caps apply to each file independently; an explicit total budget is
enforced indirectly by the limited set of known output filenames. Reports
from past exports are outside this process and cannot be deleted here.
"""
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import threading

LOCK=threading.RLock()
MAX_CSV_BYTES=65536
MAX_JSONL_BYTES=24576
EVENT_LIMIT=150


def _atomic(path, text):
    """Never truncate the old file until the smaller replacement is complete."""
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd, name=tempfile.mkstemp(prefix="."+path.name+".", suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="") as writer:
            writer.write(text)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _time(raw):
    if not isinstance(raw,str):
        return None
    try:
        val=datetime.fromisoformat(raw.replace("Z","+00:00"))
        return val.astimezone(timezone.utc) if val.tzinfo is not None else None
    except (ValueError,OverflowError):
        return None


def append_csv(path, fields, row, *, limit=128, max_age_days=14,
               identity=("id","host","port","payout","tls","algorithm","coin"),
               max_bytes=MAX_CSV_BYTES, now=None):
    """Append ONE allowlisted metric row, then evict old/raw detail records.

    This favors newest rows globally but never allows a single endpoint to
    exceed 'limit' rows. A corrupt/foreign CSV header is discarded rather than
    mixing schemas; callers should use this only for their own diagnostic CSV.
    """
    path=Path(path)
    now=now or datetime.now(timezone.utc)
    fields=tuple(fields)
    if not fields or len(fields)!=len(set(fields)):
        raise ValueError("Invalid CSV schema")
    clean={key:row.get(key,"") for key in fields}
    with LOCK:
        old=[]
        if path.exists():
            try:
                # File can be larger from a previous version; only process
                # bounded tail when upgrading old unbounded history.
                with path.open("rb") as file:
                    file.seek(0,os.SEEK_END)
                    size=file.tell()
                    file.seek(max(0,size-8*max_bytes))
                    if size>8*max_bytes:
                        file.readline()  # discard torn first tail line
                    tail=file.read().decode("utf-8",errors="replace")
                if size>8*max_bytes:
                    old_reader=csv.DictReader(io.StringIO(tail),fieldnames=fields)
                    old=[dict(x) for x in old_reader if x]
                else:
                    old_reader=csv.DictReader(io.StringIO(tail))
                    previous_fields=tuple(old_reader.fieldnames or ())
                    # Additive schema upgrades must preserve the prior baseline,
                    # leaving the newly introduced metric columns empty.
                    if previous_fields==fields or (
                        set(previous_fields).issubset(fields) and
                        ("checked_at" in previous_fields or "timestamp" in previous_fields)
                    ):
                        old=[{k:x.get(k,"") for k in fields} for x in old_reader if x]
            except (OSError,csv.Error,UnicodeError):
                old=[]
        old.append(clean)
        cutoff=now-timedelta(days=max_age_days)
        per_key=defaultdict(lambda:deque(maxlen=limit))
        for item in old:
            at=_time(item.get("checked_at") or item.get("at"))
            if at is not None and (at<cutoff or at>now+timedelta(minutes=5)):
                continue
            key=tuple(str(item.get(f,"")) for f in identity if f in fields)
            per_key[key].append(item)
        # Retain chronological order across keys after per-endpoint cap.
        retained=[x for rows in per_key.values() for x in rows]
        retained.sort(key=lambda x:str(x.get("checked_at") or x.get("at") or ""))
        # Byte limit also caps total across all endpoints.
        while True:
            mem=io.StringIO(newline="")
            writer=csv.DictWriter(mem,fieldnames=fields,extrasaction="ignore")
            writer.writeheader()
            writer.writerows(retained)
            content=mem.getvalue()
            if len(content.encode("utf-8"))<=max_bytes or not retained:
                _atomic(path,content)
                break
            retained.pop(0)
    return len(retained)


def append_event(path, item, *, limit=EVENT_LIMIT, max_bytes=MAX_JSONL_BYTES):
    """Compact recent JSONL events on every write; never accumulate raw text."""
    path=Path(path)
    if not isinstance(item,dict):
        raise ValueError("Expected event dict")
    clean={}
    for key in ("at","level","message"):
        value=item.get(key,"")
        clean[key]=str(value)[:400 if key=="message" else 80]
    with LOCK:
        rows=deque(maxlen=limit)
        if path.exists():
            try:
                with path.open("rb") as file:
                    file.seek(0,os.SEEK_END)
                    size=file.tell()
                    file.seek(max(0,size-8*max_bytes))
                    if size>8*max_bytes:file.readline()
                    for line in file:
                        try:
                            old=json.loads(line)
                            if isinstance(old,dict):
                                rows.append({k:str(old.get(k,""))[:400 if k=="message" else 80]
                                             for k in clean})
                        except (json.JSONDecodeError,UnicodeError):
                            pass
            except OSError:
                pass
        rows.append(clean)
        while True:
            body="".join(json.dumps(row,separators=(",",":"))+"\n" for row in rows)
            if len(body.encode("utf-8"))<=max_bytes or not rows:
                _atomic(path,body)
                break
            rows.popleft()
    return len(rows)
