#!/usr/bin/env python3
"""The three plain-English answers every test run must give before it may start:

  what    what is going on, and why this run was started
  learn   what we will know afterwards that we do not know now
  series  which larger set of tests it belongs to, or that it stands alone

The dashboard shows them behind the run's "about" button. test.sh, job.py and deploy
refuse a run without them, and so does the worker, for runs started in another way.
They travel as one setting, PISOT_TEST_ABOUT (JSON in base64, as node.env values may
hold no spaces).

  run_about.py --id RUN --what TEXT --learn TEXT --series TEXT   check, print the setting
  run_about.py --check-notes [FILE]                              check docs/test_notes.json

A program cannot tell whether a text is true or helpful. It checks what it can: all
three are there, in full, short sentences, without code words, and not copied from
another run.
"""
import argparse
import base64
import binascii
import json
import os
import re
import sys

ENV = 'PISOT_TEST_ABOUT'
NOTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'test_notes.json')
LIMITS = {'what': (60, 420), 'learn': (60, 420), 'series': (30, 320)}
MAX_WORDS = 30          # in one sentence
CODE = (
    (r'\w*[A-Za-z0-9]_\w+', 'a name from the code'),
    (r'(?<!\w)--?[a-z][\w-]*', 'a command option'),
    (r'\b[\w/-]+\.(?:py|sh|c|jsonl?|env|md|html)\b', 'a file name'),
    (r'\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b', 'a commit number'),
    (r'\b[AB]\d+\s+(?:d|δ)[01]\b|\b[AB](?:d|δ)[01]\b|\bL\s?=\s?\d+', 'a cell code'),
    (r'[<>{}`|\\$]', 'a code symbol'),
)
# Words only people who know the code understand, with what to write instead.
JARGON = {
    'survivors?': 'candidate', 'enumerat\\w+': 'search', 'enum': 'search', 'subtasks?': 'piece of work',
    'lll': 'final check', 'ledgers?': 'saved results', 'shards?': 'share of the work',
    'cursors?': 'saved place', 'deltas?': 'say it in words', 'caps?': 'limit',
    'nps': 'search speed', 'drain\\w*': 'stop cleanly', 'verifier': 'final check',
    'enumerator': 'search program', 'timers?': 'time limit', 'regressions?': 'something that got worse',
    'e2e': 'whole system', 'config\\w*': 'settings', 'params?': 'settings', 'repro\\w*': 'do again',
}


class BadAbout(ValueError):
    pass


def _norm(text):
    return re.sub(r'\W+', ' ', text).strip().lower()


def problems(about, others=()):
    """What is wrong with these answers, in words the writer can act on."""
    if not isinstance(about, dict) or set(about) - set(LIMITS):
        return ['use exactly these answers: what, learn, series']
    out = []
    for name, (lo, hi) in LIMITS.items():
        text = about.get(name)
        if not isinstance(text, str) or not text.strip():
            out.append(f'{name}: missing')
            continue
        if text != ' '.join(text.split()) or not text.isprintable():
            out.append(f'{name}: use one line, with single spaces')
        if not lo <= len(text) <= hi:
            out.append(f'{name}: {len(text)} characters; use {lo} to {hi}')
        if not text[0].isupper() and not text[0].isdigit() or text[-1] not in '.?!':
            out.append(f'{name}: write full sentences, from a capital letter to a full stop')
        for sentence in re.split(r'(?<=[.?!])\s+', text):
            n = len(sentence.split())
            if n > MAX_WORDS:
                out.append(f'{name}: a sentence has {n} words (at most {MAX_WORDS}): "{sentence[:50]}..."')
        for rx, kind in CODE:
            m = re.search(rx, text)
            if m:
                out.append(f'{name}: "{m.group(0)}" is {kind}; say it in words')
        for word, instead in JARGON.items():
            m = re.search(rf'\b(?:{word})\b', text, re.I)
            if m:
                out.append(f'{name}: "{m.group(0)}" is jargon; try "{instead}"')
    if not out:
        if len({_norm(about[k]) for k in LIMITS}) < len(LIMITS):
            out.append('the three answers must differ')
        for run_id, other in others:
            for name in ('what',):
                if _norm(other.get(name, '')) == _norm(about[name]):
                    out.append(f'{name}: the same text as run {run_id}; say what is different this time')
    return out


