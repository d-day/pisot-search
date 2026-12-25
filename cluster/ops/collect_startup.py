#!/usr/bin/env python3
"""Collect and print a compact startup-phase timing table from trace/log/shadow files.

Read-only helper. Supports:
  python3 cluster/ops/collect_startup.py --local [--run-id ID] [--trace FILE]
  python3 cluster/ops/collect_startup.py --trace FILE --log FILE --shadow FILE
"""
import argparse
import json
import os
import re
import subprocess
import sys

STARTUP_RE = re.compile(r'\[startup\]\s+phase=([A-Za-z0-9_]+)\s+sec=([0-9.]+)\s+note=(\S+)')


def read_trace(path):
    rows = []
    if not path or not os.path.isfile(path):
        return rows
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                ev = json.loads(line)
                rows.append((str(ev.get('phase', '?')), f"{ev.get('elapsed_ms', 0) / 1000.0:.3f} s", str(ev.get('detail', ''))))
            except (ValueError, TypeError):
                continue
    return rows


def read_startup_lines(text):
    return [(m.group(1), f'{float(m.group(2)):.3f} s', m.group(3)) for m in STARTUP_RE.finditer(text or '')]


def read_shadow(path):
    rows = []
    if not path or not os.path.isfile(path):
        return rows
    claims, claim_sec, pull_sec, first_submit = 0, 0.0, 0.0, None
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get('event')
            if kind == 'run_start' and isinstance(ev.get('init_phases'), dict):
                ip = ev['init_phases']
                rows.append(('worker_init', f"{ip.get('total_init_sec', 0):.3f} s",
                             f"s3_calls={ip.get('s3_init_calls', 0)}"))
                for k in ('verify_access_sec', 'remote_done_sec', 'plan_sec'):
                    if k in ip:
                        rows.append((k[:-4], f'{ip[k]:.3f} s', 'init'))
            elif kind == 'task_claim':
                claims += 1
                claim_sec += float(ev.get('claim_sec') or 0.0)
                pull_sec += float(ev.get('ckpt_pull_sec') or 0.0)
            elif kind == 'subtask_attempt' and first_submit is None:
                v = ev.get('submit_since_start_sec')
                if isinstance(v, (int, float)):
                    first_submit = v
    if claims:
        rows.append(('task_claims', f'{claim_sec + pull_sec:.3f} s', f'n={claims},pull={pull_sec:.2f}s'))
    if first_submit is not None:
        rows.append(('first_submit', f'{first_submit:.3f} s', 'from worker start'))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--local', action='store_true', help='read ~/.pisot and journalctl --user')
    ap.add_argument('--run-id', default='', help='speculative run id under data/speculative/')
    ap.add_argument('--trace', default='', help='PISOT_START_TRACE JSONL file')
    ap.add_argument('--log', default='', help='text log or journal file with [startup] lines')
    ap.add_argument('--shadow', default='', help='shadow_ledger.jsonl path')
    a = ap.parse_args(argv)

    rows = []
    if a.trace:
        rows.extend(read_trace(a.trace))

    log_text = ''
    if a.log and os.path.isfile(a.log):
        with open(a.log, encoding='utf-8', errors='replace') as f:
            log_text = f.read()
    elif a.local:
        p = subprocess.run(['journalctl', '--user', '-u', 'pisot-node', '-n', '200', '--no-pager', '-o', 'short-iso-precise'],
                           capture_output=True, text=True, check=False)
        log_text = p.stdout
    rows.extend(read_startup_lines(log_text))

    shadow = a.shadow
    if not shadow and a.local:
        data = os.path.expanduser('~/.pisot/data')
        shadow = os.path.join(data, 'speculative', a.run_id, 'shadow_ledger.jsonl') if a.run_id else os.path.join(data, 'shadow_ledger.jsonl')
    rows.extend(read_shadow(shadow))

    if not rows:
        print('no startup timing entries found')
        return 1
    print('| Phase | Time | Note |')
    print('|---|---|---|')
    for ph, dt, note in rows:
        print(f'| `{ph}` | `{dt}` | `{note}` |')
    return 0


if __name__ == '__main__':
    sys.exit(main())
