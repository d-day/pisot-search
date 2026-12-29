#!/usr/bin/env python3
"""Fable observatory: a weekly-budgeted publisher of plain-English cell dossiers for the dashboard.

Off by default. It does nothing until `~/.config/pisot/fable.env` sets FABLE_ENABLED=1, an API key and the
four prices (docs/FABLE_OBSERVATORY.md). Pure standard library, so it fits the 1 GB micro beside the watchdog.

    python3 cluster/orchestrator/fable_observatory.py status            # read-only: week, spend, room
    python3 cluster/orchestrator/fable_observatory.py plan              # which cells would be written; no API call
    python3 cluster/orchestrator/fable_observatory.py run [--dry-run]   # write dossiers, publish; the timer runs this

What it publishes (the status bucket's public pattern is `status_*.json`; no secret goes in either file):
  status_fable.json           weekly spend, cap, pacing, last run, optional `spotlight` items
  status_fable_dossiers.json  one entry per (t, L) cell: `facts` (counted from the ledger, never written by the
                              model) and `narrative` (written by the model, labelled unreviewed)

The model only describes the facts it is given. It never decides what is certified: `facts.row_certified` comes
from docs/certified_rows.json and the dashboard shows it apart from the narrative.

Money: every call is checked against a weekly cap *before* it is made, using a worst-case cost; the real cost
is written to a ledger afterwards. Nothing is sent when a price is missing, because the cap could not be kept.
Exit codes: 0 done (or off), 2 bad setting, 3 the API refused or failed, 4 publish failed.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

CONF = os.environ.get('PISOT_FABLE_ENV') or os.path.expanduser('~/.config/pisot/fable.env')
LEDGER_DEFAULT = os.path.expanduser('~/.local/state/pisot/fable_ledger.jsonl')
STATE_DEFAULT = os.path.expanduser('~/.local/state/pisot/fable_dossiers.json')
RESULTS = os.path.join(REPO, 'muse-resume', 'pipeline', 'q_search_results.jsonl')
CERTIFIED = os.path.join(REPO, 'docs', 'certified_rows.json')
API_URL = 'https://api.anthropic.com/v1/messages'
API_VERSION = '2023-06-01'
SCHEMA = 1
EXIT_SETTING, EXIT_API, EXIT_PUBLISH = 2, 3, 4

SYSTEM = (
    "You write short notes for a public dashboard about a pure-mathematics search for Pisot polynomials of "
    "trace -2 (the smallest known degree is 38; the search tries to show nothing smaller exists). "
    "Each request gives the counted facts for one (t, L) cell of the search grid, as JSON. "
    "The reader is curious but not a specialist: write the way you would explain it to a friend. "
    "One paragraph of two or three short sentences, at most 70 words. "
    "Plain text only: no markdown, no asterisks, no bold, no headings, no lists. "
    "Do not start with the cell name or its t and L numbers; the page already shows them. "
    "Say what is covered, how much has been searched, and whether anything is still open, in that order. "
    "Avoid jargon. Say 'search pieces' for quadrants, 'candidates tried' for candidates enumerated, "
    "'cases left after filtering' for survivors, and never print status codes such as EMPTY or BUDGET_EXCEEDED. "
    "For survivors with status EMPTY say 'checked, nothing found'; for every other status say 'still undecided'. "
    "A survivor with status BUDGET_EXCEEDED is undecided, not ruled out. "
    "Turn seconds into the nearest hours or days and round big numbers ('about 4,000'). "
    "Converting units and rounding is fine, but use only the facts given: never add a number that is not in them, "
    "and never say anything is proven or ruled out beyond `row_certified`. "
    "Do not mention the ledger, the archive or where the counts come from; the page says that. "
    "If the facts are thin, say so in one short sentence instead of guessing."
)
# Bump when SYSTEM changes: notes written under an older prompt are rewritten, newest cells first (pick_cells).
PROMPT_VERSION = 2


def clean_note(text):
    """The model's note as plain text. The prompt forbids markdown; this removes any that slips through."""
    t = re.sub(r'(\*\*|__|`)', '', text or '')
    t = re.sub(r'(?m)^\s{0,3}#{1,6}\s*', '', t)                 # headings
    t = re.sub(r'(?m)^\s*(?:[-*•]|\d+[.)])\s+', '', t)          # list markers
    t = re.sub(r'[ \t]+', ' ', t)
    return re.sub(r'\n{3,}', '\n\n', t).strip()


