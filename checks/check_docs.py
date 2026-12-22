#!/usr/bin/env python3
"""Warn about Markdown paragraphs over the AGENTS.md cap (3 sentences or 50 words).

    python3 checks/check_docs.py [--base REV]       Markdown files added or changed since REV
    python3 checks/check_docs.py FILE.md ...        the given files
    python3 checks/check_docs.py --strict ...       exit 1 on any warning (default: always exit 0)

Only plain prose paragraphs are measured. Headings, lists, tables, block quotes, HTML,
fenced code and $$ maths blocks are skipped. Historical and pinned files are exempt,
as AGENTS.md says, and so is any file containing `<!-- docs-lint: off -->`.
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitdiff import annotate, changed_files, resolve_base

MAX_SENTENCES, MAX_WORDS = 3, 50
EXEMPT = ('docs/archive/', 'muse-resume/', 'research/', 'certificates/', 'analysis/astra-batch1-handoff/',
          'analysis/cube-pair/astra/', 'docs/ASTRA', 'analysis/claude-cuts/')
OFF = '<!-- docs-lint: off -->'
ABBREV = re.compile(r'\b(?:e\.g|i\.e|etc|vs|cf|Fig|Eq|approx|al|resp|No|Dr|Mr|Ms)\.', re.I)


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


def check_file(path):
    """Return [(line, message)] for one file (empty if exempt)."""
    if exempt(path):
        return []
    text = open(path, encoding='utf-8').read()
    if OFF in text:
        return []
    out = []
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
