"""Build a privacy-filtered download of the controller's persisted diagnostics."""
import csv
import datetime as dt
import io
import json
import re
import zipfile
from pathlib import Path

FILES = ('results.csv', 'events.jsonl', 'session.json', 'baseline_rollups.json', 'blockwatch_history.json', 'pool_checks.csv', 'stratum_checks.csv', 'miner_pool_checks.csv')
MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_TOTAL_SIZE = 50 * 1024 * 1024
PRIVATE_KEYS = {'password', 'passwd', 'secret', 'api_key', 'apikey', 'access_token',
                'refresh_token', 'authorization', 'totp', 'x-totp', 'private_key',
                'seed', 'mnemonic', 'username', 'wallet', 'wallet_address', 'user'}
# These patterns are defensive: do not treat the export as secure storage of secrets.
KEY_VALUE = re.compile(r'(?i)\b(password|passwd|secret|api[_-]?key|token|authorization|totp|seed|mnemonic|username|wallet)\b\s*[:=]\s*([^\s,;]+)')
CASH_ADDR = re.compile(r'\b(?:bitcoincash:)?(?:q|p)[a-z0-9]{40,}\b', re.I)
DGB_ADDR = re.compile(r'\bdgb1[a-z0-9]{30,}\b', re.I)

def sanitize_text(text):
    text = KEY_VALUE.sub(lambda m: m.group(1) + '=[REDACTED]', text)
    return DGB_ADDR.sub('[WALLET_REDACTED]', CASH_ADDR.sub('[WALLET_REDACTED]', text))

def sanitize(obj):
    if isinstance(obj, dict):
        return {k: ('[REDACTED]' if str(k).lower() in PRIVATE_KEYS else sanitize(v)) for k,v in obj.items()}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    if isinstance(obj, str):
        return sanitize_text(obj)
    return obj

def build_archive(data_dir: Path):
    """Include only known controller-generated logs, never entire data/ or vault files."""
    source = Path(data_dir).resolve()
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    output = io.BytesIO()
    total = 0
    manifest = {'generated_utc': timestamp, 'files': [], 'omitted': [],
                'note': 'Local controller logs only; pool credentials and secrets excluded/redacted. No raw miner/firmware logs are fetched.'}
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            p = source / name
            if not p.is_file() or p.is_symlink():
                manifest['omitted'].append(name + ': absent or unsafe')
                continue
            size = p.stat().st_size
            if size > MAX_FILE_SIZE or total + size > MAX_TOTAL_SIZE:
                manifest['omitted'].append(name + ': exceeds export size limit')
                continue
            total += size
            raw = p.read_text(encoding='utf-8')
            if name in ('session.json', 'baseline_rollups.json', 'blockwatch_history.json'):
                rendered = json.dumps(sanitize(json.loads(raw)), indent=2)
            elif name == 'events.jsonl':
                lines = []
                for line in raw.splitlines():
                    if not line.strip(): continue
                    try: lines.append(json.dumps(sanitize(json.loads(line)), ensure_ascii=False))
                    except ValueError: lines.append(sanitize_text(line))
                rendered = '\n'.join(lines) + ('\n' if lines else '')
            elif name.endswith('.csv'):
                rows = list(csv.DictReader(io.StringIO(raw)))
                if not rows:
                    rendered = sanitize_text(raw)
                else:
                    tmp = io.StringIO()
                    writer = csv.DictWriter(tmp, fieldnames=rows[0].keys(), lineterminator='\n')
                    writer.writeheader();writer.writerows(sanitize(rows))
                    rendered = tmp.getvalue()
            else:
                rendered = sanitize_text(raw)
            z.writestr(name, rendered)
            manifest['files'].append(name)
        z.writestr('manifest.json',json.dumps(manifest,indent=2))
    return output.getvalue()