# ---------------------------------------------------------------- settings

def read_env_file(path):
    out = {}
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


class Settings:
    """Environment first, then the settings file. `problems()` lists what stops a real run."""

    def __init__(self, env=None, path=None):
        file_vals = read_env_file(path or CONF)
        env = os.environ if env is None else env
        self.v = dict(file_vals)
        self.v.update({k: val for k, val in env.items() if k.startswith(('FABLE_', 'ANTHROPIC_'))})

    def get(self, key, default=''):
        return self.v.get(key, default)

    def num(self, key, default):
        try:
            return float(self.v[key])
        except (KeyError, ValueError):
            return float(default)

    @property
    def enabled(self):
        return self.get('FABLE_ENABLED') == '1'

    @property
    def model(self):
        return self.get('FABLE_MODEL', 'claude-fable-5-2')

    @property
    def cap(self):
        return self.num('FABLE_WEEKLY_CAP_USD', 100)

    @property
    def hard_stop(self):
        return self.cap * self.num('FABLE_HARD_STOP_FRAC', 0.95)

    @property
    def reserve(self):
        """Dollars of the week kept back from the even daily pace, for bursts."""
        return self.num('FABLE_BURST_RESERVE_USD', 16)

    @property
    def max_cells(self):
        return int(self.num('FABLE_MAX_CELLS_PER_RUN', 6))

    @property
    def max_tokens(self):
        return int(self.num('FABLE_MAX_TOKENS', 400))

    def prices(self):
        """USD per million tokens, or None while a required price is missing."""
        pin, pout = self.num('FABLE_PRICE_IN', 0), self.num('FABLE_PRICE_OUT', 0)
        if pin <= 0 or pout <= 0:
            return None
        return {'in': pin, 'out': pout,
                'cache_read': self.num('FABLE_PRICE_CACHE_READ', pin * 0.1),
                'cache_write': self.num('FABLE_PRICE_CACHE_WRITE', pin * 1.25)}

    def problems(self):
        p = []
        if not self.get('ANTHROPIC_API_KEY'):
            p.append('ANTHROPIC_API_KEY is not set')
        if self.prices() is None:
            p.append('FABLE_PRICE_IN and FABLE_PRICE_OUT (USD per million tokens) must be set, or the cap cannot be kept')
        if not self.get('FABLE_STATUS_S3_URI'):
            p.append('FABLE_STATUS_S3_URI (s3://bucket/ , the status bucket) is not set')
        if not 0 < self.hard_stop <= self.cap:
            p.append('FABLE_HARD_STOP_FRAC must be between 0 and 1')
        return p

    def ledger_path(self):
        return os.path.expanduser(self.get('FABLE_LEDGER', LEDGER_DEFAULT))

    def state_path(self):
        return os.path.expanduser(self.get('FABLE_STATE', STATE_DEFAULT))


# ---------------------------------------------------------------- the weekly budget

def week_start(now):
    """Monday 00:00 UTC of the week holding `now` (a datetime in UTC)."""
    d = now.astimezone(dt.timezone.utc)
    return (d - dt.timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def read_ledger(path):
    rows = []
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue            # a torn last line is skipped, never fatal
    except OSError:
        pass
    return rows


def append_ledger(path, row):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, sort_keys=True) + '\n')
        f.flush()
        os.fsync(f.fileno())


def cost_usd(usage, prices):
    """Dollars for one response's `usage` block."""
    m = 1e6
    return ((usage.get('input_tokens', 0) * prices['in']
             + usage.get('output_tokens', 0) * prices['out']
             + usage.get('cache_read_input_tokens', 0) * prices['cache_read']
             + usage.get('cache_creation_input_tokens', 0) * prices['cache_write']) / m)


