#!/usr/bin/env python3
"""The CELL-VISIBLE check for program jobs (AGENTS.md).

A program job that ever enumerates, samples, verifies or cuts over cells must show them on the
dashboard through the cell feed. A program cannot be read to tell whether it touches cells, so
`job.py start --program` makes the person starting it say so:

  --cell-feed yes      the program writes the cell feed (stages.json and its files)
  --cell-feed no --cell-feed-reason TEXT
                       the program visits no cells, and TEXT says why in plain English

Leaving the flag out refuses the start. What is checked, with the commit read from the local clone:

  yes  the program, or a module it imports (from its own folder, `cluster` or `muse-resume/pipeline`),
       must write the cell feed: stages.json and the per-cell split_* checkpoints. Refused if none does.
       A program that is not in this clone is not read; a note says so.
  no   a reason of 20 to 160 characters is needed and goes into the job's note, so it is
       shown with the job. If the program, its arguments or the job's --t/--cells look like cell
       work, a WARNING is printed. It does not block: the reason is for people to judge.

This is a start-time check. It cannot see at the end of a run whether cells were drawn: the feed
is written on the node and is not copied back with the program's output.
"""
import os
import re
import subprocess

import jobs as J

CHOICES = ('yes', 'no')
REASON_CHARS = (20, 160)
FEED_MARKS = ('stages.json', 'split_')      # the box file, and the active-cell checkpoints split_<cell>.json
LIB_DIRS = ('cluster', 'muse-resume/pipeline')   # where a program's imports may come from, besides its own folder
NOTE_PREFIX = 'No cells: '
# What cell work looks like in a program or its arguments. Only ever a warning.
SIGNS = (
    (r'\benum_q\b', 'enum_q'),
    (r'--t-min\b|\bt_min\b', 'a range of t'),
    (r'\bsample_unit\b|\bsounding', 'the sounding'),
    (r'\bresults\.jsonl\b', 'a per-cell results file'),
)
IMPORT = re.compile(r'^\s*(?:from\s+([A-Za-z_]\w*)\s+import|import\s+([A-Za-z_]\w*))', re.M)
DEPTH = 3       # a program, the module it imports, and that module's imports


def declare(choice, reason):
    """('yes', '') or ('no', reason) for a program job; BadJob if the person did not say, or said it badly."""
    if choice is None:
        raise J.BadJob(
            'a program job must say whether it visits cells (CELL-VISIBLE in AGENTS.md): add --cell-feed yes '
            'if it writes the dashboard cell feed, or --cell-feed no --cell-feed-reason "..." in plain '
            'English if it visits no cells')
    if choice not in CHOICES:
        raise J.BadJob('--cell-feed is yes or no')
    if choice == 'yes':
        if reason:
            raise J.BadJob('--cell-feed-reason goes with --cell-feed no')
        return 'yes', ''
    reason = ' '.join((reason or '').split())
    lo, hi = REASON_CHARS
    if not lo <= len(reason) <= hi:
        raise J.BadJob(f'--cell-feed no needs --cell-feed-reason: one plain sentence of {lo} to {hi} characters '
                       f'saying why the program visits no cells (it has {len(reason)})')
    if reason[0].islower() or reason[-1] not in '.!?':
        raise J.BadJob('--cell-feed-reason: write a sentence, from a capital letter to a full stop')
    return 'no', reason


def git_show(repo, sha, rel):
    """The text of a file in a commit, or None (no such file, no such commit, no git)."""
    try:
        p = subprocess.run(['git', '-C', repo, 'show', f'{sha}:{rel}'], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def program_text(want, repo, show=git_show):
    """The program's source and the modules it imports from its own folder, as one text; None when the
    program cannot be read here."""
    code = want.get('code')
    if not code or not want.get('program'):
        return None
    wd = (want.get('workdir') or '').strip('/')
    homes = [wd] + [d for d in LIB_DIRS if d != wd]
    join = lambda home, name: f'{home}/{name}' if home else name
    todo, seen, parts = [(want['program'][0], 1)], set(), []
    while todo:
        name, depth = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        # the program itself is in its folder; an import may also come from a library folder
        text = next((t for t in (show(repo, code, join(h, name)) for h in (homes[:1] if depth == 1 else homes))
                     if t is not None), None)
        if text is None:
            if depth == 1:
                return None
            continue
        parts.append(text)
        if depth < DEPTH and name.endswith('.py'):
            for m in IMPORT.finditer(text):
                todo.append(((m.group(1) or m.group(2)) + '.py', depth + 1))
    return '\n'.join(parts)


def signs_of(want, text):
    """What in the program, its arguments or the job's t and cells looks like cell work."""
    where = ' '.join(want.get('program') or [])
    found = {name for rx, name in SIGNS if re.search(rx, where) or (text and re.search(rx, text))}
    if 'cells' in want or 't_min' in want:
        found.add('--t or --cells on the job')
    return sorted(found)


def check(want, feed, reason, repo, say=print, show=git_show):
    """Refuse a `yes` whose program writes no feed; warn about a `no` that looks like cell work."""
    text = program_text(want, repo, show)
    if feed == 'yes':
        if text is None:
            say('note: --cell-feed yes: the program is not in this clone, so its feed was not checked.')
        elif not all(mark in text for mark in FEED_MARKS):
            raise J.BadJob(f'--cell-feed yes: neither {want["program"][0]} nor the modules it imports write the '
                           f'dashboard cell feed ({" and ".join(FEED_MARKS)}). Write the feed (analysis/sampler_feed.py '
                           'and rust/certsearch/suite.py show how), or declare --cell-feed no with its reason.')
        return
    found = signs_of(want, text)
    if found:
        say(f'WARNING: --cell-feed no, but this looks like cell work ({", ".join(found)}). CELL-VISIBLE says a job '
            f'that visits cells must show them. The reason given: "{reason}" Check it before going ahead.')


def apply(a, want, repo, say=print, show=git_show):
    """Declare and check a new program job. Puts the reason in the job's note when it visits no cells.
    Returns what was declared, ('yes', '') or ('no', reason); None for a job that is not a program job."""
    given = getattr(a, 'cell_feed', None)
    why = getattr(a, 'cell_feed_reason', None)
    if not want.get('program'):
        if given is not None or why is not None:
            raise J.BadJob('--cell-feed belongs to a program job: give --program')
        return None
    feed, reason = declare(given, why)
    check(want, feed, reason, repo, say, show)
    if feed == 'no':
        note = NOTE_PREFIX + reason
        want['note'] = f'{want["note"]} {note}' if want.get('note') else note
        if len(want['note']) > 200:
            raise J.BadJob(f'--note and --cell-feed-reason together are {len(want["note"])} characters; '
                           'the job note holds 200. Shorten one.')
    say(f'cell feed: {"yes, the program writes it" if feed == "yes" else "no, " + reason}')
    return feed, reason
