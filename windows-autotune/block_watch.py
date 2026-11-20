"""Read-only, bounded SoloPool.org DGB block tracking for a private phone view.

Configuration is local-only and is NOT included in diagnostics or the mobile
JSON response. The remote JSON may contain a public block hash, but never a
wallet address, worker ID, credentials, raw pool responses or configured URL.

Pool reports are not independent blockchain confirmation. Only exact hash +
height + explicitly true in_best_chain from an independent explorer warrant
the label 'on_chain'. A block reward is a coinbase assignment, NOT a pool balance.
"""
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPHandler, HTTPSHandler
from urllib.error import URLError, HTTPError
from data_retention import _atomic

SOURCE_HOST = "dgb-sha.solopool.org"
EXPLORER_HOST = "digiexplorer.info"
MAX_API_BYTES = 256 * 1024
MAX_HISTORY_BYTES = 64 * 1024
MAX_BLOCKS = 48
POLL_SECONDS = 180
HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _nonnegative(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _int(value):
    number = _nonnegative(value)
    if number is None or not float(number).is_integer():
        return None
    return int(number)


def _th(value):
    number = _nonnegative(value)
    return round(number / 1e12, 3) if number is not None else None


def _dgb(value):
    number = _int(value)
    return round(number / 1e8, 8) if number is not None else None


def source_url(value):
    """HTTPS and a single fixed public DGB pool host; refuse private SSRF."""
    if not isinstance(value, str) or not 15 <= len(value) <= 450:
        raise ValueError("Enter the pool's HTTPS JSON API URL")
    parsed = urlsplit(value.strip())
    if (parsed.scheme != "https" or parsed.hostname != SOURCE_HOST or
            parsed.username or parsed.password or parsed.fragment or
            parsed.port not in (None, 443) or not parsed.path.startswith("/api/")):
        raise ValueError("Only HTTPS DGB SoloPool JSON API URLs are allowed")
    if any(x in value for x in ("\r", "\n", "\t", "\\")):
        raise ValueError("Invalid API URL")
    return value.strip()


def _get_json(url, *, max_bytes=MAX_API_BYTES):
    """HTTPS GET only. No redirect to a different host/private network."""
    expected=urlsplit(url).hostname
    from urllib.request import HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener=build_opener(HTTPSHandler(),NoRedirect())
    with opener.open(Request(url, headers={"Accept":"application/json",
                                          "User-Agent":"NerdQAxeMonitor/1.0"},
                             method="GET"),timeout=6) as response:
        if urlsplit(response.geturl()).hostname != expected:
            raise ValueError("Redirect to a different host refused")
        length=response.headers.get("Content-Length")
        if length and int(length)>max_bytes:
            raise ValueError("Response too large")
        raw=response.read(max_bytes+1)
        if len(raw)>max_bytes:
            raise ValueError("Response too large")
        return json.loads(raw.decode("utf-8"))


def parse_pool(value):
    """Allowlist public fields from SoloPool's miner JSON response."""
    if not isinstance(value,dict) or not isinstance(value.get("blocks"),list):
        raise ValueError("Expected SoloPool miner JSON containing blocks[]")
    blocks=[]
    for raw in value["blocks"][:MAX_BLOCKS]:
        if not isinstance(raw,dict):
            continue
        hash_value=raw.get("hash")
        height=_int(raw.get("height"))
        if not isinstance(hash_value,str) or not HEX64.fullmatch(hash_value) or not height:
            continue
        timestamp=_int(raw.get("timestamp"))
        blocks.append({
            "hash":hash_value.lower(),
            "height":height,
            "found_at_utc":dt.datetime.fromtimestamp(timestamp,dt.timezone.utc).isoformat(timespec="seconds") if timestamp and timestamp<4102444800 else None,
            "miner_reward_dgb":_dgb(raw.get("minerReward")),
            "block_reward_dgb":_dgb(raw.get("blockReward")),
            "pool_state_raw":_int(raw.get("state"))
        })
    return ({
        "hashrate_th":_th(value.get("hashrate")),
        "average_hashrate_th":_th(value.get("averageHashrate")),
        "workers_online":_int(value.get("onlineWorkers")),
        "workers_offline":_int(value.get("offlineWorkers")),
        "valid_shares":sum(_int(w.get("validShares")) or 0 for w in value.get("workers",{}).values() if isinstance(w,dict))
                       if isinstance(value.get("workers"),dict) else None,
        "invalid_shares":sum(_int(w.get("invalidShares")) or 0 for w in value.get("workers",{}).values() if isinstance(w,dict))
                       if isinstance(value.get("workers"),dict) else None,
        "stale_shares":sum(_int(w.get("staleShares")) or 0 for w in value.get("workers",{}).values() if isinstance(w,dict))
                       if isinstance(value.get("workers"),dict) else None,
        "total_blocks":_int(value.get("totalBlocks")),
        "last_share_epoch":_int(value.get("lastShare"))
    },blocks)


def verify_on_chain(hash_value, height, fetch=_get_json):
    """Verify *main-chain membership* using independent DigiExplorer API.

    A block fetch alone, without explicit best-chain status, is NOT proof
    of main-chain membership, because explorers can index orphaned blocks.
    """
    if not isinstance(hash_value,str) or not HEX64.fullmatch(hash_value) or not isinstance(height,int) or height<1:
        raise ValueError("Invalid candidate block")
    base="https://"+EXPLORER_HOST+"/api"
    block=fetch(base+"/block/"+hash_value)
    if not isinstance(block,dict) or not isinstance(block.get("height"),int):
        return {"status":"unverified","confirmations":None}
    if str(block.get("id") or block.get("hash") or "").lower()!=hash_value.lower() or block["height"]!=height:
        return {"status":"unverified","confirmations":None}
    status=fetch(base+"/block/"+hash_value+"/status")
    if not isinstance(status,dict) or not isinstance(status.get("in_best_chain"),bool):
        return {"status":"unverified","confirmations":None}
    if not status["in_best_chain"]:
        return {"status":"orphaned","confirmations":0}
    tip=fetch(base+"/blocks/tip/height")
    # Some explorer gateways return plain text. Numeric JSON also valid.
    if isinstance(tip,dict):
        tip=tip.get("height")
    tip=_int(tip)
    confirmations=tip-height+1 if tip is not None and tip>=height else None
    return {"status":"on_chain","confirmations":confirmations}


class BlockWatch:
    def __init__(self, directory, fetch=_get_json, verifier=verify_on_chain,
                 event=lambda *_:None):
        self.directory=Path(directory)
        self.config_path=self.directory/"blockwatch_config.json"
        self.data_path=self.directory/"blockwatch_history.json"
        self.lock=threading.RLock()
        self.stop=threading.Event()
        self.kick=threading.Event()
        self.fetch=fetch
        self.verifier=verifier
        self.event=event
        self.source_id=None
        self.url=None
        self.history=[]
        self.last_stats=None
        self.last_polled=None
        self.last_error=None
        self.initialized=False
        self.last_pool_total=None
        self._load()
    def _load(self):
        try:
            if self.config_path.is_file() and self.config_path.stat().st_size<=2048:
                cfg=json.loads(self.config_path.read_text(encoding="utf-8"))
                self.url=source_url(cfg["url"])
        except (OSError,TypeError,ValueError,KeyError):
            self.url=None
        try:
            if self.data_path.is_file() and self.data_path.stat().st_size<=MAX_HISTORY_BYTES:
                state=json.loads(self.data_path.read_text(encoding="utf-8"))
                if state.get("version")==1 and isinstance(state.get("blocks"),list):
                    self.history=state["blocks"][:MAX_BLOCKS]
                    self.initialized=bool(state.get("initialized"))
                    self.last_pool_total=_int(state.get("last_pool_total"))
                    self.source_id=state.get("source_id")
                    if self.source_id is not None and not (
                        isinstance(self.source_id,str) and len(self.source_id)==16):
                        self.source_id=None
        except (OSError,TypeError,ValueError,AttributeError):
            self.history=[]
    def _save(self):
        state={"version":1,"source_id":self.source_id,
               "initialized":self.initialized,
               "last_pool_total":self.last_pool_total,
               "blocks":self.history[:MAX_BLOCKS]}
        body=json.dumps(state,separators=(",",":"),allow_nan=False)
        while len(body.encode("utf-8"))>MAX_HISTORY_BYTES and state["blocks"]:
            state["blocks"].pop()
            body=json.dumps(state,separators=(",",":"),allow_nan=False)
        _atomic(self.data_path,body)
    def configure(self, url):
        url=source_url(url)
        with self.lock:
            self.directory.mkdir(parents=True,exist_ok=True)
            new_id=hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
            _atomic(self.config_path,json.dumps({"url":url},separators=(",",":")))
            self.url=url
            if self.history and self.source_id!=new_id:
                # Never mix blocks belonging to different pool/API accounts.
                self.history=[]
                self.initialized=False
                self.last_stats=None
                self.last_pool_total=None
                self._save()
            self.source_id=new_id
            self._save()
            self.last_error=None
            self.kick.set()
    def clear_config(self):
        with self.lock:
            if self.config_path.exists():
                self.config_path.unlink()
            self.url=None
            self.kick.set()
    def ingest(self, raw):
        stats, entries=parse_pool(raw)
        now=_utc()
        with self.lock:
            existing={v["hash"]:v for v in self.history if isinstance(v,dict) and isinstance(v.get("hash"),str)}
            new_total=stats["total_blocks"]
            updated=[]
            for entry in entries:
                old=existing.pop(entry["hash"],None)
                if old is None:
                    entry.update({"first_seen_utc":now,"last_seen_utc":now,
                                  "chain_status":"unverified","confirmations":None,
                                  "on_chain_seen_utc":None,
                                  "newly_detected":self.initialized})
                else:
                    old.update({key:value for key,value in entry.items() if value is not None})
                    old["last_seen_utc"]=now
                    entry=old
                updated.append(entry)
            updated.extend(existing.values())
            updated.sort(key=lambda x:(x.get("height") or 0,x.get("first_seen_utc") or ""),reverse=True)
            self.history=updated[:MAX_BLOCKS]
            self.last_stats=stats
            self.last_pool_total=new_total
            self.initialized=True
            self.last_polled=now
            self.last_error=None
            self._save()
        # Avoid notifications for historical blocks present in the first scan.
        for entry in entries:
            if entry.get("newly_detected"):
                self.event("info",f"DGB block found by pool: height {entry['height']}; independent chain verification pending")
        return len(entries)
    def check_chain(self, max_items=2):
        with self.lock:
            candidates=[
                (b["hash"],b["height"]) for b in self.history
                if (b.get("chain_status")!="orphaned" and
                    (b.get("chain_status")!="on_chain" or
                     not isinstance(b.get("confirmations"),int) or
                     b["confirmations"]<100)) and
                   isinstance(b.get("hash"),str) and isinstance(b.get("height"),int)
            ][:max_items]
        for block_hash,height in candidates:
            try:
                result=self.verifier(block_hash,height)
            except (ValueError,TypeError,URLError,HTTPError,OSError):
                continue
            if result.get("status") not in ("on_chain","orphaned"):
                continue
            with self.lock:
                current=next((b for b in self.history if b.get("hash")==block_hash),None)
                if current:
                    old_status=current.get("chain_status")
                    current["chain_status"]=result["status"]
                    current["confirmations"]=_int(result.get("confirmations"))
                    if result["status"]=="on_chain" and not current.get("on_chain_seen_utc"):
                        current["on_chain_seen_utc"]=_utc()
                    self._save()
                else:
                    old_status=result["status"]
            if old_status!=result["status"]:
                self.event("info" if result["status"]=="on_chain" else "warning",
                           f"DGB block height {height}: independent best-chain status {result['status']}")
    def poll(self):
        with self.lock:
            url=self.url
        if not url:
            return False
        try:
            payload=self.fetch(url)
            self.ingest(payload)
            self.check_chain(max_items=2)
            return True
        except (OSError,ValueError,TypeError,URLError,HTTPError,OverflowError):
            with self.lock:
                self.last_error="Pool API unavailable or returned an unsupported response"
                self.last_polled=_utc()
            return False
    def run(self):
        while not self.stop.is_set():
            self.poll()
            self.kick.wait(POLL_SECONDS)
            self.kick.clear()
    def public(self):
        with self.lock:
            return {
                "configured":bool(self.url),
                "source":"SoloPool.org DigiByte SHA256d",
                "last_polled_utc":self.last_polled,
                "last_error":self.last_error,
                "stats":dict(self.last_stats) if self.last_stats else None,
                "blocks":[dict(b) for b in self.history[:12]]
            }
