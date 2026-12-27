"""Drift guard: the three blocks verify_fast.py copies from verify.py must stay identical.

python3 -m unittest discover -s analysis -p test_astra_walk_drift.py

analysis/astra/verify_fast.py re-implements verify.check in integer arithmetic. Everything outside three
blocks was re-derived and reviewed; those three blocks are COPIED TEXT from verify.check (anchors below).
Two independent reviewers proved the two walks equal for verify.py blob 3526fae and verify_fast.py blob 22eed3b.
The pinned verify_fast.py is blob f3d723c: only its docstring and its check on which verify.py is imported differ from 22eed3b.
analysis/astra/walk_reviewed.json lists the pinned versions, and test_astra_walk_reviewed.py checks every byte.
If verify.py is edited inside a copied block, the fast walk silently keeps the old copy and that proof no longer applies.
This test compares the blocks as text, found by anchor lines (not line numbers), so such an edit fails here.

Known, accepted differences between a block in the two files (normalised away, nothing else):
  * a common leading indentation shift of the whole block (relative indentation must be equal);
  * `if verbose: print(...)` lines, which only print and are left out of the fast copy.

Pure text, standard library only. The self-tests run the same comparison on temporary copies of the two files.
"""
import difflib
import os
import re
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
VERIFY = os.path.join(HERE, 'astra', 'verify.py')
FAST = os.path.join(HERE, 'astra', 'verify_fast.py')

# (name, first line, last line). A line is an anchor when its text, with surrounding whitespace removed, equals
# the given text. Each anchor must occur exactly once in each file; the block runs from first to last inclusive.
BLOCKS = [
    ('set-up (verify.check lines 53-77 when reviewed)',
     'L=q[0]',
     'if mass<=0 or mass**N<prod*N**N:return 0,0,0'),
    ('per-level bounds (lines 84-100)',
     'T=T1',
     'else:hi=min(hi,bound)'),
    ('candidate test (lines 128-144)',
     'unresolved=0',
     'return unresolved,nodes,n'),
]

VERBOSE_PRINT = re.compile(r'^\s*if verbose:\s*print\(.*\)\s*$')

MESSAGE = ("verify.py changed inside a block that verify_fast.py copies (or the block moved or was renamed). "
           "The fast walk must be updated to match and re-reviewed (math-fable or ASTRA) before it is used "
           "where results count toward the proof.")


def read_lines(path):
    with open(path, encoding='utf-8', newline='') as f:
        return f.read().splitlines()


def find_block(lines, first, last):
    """-> (block lines, list of problems). Problems are anchor problems: missing, repeated or out of order."""
    starts = [i for i, s in enumerate(lines) if s.strip() == first]
    ends = [i for i, s in enumerate(lines) if s.strip() == last]
    problems = []
    if len(starts) != 1:
        problems.append("first anchor %r found %d times (need exactly 1)" % (first, len(starts)))
    if len(ends) != 1:
        problems.append("last anchor %r found %d times (need exactly 1)" % (last, len(ends)))
    if problems:
        return None, problems
    if ends[0] < starts[0]:
        return None, ["last anchor %r comes before first anchor %r" % (last, first)]
    return lines[starts[0]:ends[0] + 1], []


def normalise(block):
    """Drop `if verbose: print(...)` lines, then remove the common leading indentation."""
    kept = [s for s in block if not VERBOSE_PRINT.match(s)]
    indents = [len(s) - len(s.lstrip(' \t')) for s in kept if s.strip()]
    cut = min(indents) if indents else 0
    return [s[cut:] for s in kept]


def compare(verify_path, fast_path):
    """-> (anchor problems, drift problems), each a list of plain-text lines. Both empty means no drift."""
    vlines, flines = read_lines(verify_path), read_lines(fast_path)
    anchor, drift = [], []
    for name, first, last in BLOCKS:
        vb, vp = find_block(vlines, first, last)
        fb, fp = find_block(flines, first, last)
        anchor += ["%s: verify.py: %s" % (name, p) for p in vp]
        anchor += ["%s: verify_fast.py: %s" % (name, p) for p in fp]
        if vb is None or fb is None:
            continue
        nv, nf = normalise(vb), normalise(fb)
        if nv != nf:
            diff = difflib.unified_diff(nv, nf, 'verify.py', 'verify_fast.py', lineterm='', n=1)
            drift.append("%s: the copied block differs:\n%s" % (name, '\n'.join(diff)))
    return anchor, drift


def mutate_char(line):
    """Change exactly one character of the line (its last non-blank one)."""
    i = len(line.rstrip()) - 1
    return line[:i] + chr(ord(line[i]) ^ 1) + line[i + 1:]


