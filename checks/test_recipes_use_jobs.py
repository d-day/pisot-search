"""The recipes in the certificate-search READMEs start work as jobs, and name programs that exist.

  python3 -m unittest checks.test_recipes_use_jobs -v

A recipe that says "run this on a node over SSH" is a side door: the run shows nothing on the
dashboard but `unmanaged activity`. So the code blocks of these files may not call the old
by-hand scripts, and every `job.py start ... --program PATH` in them must name a file that is in
the repository, so a recipe cannot rot into a command that every node refuses.
Only the Python standard library is used.
"""
import os
import re
import shlex
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RECIPE_FILES = (
    'analysis/root_coordinate_cuts/ops/README.md',
    'analysis/root_coordinate_cuts/ops/jobs.md',
    'rust/certsearch/README.md',
    'rust/certcheck/README.md',
)

# The old by-hand scripts. Naming them in prose, as history, is fine; running them in a code block is not.
OLD_ROUTE = re.compile(r'(?<![\w/.-])(?:bash\s+|\./|[\w./-]*/)?'
                       r'(?:node_do|q|put|getfile|finish_node)\.sh\b|deploy\.sh')


def code_blocks(path):
    """The fenced code blocks of a Markdown file, as lists of (line number, text)."""
    with open(os.path.join(REPO, path), encoding='utf-8') as f:
        lines = f.read().splitlines()
    blocks, current = [], None
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith('```'):
            if current is None:
                current = []
            else:
                blocks.append(current)
                current = None
        elif current is not None:
            current.append((n, line))
    return blocks


def commands(block):
    """Lines of a block with backslash continuations joined: (first line number, command)."""
    out, text, first = [], '', None
    for n, line in block:
        if first is None:
            first = n
        if line.rstrip().endswith('\\'):
            text += line.rstrip()[:-1] + ' '
            continue
        out.append((first, text + line))
        text, first = '', None
    if text:
        out.append((first, text))
    return out


def start_commands(path):
    """Every `job.py start ...` command in the file's code blocks: (line, argument list)."""
    found = []
    for block in code_blocks(path):
        for n, cmd in commands(block):
            cmd = cmd.split('#')[0] if cmd.count('"') % 2 == 0 and ' # ' in cmd else cmd
            if 'job.py start' in cmd:
                try:
                    words = shlex.split(cmd.split('job.py start', 1)[1])
                except ValueError:
                    words = []
                found.append((n, words))
    return found


def program_problem(words):
    """None when the recipe's --program is a file in the repository (or is a placeholder), else why not."""
    def option(name):
        return words[words.index(name) + 1] if name in words and words.index(name) + 1 < len(words) else None
    program, workdir = option('--program'), option('--workdir') or '.'
    if program is None:
        return None
    first = program.split()[0]
    if re.search(r'[A-Z]{3,}', workdir) or re.search(r'[A-Z]{3,}', first) or '{' in first:
        return None                                         # a placeholder such as WORKDIR or PROGRAM
    path = os.path.join(REPO, workdir, first)
    return None if os.path.isfile(path) else f'{workdir}/{first} is not a file in the repository'


class RecipesUseJobs(unittest.TestCase):
    def test_no_code_block_calls_the_old_by_hand_scripts(self):
        for path in RECIPE_FILES:
            for block in code_blocks(path):
                for n, line in block:
                    with self.subTest(file=path, line=n):
                        self.assertIsNone(OLD_ROUTE.search(line),
                                          f'{path}:{n} runs an old by-hand script; start a job instead: {line.strip()}')

    def test_every_program_a_recipe_names_is_in_the_repository(self):
        seen = 0
        for path in RECIPE_FILES:
            for n, words in start_commands(path):
                seen += 1
                with self.subTest(file=path, line=n):
                    self.assertIsNone(program_problem(words), f'{path}:{n}')
        self.assertGreaterEqual(seen, 5, 'found too few recipes: has the layout of the files changed?')

    def test_the_check_notices_a_program_that_is_not_there(self):
        good = ['x-1', '--workdir', 'rust/certsearch', '--program', 'suite.py {out} --workers {workers}']
        self.assertIsNone(program_problem(good))
        self.assertIsNone(program_problem(['x', '--workdir', 'WORKDIR', '--program', 'PROGRAM ARGS']))
        self.assertIsNone(program_problem(['x', '--certs', '/data/c', '--node', 'n1']))      # no program: nothing to check
        self.assertIn('not a file', program_problem(['x', '--workdir', 'rust/certsearch', '--program', 'nope.py {out}']))
        self.assertIn('not a file', program_problem(['x', '--program', 'rust/certsearch/suite.py/x.py']))

    def test_the_scan_sees_the_forms_it_claims_to(self):
        for text in ('./node_do.sh gcs-cent1 up setup_node.sh', 'bash analysis/root_coordinate_cuts/ops/q.sh c s',
                     'bash rust/certsearch/deploy.sh <cluster>', '../ops/put.sh n', 'getfile.sh c /r /l',
                     'bash ops/finish_node.sh CLUSTER NAME'):
            with self.subTest(text=text):
                self.assertTrue(OLD_ROUTE.search(text))
        for text in ('python3 cluster/ops/job.py start x --program "suite.py {out}"', 'python3 cluster/ops/job.py wait x',
                     'cd rust/certsearch && cargo build --release'):
            with self.subTest(text=text):
                self.assertIsNone(OLD_ROUTE.search(text))

    def test_a_recipe_with_a_trailing_comment_and_continued_lines_is_read_whole(self):
        block = [(1, 'python3 cluster/ops/job.py start a-1 --code runs/a-1 \\'),
                 (2, '    --workdir rust/certsearch --program "suite.py {out}" \\'),
                 (3, '    --what "..."   # plain English')]
        (n, cmd), = commands(block)
        self.assertEqual(n, 1)
        self.assertIn('--program "suite.py {out}"', cmd)


if __name__ == '__main__':
    unittest.main()
