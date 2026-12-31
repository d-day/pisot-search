#!/usr/bin/env python3
"""Warn about Markdown breaking the mechanical AGENTS.md / WRITING.md rules.

    python3 checks/check_docs.py [--base REV]       Markdown files added or changed since REV
    python3 checks/check_docs.py FILE.md ...        the given files
    python3 checks/check_docs.py --strict ...       exit 1 on any warning (default: always exit 0)

Checked: prose paragraphs over the cap, tables over 3 columns, table headers
over 2 words, table cells over 6 words, sections (## and deeper) opening
without prose, and a 'Plain English:' label. Headings, lists, block quotes,
HTML, fenced code and $$ maths blocks are skipped for the paragraph cap.
Jargon quality, the rendered page and screenshot currency are not checked. Historical and pinned files are exempt,
as AGENTS.md says, and so is any file containing `<!-- docs-lint: off -->`.
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import annotate, changed_files, resolve_base

MAX_SENTENCES, MAX_WORDS = 3, 50
EXEMPT = ('muse-resume/', 'research/', 'certificates/', 'analysis/astra-batch1-handoff/',
          'analysis/cube-pair/astra/', 'docs/ASTRA', 'analysis/claude-cuts/')
OFF = '<!-- docs-lint: off -->'
ABBREV = re.compile(r'\b(?:e\.g|i\.e|etc|vs|cf|Fig|Eq|approx|al|resp|No|Dr|Mr|Ms)\.', re.I)
LINK_RE = re.compile(r'(?<!!)\[([^\]]*)\]\(([^)]+)\)')
IMG_RE = re.compile(r'!\[[^\]]*\]\(([^)]+)\)')
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GENERATED_IMAGES = {
    'docs/assets/job_start_latency.svg': 'analysis/job_start_latency.py',
}


def exempt(path):
    p = path.replace('\\', '/')
    return any(p.startswith(e) for e in EXEMPT)


def paragraphs(text):
    """Yield (first_line_no, paragraph_text) for plain prose paragraphs."""
    buf, start, fence, math = [], 0, False, False
    lines = text.splitlines()
    for i, ln in enumerate(lines + [''], 1):
        s = ln.strip()
        if s.startswith('```') or s.startswith('~~~'):
            fence = not fence
            buf = []
            continue
        if s.startswith('$$'):
            math = not math if s.count('$$') == 1 else math
            buf = []
            continue
        if fence or math:
            continue
        prose = s and not re.match(r'(#|[-*+] |\d+[.)] |\||>|<|!\[|\[\^)', s) and not ln.startswith(('    ', '\t'))
        if prose:
            if not buf:
                start = i
            buf.append(s)
        else:
            if buf:
                yield start, ' '.join(buf)
            buf = []


def measure(par):
    """Return (sentences, words) for a paragraph, ignoring code, links' URLs and maths."""
    t = re.sub(r'`[^`]*`', 'CODE', par)
    t = re.sub(r'\$[^$]+\$', 'MATH', t)
    t = re.sub(r'\]\([^)]*\)', ']', t)
    t = ABBREV.sub('ABBR', t)
    t = re.sub(r'(\d)\.(\d)', r'\1\2', t)
    words = len(t.split())
    sentences = len(re.findall(r'[.?!](?:["\')*_]*)(?=\s|$)', t)) or 1
    return sentences, words


def _cells(row):
    return [c.strip() for c in row.strip().strip('|').split('|')]


def tables(text):
    """Yield (first_line_no, rows) for Markdown tables outside code/maths."""
    buf, start, fence, math = [], 0, False, False
    for i, ln in enumerate(text.splitlines() + [''], 1):
        s = ln.strip()
        if s.startswith('```') or s.startswith('~~~'):
            fence = not fence
            buf = []
            continue
        if s.startswith('$$'):
            math = not math if s.count('$$') == 1 else math
            buf = []
            continue
        if not fence and not math and s.startswith('|'):
            if not buf:
                start = i
            buf.append(s)
        else:
            if len(buf) >= 2:
                yield start, buf
            buf = []


def table_warnings(text):
    out = []
    for line, rows in tables(text):
        header = _cells(rows[0])
        if len(header) > 3:
            out.append((line, f'table has {len(header)} columns (cap 3); '
                              'split it or use a list (TABLES)'))
        for h in header:
            if len(re.sub(r'[*`]', '', h).split()) > 2:
                out.append((line, f'table header {h!r} over 2 words (TABLES)'))
        for row in rows[2:]:
            for c in _cells(row):
                if len(c.split()) > 6:
                    out.append((line, 'table cell over 6 words; '
                                      'put details in bullets below (TABLES)'))
                    break
    return out