class Copies:
    """Temporary copies of the two files that a test may edit; the real files are never written."""

    def __init__(self, test):
        self.dir = tempfile.mkdtemp(prefix='walk_drift_')
        test.addCleanup(shutil.rmtree, self.dir, True)
        self.verify = os.path.join(self.dir, 'verify.py')
        self.fast = os.path.join(self.dir, 'verify_fast.py')
        self.text = {}
        for src, dst in ((VERIFY, self.verify), (FAST, self.fast)):
            with open(src, encoding='utf-8', newline='') as f:
                self.text[dst] = f.read().splitlines(keepends=True)
            shutil.copyfile(src, dst)

    def write(self, path, lines):
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(''.join(lines))

    def edited(self, path, index, new_text):
        """Write the copy of `path` with line `index` replaced (its line ending kept); return the lines."""
        lines = list(self.text[path])
        ending = lines[index][len(lines[index].rstrip('\r\n')):]
        lines[index] = new_text + ending
        self.write(path, lines)
        return lines

    def restore(self, path):
        self.write(path, self.text[path])


def block_indices(path_lines):
    """Per block name: (start index, end index) in a file's lines, by anchor."""
    out = {}
    for name, first, last in BLOCKS:
        s = [i for i, x in enumerate(path_lines) if x.strip() == first]
        e = [i for i, x in enumerate(path_lines) if x.strip() == last]
        out[name] = (s[0], e[0])
    return out


class RealFiles(unittest.TestCase):
    def test_anchors_found_exactly_once_in_both_files(self):
        anchor, _ = compare(VERIFY, FAST)
        self.assertEqual(anchor, [], "an anchor of a copied block moved, vanished or repeated, so the drift "
                         "check cannot run. " + MESSAGE + "\n" + "\n".join(anchor))

    def test_copied_blocks_are_identical(self):
        anchor, drift = compare(VERIFY, FAST)
        self.assertEqual(anchor, [], "\n".join(anchor))
        self.assertEqual(drift, [], MESSAGE + "\n\n" + "\n\n".join(drift))

    def test_blocks_are_not_empty(self):
        # Guards the guard: a block of a few lines would make the comparison meaningless.
        for path in (VERIFY, FAST):
            lines = read_lines(path)
            for name, (s, e) in block_indices(lines).items():
                self.assertGreaterEqual(e - s + 1, 4, "%s: %s block is only %d lines" % (path, name, e - s + 1))