def worst_case_usd(prompt_chars, max_tokens, prices):
    """Upper bound before the call: one token per 3 characters at worst input rate (including cold cache write), plus full reply."""
    in_rate = max(prices['in'], prices.get('cache_write', prices['in']))
    return (prompt_chars / 3.0 * in_rate + max_tokens * prices['out']) / 1e6


def budget(settings, now, rows):
    """Where the week stands: spent, what the pace allows now, and the room for the next call."""
    start = week_start(now)
    spent = sum(r.get('usd', 0.0) for r in rows if r.get('ts', 0) >= start.timestamp())
    calls = sum(1 for r in rows if r.get('ts', 0) >= start.timestamp())
    day = week_start(now).date()
    days_in = (now.astimezone(dt.timezone.utc).date() - day).days + 1       # 1 on Monday .. 7 on Sunday
    daily = max(0.0, settings.hard_stop - settings.reserve) / 7.0
    pace_limit = daily * days_in
    room = max(0.0, min(settings.hard_stop - spent, pace_limit - spent))
    return {'week_start': start.strftime('%Y-%m-%d'), 'spent_usd': round(spent, 4), 'calls': calls,
            'cap_usd': settings.cap, 'hard_stop_usd': round(settings.hard_stop, 2),
            'pace_usd_today': round(pace_limit, 2), 'room_usd': round(room, 4),
            'state': 'stopped' if spent >= settings.hard_stop else ('paced' if room <= 0 else 'ok')}


# ---------------------------------------------------------------- the facts

def _status_only(d):
    """json object_hook: a survivor (a dict with `lll_status`) becomes just that status. The facts count nothing
    else of a survivor, and one ledger row holds 127,000 of them (about 250 MB as Python dicts)."""
    return d.get('lll_status') if 'lll_status' in d else d


def iter_results(path=RESULTS, lean=False):
    """The ledger rows one at a time. The file is 60 MB and growing, and the orchestrator has 1 GB and a
    200 MB limit for this service, so a run must never hold all the rows at once.
    lean=True also shrinks each survivor to its `lll_status` while a row is read (see _status_only)."""
    hook = _status_only if lean else None
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    yield json.loads(line, object_hook=hook)
    except OSError:
        return


def load_results(path=RESULTS):
    return list(iter_results(path))


def load_certified(path=CERTIFIED):
    """{t: True} for rows the committed certification file lists as certified."""
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return {int(r['t']): True for r in doc.get('certified', []) if 't' in r}


def cell_facts(results, certified):
    """{(t, L): facts}, counted from the main ledger file only. Cells kept in the ledger archive are not in it,
    so their counts read low; each entry says so in `note`."""
    cells = {}
    for r in results:
        key = (int(r['t']), int(r['L']))
        c = cells.setdefault(key, {'t': key[0], 'L': key[1], 'degrees': set(), 'quadrants_recorded': 0,
                                   'candidates_enumerated': 0, 'survivors': {}, 'enum_seconds': 0.0})
        c['degrees'].add(r.get('d'))
        c['quadrants_recorded'] += 1
        c['candidates_enumerated'] += int(r.get('Q_count') or 0)
        c['enum_seconds'] += float(r.get('elapsed') or 0)
        for s in r.get('survivors') or []:
            st = (s if isinstance(s, (str, type(None))) else s.get('lll_status')) or 'UNKNOWN'   # a lean row has the bare status
            c['survivors'][st] = c['survivors'].get(st, 0) + 1
    out = {}
    for key, c in sorted(cells.items()):
        undecided = sum(n for st, n in c['survivors'].items() if st not in ('EMPTY', 'FOUND'))
        out[key] = {'t': c['t'], 'L': c['L'], 'degrees': sorted(x for x in c['degrees'] if x is not None),
                    'quadrants_recorded': c['quadrants_recorded'],
                    'candidates_enumerated': c['candidates_enumerated'],
                    'survivors_by_status': dict(sorted(c['survivors'].items())),
                    'survivors_undecided': undecided,
                    'enum_seconds': round(c['enum_seconds'], 1),
                    'row_certified': bool(certified.get(c['t'])),
                    'note': 'counted from the main ledger file; cells stored in the ledger archive are not included'}
    return out


