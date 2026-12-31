#!/usr/bin/env python3
"""Fail if a change adds credentials or private identifiers.

    python3 checks/check_secrets.py [--base REV]    scan lines added since REV (default: merge base with origin/main)
    python3 checks/check_secrets.py --all           audit every tracked file (report only, exit 0)

The repository is public (see AGENTS.md). This blocks keys, tokens, private keys,
real-looking EC2 instance IDs, EBS snapshot and volume IDs, Oracle OCIDs, AWS account IDs in ARNs/URLs, literal ntfy topics, literal Bark keys and
files that should never be committed. Placeholders such as i-0123456789abcdef0 pass.

Zip archives are opened and their text files scanned with the same rules, including zips inside zips
and archives split into `name.zip.part001`, `.part002`, ... pieces. An archive that cannot be read, or is
too large to scan, fails the check: not scanned counts as not cleared.

A deliberately public value (for example the status bucket the dashboard reads) is
allowed by listing the SHA-256 of the exact matched text in checks/secret_allowlist.txt
with a reason, so the allowlist itself does not repeat the value.
"""
import argparse, fnmatch, hashlib, io, os, re, subprocess, sys, zipfile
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
    ('Bark key', re.compile(r'api\.day\.app/[A-Za-z0-9_-]{8,}|BARK_KEY=["\']?(?:\$\{PISOT_BARK_KEY:-)?[A-Za-z0-9_-]{8,}')),
]

PLACEHOLDER = re.compile(r'^(?:i|snap|vol)-(?:0123456789abcdef0|x+)$|^(?:i|snap|vol)-([0-9a-f])\1{16}$')

FORBIDDEN_FILES = ['*.pem', '*.key', '*.p12', 'id_rsa*', 'id_ed25519*', '.env', '*/.env',
                   'credentials.json', '*/credentials.json', '*service-account*.json',
                   'docs/operational_secrets.md', 'docs/disk_ids.local.json', 'docs/CONTROL_HISTORY*.md',
                   'cluster/ops/clusters/*.env']

ALLOW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'secret_allowlist.txt')
SKIP_SUFFIXES = ('.zip', '.png', '.jpg', '.gif', '.pdf', '.svg')
PART = re.compile(r'^(?P<zip>.+\.zip)\.part\d+$')
MAX_MEMBER = 64 * 2**20           # bytes read from one file inside a zip
MAX_TOTAL = 1024 * 2**20          # bytes read from one archive, nested ones included
MAX_DEPTH = 3                     # zips inside zips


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
            if name == 'Bark key' and re.search(r'(?:api\.day\.app/|BARK_KEY=["\']?)\$(?!\{PISOT_BARK_KEY:-)', s):
                continue
            if sha(s) in allow:
                continue
            hits.append((name, s))
    return hits


def forbidden(path):
    return any(fnmatch.fnmatch(path, pat) for pat in FORBIDDEN_FILES) and not path.endswith('.example')


def zip_root(path):
    """`a/b.zip` for `a/b.zip` and `a/b.zip.part003`, else None."""
    if path.endswith('.zip'):
        return path
    m = PART.match(path)
    return m.group('zip') if m else None


def zip_bytes_at(rev, root):
    """Whole archive `root` at rev (joining numbered parts in name order), or None if absent."""
    names = [root] if git('ls-tree', '--name-only', rev, '--', root, check=False).strip() else []
    if not names:
        d = os.path.dirname(root)
        listing = git('ls-tree', '--name-only', rev, (d + '/') if d else '.', check=False).split()
        names = sorted(n for n in listing if n.startswith(root + '.part') and PART.match(n))
    if not names:
        return None
    out = []
    for n in names:
        p = subprocess.run(['git', 'show', f'{rev}:{n}'], capture_output=True)
        if p.returncode != 0:
            return None
        out.append(p.stdout)
    return b''.join(out)


def scan_zip(data, label, allow, _depth=0, _used=None):
    """Scan the text files inside a zip. Return (findings, problems).

    findings: [(member_path, line_no, rule, matched_text)]
    problems: [(path, message)], for anything that could not be read or was too big to read.
    """
    findings, problems = [], []
    used = _used if _used is not None else [0]
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as e:
        return findings, [(label, f'not readable as a zip ({e}); not scanned')]
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = f'{label}!{info.filename}'
        if forbidden(info.filename):
            problems.append((name, 'this file type must never be committed (see AGENTS.md)'))
        low = info.filename.lower()
        if low.endswith(SKIP_SUFFIXES) and not low.endswith('.zip'):
            continue
        if info.file_size > MAX_MEMBER or used[0] + info.file_size > MAX_TOTAL:
            problems.append((name, f'{info.file_size} bytes is over the scan limit; not scanned'))
            continue
        try:
            raw = zf.read(info)
        except (RuntimeError, zipfile.BadZipFile, NotImplementedError, OSError) as e:
            problems.append((name, f'could not be read ({e}); not scanned'))
            continue
        used[0] += len(raw)
        if low.endswith('.zip'):
            if _depth + 1 >= MAX_DEPTH:
                problems.append((name, f'zips nested more than {MAX_DEPTH} deep; not scanned'))
                continue
            f2, p2 = scan_zip(raw, name, allow, _depth + 1, used)
            findings += f2
            problems += p2
            continue
        for i, text in enumerate(raw.decode('utf-8', errors='replace').splitlines(), 1):
            for rule, s in scan_line(text, allow):
                findings.append((name, i, rule, s))
    return findings, problems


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
        seen = set()
        for path in git('ls-files').splitlines():
            root = zip_root(path)
            if not root or root in seen:
                continue
            seen.add(root)
            data = zip_bytes_at('HEAD', root)
            if data is None:
                continue
            f, problems = scan_zip(data, root, allow)
            for name, line, rule, s in f:
                findings += 1
                annotate('warning', name, line, f'{rule} ({redact(s)}, sha256 {sha(s)[:12]})')
            for name, msg in problems:
                findings += 1
                annotate('warning', name, 0, msg)
        print(f'audit: {findings} finding(s) in tracked files and zips')
        return 0
    base = resolve_base(a.base)
    for path in changed_files(base, 'A'):
        if forbidden(path):
            findings += 1
            annotate('error', path, 0, 'this file type must never be committed (see AGENTS.md)')
    for path, line, text in added_lines(base):
        if path.endswith(SKIP_SUFFIXES) or PART.match(path):    # zips and their parts: scanned below
            continue
        for name, s in scan_line(text, allow):
            findings += 1
            annotate('error', path, line, f'{name} ({redact(s)}). If this is deliberately public, '
                     f'add sha256 {sha(s)} to checks/secret_allowlist.txt with a reason.')
    roots = sorted({zip_root(p) for p in changed_files(base, 'AM') if zip_root(p)})
    for root in roots:
        data = zip_bytes_at('HEAD', root)
        if data is None:
            continue
        f, problems = scan_zip(data, root, allow)
        for name, line, rule, s in f:
            findings += 1
            annotate('error', name, line, f'{rule} ({redact(s)}), inside a zip. If this is deliberately '
                     f'public, add sha256 {sha(s)} to checks/secret_allowlist.txt with a reason.')
        for name, msg in problems:
            findings += 1
            annotate('error', name, 0, msg)
    print(f'secret scan: {findings} finding(s) in lines added since {base or "(no base)"}'
          f' and in {len(roots)} added or changed zip(s)')
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