def section_warnings(text):
    """Sections (## and deeper) should open with prose, not a table or list."""
    out, fence = [], False
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().startswith('```'):
            fence = not fence
            continue
        if fence or not re.match(r'^#{2,6}\s', ln):
            continue
        for nxt in lines[i + 1:]:
            s = nxt.strip()
            if not s:
                continue
            if s.startswith(('#', '|', '- ', '* ', '>')) or re.match(r'^\d+[.)]\s', s):
                out.append((i + 1, 'section opens without prose; '
                                   'say what it means first (WRITING.md)'))
            break
    return out


def _heading_slugs(path):
    slugs = set()
    with open(path, encoding='utf-8') as f:
        for ln in f:
            m = re.match(r'^#{1,6}\s+(.+)$', ln.strip())
            if m:
                h = re.sub(r'[`*_]', '', m.group(1)).lower()
                h = re.sub(r'[^\w\s-]', '', h).strip()
                h = re.sub(r'\s+', '-', h)
                slugs.add(h)
    return slugs


def future_home_warnings(text):
    """Future home label must sit below # Title, never above it."""
    lines = text.splitlines()
    h1_idx = next((i for i, ln in enumerate(lines) if ln.startswith('# ')), None)
    fh_idx = next((i for i, ln in enumerate(lines) if 'Future home:' in ln), None)
    if fh_idx is not None and (h1_idx is None or fh_idx < h1_idx):
        return [(fh_idx + 1, 'Future home label appears above # Title; place it below the title')]
    return []


def link_and_image_warnings(path, text):
    """Warn on broken relative links/anchors and hand-made local images."""
    out, fence = [], False
    doc_dir = os.path.dirname(os.path.abspath(path))
    for i, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if s.startswith('```') or s.startswith('~~~'):
            fence = not fence
            continue
        if fence:
            continue
        for _, target in LINK_RE.findall(ln):
            t = target.strip()
            if t.startswith(('http://', 'https://', 'mailto:')):
                continue
            rel, anc = t.split('#', 1) if '#' in t else (t, '')
            dest = os.path.abspath(path) if not rel else os.path.normpath(os.path.join(doc_dir, rel))
            if not os.path.exists(dest):
                out.append((i, f'broken relative link {t!r}'))
            elif anc and os.path.isfile(dest) and anc not in _heading_slugs(dest):
                out.append((i, f'broken anchor #{anc} in {rel or os.path.basename(path)}'))
        for url in IMG_RE.findall(ln):
            u = url.strip()
            if u.startswith(('http://', 'https://')):
                continue
            dest = os.path.normpath(os.path.join(doc_dir, u))
            rel_repo = os.path.relpath(dest, REPO_ROOT).replace('\\', '/')
            if not os.path.isfile(dest):
                out.append((i, f'missing local image {u!r}'))
            elif rel_repo not in GENERATED_IMAGES:
                out.append((i, f'non-generated local image {rel_repo!r}; remove hand-made screenshots/GIFs or register generator'))
    return out


def check_file(path):
    """Return [(line, message)] for one file (empty if exempt)."""
    if exempt(path):
        return []
    text = open(path, encoding='utf-8').read()
    if OFF in text:
        return []
    out = []
    for i, ln in enumerate(text.splitlines(), 1):
        if re.match(r'\s*(?:\*\*)?plain english\s*:', ln, re.I):
            out.append((i, "uses a 'Plain English:' label; write plainly, "
                           'never label it (PLAIN-FIRST)'))
    out += future_home_warnings(text)
    out += link_and_image_warnings(path, text)
    out += table_warnings(text)
    out += section_warnings(text)
    for line, par in paragraphs(text):
        s, w = measure(par)
        if s > MAX_SENTENCES or w > MAX_WORDS:
            out.append((line, f'paragraph has {s} sentences / {w} words (cap {MAX_SENTENCES} / {MAX_WORDS}); '
                              'split it or use a list (AGENTS.md "Writing")'))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('files', nargs='*')
    ap.add_argument('--base', default='')
    ap.add_argument('--strict', action='store_true')
    a = ap.parse_args(argv)
    files = a.files or [f for f in changed_files(resolve_base(a.base)) if f.endswith('.md')]
    n = 0
    for f in files:
        if not os.path.isfile(f):
            continue
        for line, msg in check_file(f):
            n += 1
            annotate('warning', f, line, msg)
    print(f'docs lint: {n} warning(s) in {len(files)} file(s)')
    return 1 if (a.strict and n) else 0


if __name__ == '__main__':
    sys.exit(main())