def check(about, others=()):
    bad = problems(about, others)
    if bad:
        raise BadAbout('the description of this test is not ready:\n  ' + '\n  '.join(bad))
    return about


def encode(about):
    return base64.b64encode(json.dumps(about, ensure_ascii=False, sort_keys=True).encode()).decode()


def decode(value):
    """The answers in a PISOT_TEST_ABOUT value, or None if it holds none."""
    try:
        about = json.loads(base64.b64decode(value or '', validate=True).decode())
    except (binascii.Error, ValueError):
        return None
    return about if isinstance(about, dict) else None


def load_notes(path=NOTES):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def noted(run_id=None, path=NOTES):
    """[(run id, answers)] of the runs in the notes file, but not this run's own."""
    try:
        return [(k, v) for k, v in load_notes(path)['runs'].items() if k != run_id]
    except (OSError, ValueError, KeyError, AttributeError):
        return []


def missing(about):
    """The answers that are absent or blank, by name; an empty list when all three are there.
    A node needs only this much to let a job start (cluster/jobs.py, require_description):
    the wording is judged by `problems`, when the job is written and again when it starts."""
    if not isinstance(about, dict):
        return list(LIMITS)
    return [n for n in LIMITS if not isinstance(about.get(n), str) or not about[n].strip()]


# What the node's own power-on self-test never sets (cluster/node/run.sh clears all of them).
NOT_A_SELFTEST = ('PISOT_TEST_PROGRAM', 'PISOT_TEST_FOREIGN', 'PISOT_TEST_CERTS', 'PISOT_TEST_RECHECK',
                  'PISOT_TEST_SURVIVORS')


def is_selftest(run_id, env):
    """True for the node's own power-on self-test, in the exact shape run.sh starts it: kind and run
    id both `post-...`, no job, and none of the settings that make a program, a watch or a checker
    run. A hand-written job or settings file that only calls itself `post-...` is not one.
    (Someone who can write the node's own settings can still copy this shape; no check here can stop that.)"""
    return (env.get('PISOT_TEST_KIND', '').startswith('post-') and run_id.startswith('post-')
            and not env.get('PISOT_JOB_ID') and not any(env.get(k) for k in NOT_A_SELFTEST))


def refusal(run_file, run_id, env=None):
    """Why the worker must not start this run, or None. The self-test a node does when
    it powers on is described in the notes file. A run that already began goes on.

    Only that self-test may go without a description (is_selftest), and it is not a job: every
    job a node runs has PISOT_JOB_ID, so a job that merely calls itself `post-...` gets no waiver."""
    env = os.environ if env is None else env
    if is_selftest(run_id, env):
        return None
    try:
        with open(run_file) as f:
            if json.load(f).get('run_id') == run_id:
                return None
    except (OSError, ValueError, AttributeError):
        pass
    bad = problems(decode(env.get(ENV)) or {}, noted(run_id))
    return (f'test run {run_id} needs a plain-English description ({ENV}; make it with '
            'cluster/run_about.py, see docs/TEST_RUNS.md): ' + '; '.join(bad)) if bad else None


def check_notes(path=NOTES):
    notes, out = load_notes(path), []
    if set(notes) != {'runs', 'self_tests'}:
        return ['the file must hold "runs" and "self_tests"']
    entries = [(k, v) for part in notes.values() for k, v in part.items()]
    for i, (name, about) in enumerate(entries):
        out += [f'{name}: {p}' for p in problems(about, entries[:i])]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--id')
    for name in LIMITS:
        ap.add_argument('--' + name, default='')
    ap.add_argument('--check-notes', nargs='?', const=NOTES, metavar='FILE')
    a = ap.parse_args(argv)
    if a.check_notes:
        bad = check_notes(a.check_notes)
        print('\n'.join(bad) if bad else 'test descriptions: all in plain English')
        return 1 if bad else 0
    try:
        about = check({k: getattr(a, k) for k in LIMITS}, noted(a.id))
    except BadAbout as e:
        sys.exit(f'error: {e}\nGive --what, --learn and --series; examples in docs/TEST_RUNS.md.')
    print(f'{ENV}={encode(about)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