class SelfTest(unittest.TestCase):
    """The guard fails when it should and stays quiet when it should, on temporary copies."""

    def test_pristine_copies_pass(self):
        c = Copies(self)
        self.assertEqual(compare(c.verify, c.fast), ([], []))

    def test_one_character_inside_any_block_line_of_either_file_fails(self):
        c = Copies(self)
        misses = []
        checked = 0
        for path in (c.verify, c.fast):
            base = c.text[path]
            plain = [x.rstrip('\r\n') for x in base]
            for name, (s, e) in block_indices(plain).items():
                for i in range(s, e + 1):
                    if not plain[i].strip() or VERBOSE_PRINT.match(plain[i]):
                        continue
                    c.edited(path, i, mutate_char(plain[i]))
                    anchor, drift = compare(c.verify, c.fast)
                    c.restore(path)
                    checked += 1
                    if i in (s, e):          # an anchor line itself: must fail as a missing anchor
                        ok = bool(anchor)
                    else:                    # an interior line: must fail as a block difference
                        ok = bool(drift) and not anchor
                    if not ok:
                        misses.append("%s line %d (%s)" % (os.path.basename(path), i + 1, name))
        self.assertGreater(checked, 80)
        self.assertEqual(misses, [], "the guard did not notice a changed character at: " + "; ".join(misses))

    def test_one_character_outside_the_blocks_does_not_fail(self):
        c = Copies(self)
        wrong = []
        checked = 0
        for path in (c.verify, c.fast):
            base = c.text[path]
            plain = [x.rstrip('\r\n') for x in base]
            spans = list(block_indices(plain).values())
            for i, text in enumerate(plain):
                if not text.strip() or any(s <= i <= e for s, e in spans):
                    continue
                # Every 4th line, plus the lines that sit right next to the blocks (verbose prints, headers).
                if i % 4 and 'verbose' not in text and '----' not in text:
                    continue
                c.edited(path, i, mutate_char(text))
                result = compare(c.verify, c.fast)
                c.restore(path)
                checked += 1
                if result != ([], []):
                    wrong.append("%s line %d" % (os.path.basename(path), i + 1))
        self.assertGreater(checked, 50)
        self.assertEqual(wrong, [], "the guard failed on a change outside the copied blocks: " + "; ".join(wrong))

    def test_added_lines_outside_the_blocks_do_not_fail(self):
        c = Copies(self)
        for path in (c.verify, c.fast):
            lines = c.text[path]
            c.write(path, ['# a new comment\n'] + lines + ['\n# and another\nx = 1\n'])
            self.assertEqual(compare(c.verify, c.fast), ([], []), os.path.basename(path))
            c.restore(path)

    def test_added_line_inside_a_block_fails(self):
        c = Copies(self)
        for path in (c.verify, c.fast):
            lines = list(c.text[path])
            plain = [x.rstrip('\r\n') for x in lines]
            for name, (s, e) in block_indices(plain).items():
                mid = (s + e) // 2
                lines.insert(mid, '    x = 1\n')
                c.write(path, lines)
                anchor, drift = compare(c.verify, c.fast)
                self.assertTrue(drift and not anchor, "%s: %s" % (os.path.basename(path), name))
                lines.pop(mid)
            c.restore(path)

    def test_verbose_print_lines_are_the_known_difference(self):
        c = Copies(self)
        vlines = [x.rstrip('\r\n') for x in c.text[c.verify]]
        printed = [i for i, x in enumerate(vlines) if VERBOSE_PRINT.match(x)
                   and any(s <= i <= e for s, e in block_indices(vlines).values())]
        self.assertTrue(printed, "verify.py no longer has a verbose print inside a copied block; "
                        "if it was removed on purpose this self-test and the module docstring can be simplified")
        for i in printed:
            c.edited(c.verify, i, vlines[i].replace('print(', 'print("changed", '))
            self.assertEqual(compare(c.verify, c.fast), ([], []))
            c.restore(c.verify)
        # The same line added to the fast copy is equally harmless.
        flines = list(c.text[c.fast])
        s = block_indices([x.rstrip('\r\n') for x in flines])[BLOCKS[2][0]][0]
        flines.insert(s + 1, '        if verbose: print("extra")\n')
        c.write(c.fast, flines)
        self.assertEqual(compare(c.verify, c.fast), ([], []))

    def test_common_indentation_shift_is_accepted_but_relative_change_is_not(self):
        c = Copies(self)
        lines = list(c.text[c.fast])
        plain = [x.rstrip('\r\n') for x in lines]
        for name, (s, e) in block_indices(plain).items():
            shifted = list(lines)
            for i in range(s, e + 1):
                if plain[i].strip():
                    shifted[i] = '    ' + lines[i]
            c.write(c.fast, shifted)
            self.assertEqual(compare(c.verify, c.fast), ([], []), name + " (shift whole block)")
            part = list(lines)
            part[s + 1] = '    ' + lines[s + 1]
            c.write(c.fast, part)
            anchor, drift = compare(c.verify, c.fast)
            self.assertTrue(drift and not anchor, name + " (shift one line)")
        c.restore(c.fast)

    def test_missing_or_repeated_anchor_is_reported(self):
        c = Copies(self)
        for path in (c.verify, c.fast):
            lines = c.text[path]
            plain = [x.rstrip('\r\n') for x in lines]
            for name, first, last in BLOCKS:
                s, e = block_indices(plain)[name]
                # repeated: the first anchor appears a second time
                c.write(path, lines + ['    ' + first + '\n'])
                anchor, _ = compare(c.verify, c.fast)
                self.assertTrue(any('found 2 times' in a for a in anchor), (name, 'repeated'))
                # missing: the last anchor is gone
                c.write(path, lines[:e] + lines[e + 1:])
                anchor, _ = compare(c.verify, c.fast)
                self.assertTrue(any('found 0 times' in a for a in anchor), (name, 'missing'))
            c.restore(path)

    def test_failure_message_tells_the_maintainer_what_to_do(self):
        c = Copies(self)
        vplain = [x.rstrip('\r\n') for x in c.text[c.verify]]
        s, e = block_indices(vplain)[BLOCKS[1][0]]
        c.edited(c.verify, s + 1, mutate_char(vplain[s + 1]))
        _, drift = compare(c.verify, c.fast)
        self.assertEqual(len(drift), 1)
        self.assertIn('per-level bounds', drift[0])
        self.assertIn('--- verify.py', drift[0])
        for words in ('verify.py changed inside a block that verify_fast.py copies', 'fast walk must be updated',
                      're-reviewed (math-fable or ASTRA)', 'count toward the proof'):
            self.assertIn(words, MESSAGE)


if __name__ == '__main__':
    unittest.main()