def facts_hash(facts):
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- the API call

class ApiError(Exception):
    pass


def http_transport(url, headers, body, timeout=90):
    req = urllib.request.Request(url, data=body, headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', 'replace')[:300]
        raise ApiError(f'HTTP {exc.code}: {detail}') from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ApiError(str(exc)) from None


def ask(settings, user_text, transport=http_transport):
    """One cached-system-prompt call. Returns (text, usage)."""
    body = json.dumps({
        'model': settings.model, 'max_tokens': settings.max_tokens,
        'system': [{'type': 'text', 'text': SYSTEM, 'cache_control': {'type': 'ephemeral'}}],
        'messages': [{'role': 'user', 'content': user_text}],
    }).encode('utf-8')
    headers = {'content-type': 'application/json', 'x-api-key': settings.get('ANTHROPIC_API_KEY'),
               'anthropic-version': API_VERSION}
    doc = transport(API_URL, headers, body)
    text = ''.join(b.get('text', '') for b in doc.get('content', []) if b.get('type') == 'text').strip()
    return text, doc.get('usage', {})


def prompt_for(facts):
    return 'Facts for one cell:\n' + json.dumps(facts, sort_keys=True)


# ---------------------------------------------------------------- one run

def pick_cells(facts, state, limit):
    """Cells whose facts changed since their last dossier, never-written ones first, then the ones nearest the
    frontier (higher t, undecided survivors) first."""
    todo = []
    for key, f in facts.items():
        old = (state.get('cells') or {}).get(f'{key[0]}-{key[1]}')
        h = facts_hash(f)
        if old and old.get('facts_hash') == h and old.get('prompt') == PROMPT_VERSION:
            continue                    # same counts and written under the current prompt
        todo.append((0 if old is None else 1, -f['survivors_undecided'], -key[0], key[1], key, h))
    todo.sort()
    return [(k, h) for _, _, _, _, k, h in todo[:limit]]


def load_state(path):
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, sort_keys=True)
    os.replace(tmp, path)


