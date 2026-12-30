"""The pinned boto3/botocore folder must be on the path before any botocore is imported.

2026-12-26: every shared piece-queue test failed at start with "boto3 is needed" and, once the
reason was logged, "No module named 'botocore.vendored'".  The worker checks its arguments
(piece_worker.check_args, which calls piece_worker.botocore_problem) before cluster/s3_queue.py
puts PISOT_AWS_LIB_DIR on the path, so botocore_problem imported the node's old system botocore
and the pinned boto3 could not load on top of it.

Two stand-in botocore folders stand for the system copy and the pinned copy; each says which it
is.  A fresh Python runs the check and then reads which one it got.

Run: python3 -m unittest analysis.test_pinned_lib_order -v
"""
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPELINE = os.path.join(REPO, 'muse-resume', 'pipeline')

CHILD = '''
import sys, types
sys.modules['q_search'] = types.ModuleType('q_search')   # piece_worker imports it; not needed here
sys.modules['evidence'] = types.ModuleType('evidence')
sys.modules['row_origin'] = types.ModuleType('row_origin')
reconcile = types.ModuleType('reconcile')
reconcile.label = lambda *a, **kw: ''
sys.modules['reconcile'] = reconcile
sys.path.insert(0, {pipeline!r})
import piece_worker
problem = piece_worker.botocore_problem()
import botocore
print(problem, botocore.WHICH)
'''


def make_botocore(root, which):
    pkg = os.path.join(root, 'botocore')
    os.makedirs(pkg)
    with open(os.path.join(pkg, '__init__.py'), 'w') as f:
        f.write(f'WHICH = {which!r}\n')
    for name in ('session', 'config'):
        with open(os.path.join(pkg, name + '.py'), 'w') as f:
            f.write('')


class PinnedLibraryComesFirst(unittest.TestCase):
    def run_child(self, pinned_dir):
        with tempfile.TemporaryDirectory() as tmp:
            system, pinned = os.path.join(tmp, 'system'), os.path.join(tmp, 'pinned')
            make_botocore(system, 'system')
            make_botocore(pinned, 'pinned')
            env = {k: v for k, v in os.environ.items() if k not in ('PISOT_AWS_LIB_DIR', 'PYTHONPATH')}
            env['PYTHONPATH'] = system                  # where the node's apt botocore would be
            if pinned_dir:
                env['PISOT_AWS_LIB_DIR'] = pinned
            p = subprocess.run([sys.executable, '-c', CHILD.format(pipeline=PIPELINE)],
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout.split()

    def test_the_pinned_botocore_is_the_one_imported_by_the_check(self):
        self.assertEqual(self.run_child(True), ['None', 'pinned'])

    def test_without_a_pinned_folder_the_system_one_is_used_as_before(self):
        self.assertEqual(self.run_child(False), ['None', 'system'])


if __name__ == '__main__':
    unittest.main()
