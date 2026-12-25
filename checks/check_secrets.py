#!/usr/bin/env python3
"""Fail if a change adds credentials or private identifiers.

    python3 checks/check_secrets.py [--base REV]    scan lines added since REV (default: merge base with origin/main)
    python3 checks/check_secrets.py --all           audit every tracked file (report only, exit 0)

The repository is public (see AGENTS.md). This blocks keys, tokens, private keys,
real-looking EC2 instance IDs, EBS snapshot and volume IDs, Oracle OCIDs, AWS account IDs in ARNs/URLs, literal ntfy topics and
files that should never be committed. Placeholders such as i-0123456789abcdef0 pass.

A deliberately public value (for example the status bucket the dashboard reads) is
allowed by listing the SHA-256 of the exact matched text in checks/secret_allowlist.txt
with a reason, so the allowlist itself does not repeat the value.
"""
import argparse, fnmatch, hashlib, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import added_lines, annotate, changed_files, git, resolve_base

RULES = [
    ('AWS access key ID', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
    ('AWS secret access key', re.compile(r'(?i)aws_secret_access_key\s*[=:]\s*["\']?[A-Za-z0-9/+]{40}')),
    ('private key block', re.compile(r'-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----')),
    ('GitHub token', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})\b')),
    ('Anthropic/OpenAI API key', re.compile(r'\bsk-(?:ant-)?[A-Za-z0-9_-]{32,}')),
    ('Google API key', re.compile(r'\bAIza[0-9A-Za-z_-]{35}\b')),
    ('Slack token', re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{10,}')),
    ('service-account private key', re.compile(r'"private_key"\s*:\s*"-----BEGIN')),
    ('EC2 instance ID', re.compile(r'\bi-[0-9a-f]{17}\b')),
    ('EBS snapshot or volume ID', re.compile(r'\b(?:snap|vol)-[0-9a-f]{17}\b')),
    ('Oracle resource ID (OCID)', re.compile(r'\bocid1\.[a-z0-9_]+\.oc1\.[a-z0-9-]*\.[a-z0-9]{20,}')),
    ('AWS account ID', re.compile(r'arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{12}:|\b\d{12}\.dkr\.ecr\.|-\d{12}\.s3[.-]|(?i:account[_ -]?id)\W{1,4}\d{12}\b')),
    ('ntfy topic', re.compile(r'ntfy\.sh/[A-Za-z0-9_-]{3,}|NTFY_TOPIC=["\']?(?:\$\{NTFY_TOPIC:-)?[A-Za-z0-9_-]{3,}')),
]

PLACEHOLDER = re.compile(r'^(?:i|snap|vol)-(?:0123456789abcdef0|x+)$|^(?:i|snap|vol)-([0-9a-f])\1{16}$')

FORBIDDEN_FILES = ['*.pem', '*.key', '*.p12', 'id_rsa*', 'id_ed25519*', '.env', '*/.env',
                   'credentials.json', '*/credentials.json', '*service-account*.json',
                   'docs/operational_secrets.md', 'docs/disk_ids.local.json', 'docs/CONTROL_HISTORY*.md',
                   'cluster/ops/clusters/*.env']

ALLOW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'secret_allowlist.txt')
SKIP_SUFFIXES = ('.zip', '.png', '.jpg', '.gif', '.pdf', '.svg')


def load_allow(path=ALLOW_FILE):
    allow = set()
    if os.path.exists(path):
        for ln in open(path, encoding='utf-8'):
            ln = ln.split('#', 1)[0].strip()
            if ln:
                allow.add(ln.split()[0].lower())
    return allow


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def scan_line(text, allow=frozenset()):
    """Return [(rule, matched_text)] for one line, after placeholders and the allowlist."""
    hits = []
    for name, rx in RULES:
        for m in rx.finditer(text):
            s = m.group(0)
            if name in ('EC2 instance ID', 'EBS snapshot or volume ID') and PLACEHOLDER.match(s):
                continue
            if name == 'Oracle resource ID (OCID)' and 'example' in s:     # the placeholder style in cluster/test_cost.py
                continue
            if name == 'ntfy topic' and re.search(r'(?:ntfy\.sh/|NTFY_TOPIC=["\']?)\$(?!\{NTFY_TOPIC:-)', s):
                continue
            if sha(s) in allow:
                continue
            hits.append((name, s))
    return hits


def forbidden(path):
    return any(fnmatch.fnmatch(path, pat) for pat in FORBIDDEN_FILES) and not path.endswith('.example')


def redact(s):
    return s[:6] + '…' if len(s) > 8 else '…'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', default='')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args(argv)
    allow = load_allow()
    findings = 0
    if a.all:
        for path in git('ls-files').splitlines():
            if path.endswith(SKIP_SUFFIXES) or not os.path.isfile(path):
                continue
            try:
                lines = open(path, encoding='utf-8').read().splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            for i, text in enumerate(lines, 1):
                for name, s in scan_line(text, allow):
                    findings += 1
                    annotate('warning', path, i, f'{name} ({redact(s)}, sha256 {sha(s)[:12]})')
        print(f'audit: {findings} finding(s) in tracked files')
        return 0
    base = resolve_base(a.base)
    for path in changed_files(base, 'A'):
        if forbidden(path):
            findings += 1
            annotate('error', path, 0, 'this file type must never be committed (see AGENTS.md)')
    for path, line, text in added_lines(base):
        if path.endswith(SKIP_SUFFIXES):
            continue
        for name, s in scan_line(text, allow):
            findings += 1
            annotate('error', path, line, f'{name} ({redact(s)}). If this is deliberately public, '
                     f'add sha256 {sha(s)} to checks/secret_allowlist.txt with a reason.')
    print(f'secret scan: {findings} finding(s) in lines added since {base or "(no base)"}')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