def run(settings, now=None, transport=http_transport, results=None, certified=None, dry_run=False, log=print):
    """Write dossiers within the budget. Returns (status doc, dossiers doc, exit code)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    prices = settings.prices()
    facts = cell_facts(iter_results(lean=True) if results is None else results,
                       load_certified() if certified is None else certified)
    state = load_state(settings.state_path())
    cells = dict(state.get('cells') or {})
    rows = read_ledger(settings.ledger_path())
    b = budget(settings, now, rows)
    counters = {'considered': len(facts), 'written': 0, 'skipped_budget': 0, 'unchanged': 0, 'errors': 0}
    code = 0
    chosen = pick_cells(facts, state, settings.max_cells)
    counters['unchanged'] = len(facts) - len(chosen)
    log(f'fable: week {b["week_start"]} spent ${b["spent_usd"]:.2f} of ${b["cap_usd"]:.0f}, '
        f'room ${b["room_usd"]:.2f}, {len(chosen)} cell(s) due, {counters["unchanged"]} unchanged')
    for key, h in chosen:
        text_in = prompt_for(facts[key])
        worst = worst_case_usd(len(SYSTEM) + len(text_in), settings.max_tokens, prices)
        if worst > b['room_usd']:
            counters['skipped_budget'] += 1
            log(f'fable: t={key[0]} L={key[1]} skipped: worst case ${worst:.4f} is over the room ${b["room_usd"]:.4f}')
            continue
        if dry_run:
            log(f'fable: [dry-run] would write t={key[0]} L={key[1]} (worst case ${worst:.4f})')
            continue
        try:
            text, usage = ask(settings, text_in, transport)
        except ApiError as exc:
            counters['errors'] += 1
            code = EXIT_API
            log(f'fable: t={key[0]} L={key[1]} failed: {exc}')
            break                       # one failure stops the run; the next timer tick tries again
        usd = cost_usd(usage, prices)
        append_ledger(settings.ledger_path(), {'ts': now.timestamp(), 'kind': 'dossier', 'model': settings.model,
                                               'cell': f'{key[0]}-{key[1]}', 'usd': round(usd, 6),
                                               'tokens': {k: v for k, v in usage.items() if isinstance(v, int)}})
        rows = read_ledger(settings.ledger_path())
        b = budget(settings, now, rows)
        cells[f'{key[0]}-{key[1]}'] = {'facts_hash': h, 'narrative': clean_note(text), 'written_ts': int(now.timestamp()),
                                       'model': settings.model, 'prompt': PROMPT_VERSION}
        save_state(settings.state_path(), {'cells': cells})
        counters['written'] += 1
        log(f'fable: t={key[0]} L={key[1]} written, ${usd:.4f}; week ${b["spent_usd"]:.2f}')
    if not dry_run:
        save_state(settings.state_path(), {'cells': cells})
    return build_docs(settings, now, b, facts, cells, counters), code


def build_docs(settings, now, b, facts, cells, counters):
    status = {'schema': SCHEMA, 'updated_ts': int(now.timestamp()), 'model': settings.model,
              'week': b, 'last_run': dict(counters, ts=int(now.timestamp())),
              'dossier_cells': len(cells), 'spotlight': []}
    dossiers = {'schema': SCHEMA, 'updated_ts': int(now.timestamp()), 'ai_written': True, 'reviewed': False,
                'cells': {}}
    for k, c in sorted(cells.items()):
        t, L = (int(x) for x in k.split('-'))
        f = facts.get((t, L))
        if f is None:
            continue
        dossiers['cells'][k] = {'facts': f, 'narrative': c['narrative'], 'written_ts': c['written_ts'],
                                'model': c['model'], 'stale': facts_hash(f) != c['facts_hash']}
    return status, dossiers


# ---------------------------------------------------------------- publishing

def publish(settings, docs, runner=subprocess.run):
    """Upload both files with the aws CLI; gzip like the other status files. Returns None, or an error text."""
    base = settings.get('FABLE_STATUS_S3_URI').rstrip('/') + '/'
    for name, doc in docs.items():
        raw = gzip.compress(json.dumps(doc, sort_keys=True).encode('utf-8'))
        try:
            r = runner(['aws', 's3', 'cp', '-', base + name, '--content-type', 'application/json',
                        '--content-encoding', 'gzip', '--cache-control', 'max-age=60', '--only-show-errors'],
                       input=raw, capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f'{name}: {exc}'
        if r.returncode != 0:
            err = (r.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
            return f'{name}: {err[-1] if err else "aws s3 cp failed"}'
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('command', choices=['status', 'plan', 'run'])
    ap.add_argument('--dry-run', action='store_true', help='run: choose cells and check the budget; no API call, no upload')
    args = ap.parse_args(argv)
    s = Settings()
    now = dt.datetime.now(dt.timezone.utc)
    if args.command == 'status':
        print(json.dumps(budget(s, now, read_ledger(s.ledger_path())), indent=2))
        return 0
    if not s.enabled and args.command == 'run':
        print('fable: off (FABLE_ENABLED is not 1 in %s); nothing done' % CONF)
        return 0
    live = args.command == 'run' and not args.dry_run
    probs = s.problems() if live else [p for p in s.problems() if p.startswith('FABLE_PRICE')]
    if probs:
        for p in probs:
            print('fable: ' + p, file=sys.stderr)
        return EXIT_SETTING
    (status, dossiers), code = run(s, now, dry_run=(args.command == 'plan' or args.dry_run))
    if live:
        err = publish(s, {'status_fable.json': status, 'status_fable_dossiers.json': dossiers})
        if err:
            print('fable: publish failed: ' + err, file=sys.stderr)
            return EXIT_PUBLISH
        print('fable: published status_fable.json and status_fable_dossiers.json')
    return code


if __name__ == '__main__':
    sys.exit(main())
