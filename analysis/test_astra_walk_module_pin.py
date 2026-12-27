"""verify_fast must refuse to run against a verify.py that is not the one next to it:
python -m unittest discover -s analysis -p test_astra_walk_module_pin.py

verify_fast does "import verify", which takes the first verify.py on sys.path. The repository holds a second one
(muse-resume/handoff_verify/herglotz/verify.py). Each case runs in a fresh subprocess so no module cache hides a mistake.
(a) the normal path imports and the reference is analysis/astra/verify.py;
(b) a decoy verify.py placed ahead of analysis/astra makes the import raise ImportError naming both files;
(c) the same with the herglotz folder ahead (skipped if that folder is absent).
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ASTRA = os.path.join(HERE, 'astra')
HERGLOTZ = os.path.join(REPO, 'muse-resume', 'handoff_verify', 'herglotz')

# argv[1:] are the folders to put on sys.path, first one wins; prints the result as one line.
PROBE = r'''
import os, sys
sys.path[:0] = sys.argv[1:]
try:
    import verify_fast
except ImportError as e:
    print("IMPORTERROR " + str(e))
else:
    print("OK " + verify_fast._ref.__file__ + " | " + verify_fast.__file__)
'''


def run_probe(*folders):
    # -I would drop PYTHONPATH and the script directory; the probe sets sys.path itself.
    r = subprocess.run([sys.executable, '-c', PROBE] + list(folders),
                       capture_output=True, text=True, cwd=tempfile.gettempdir(), timeout=120)
    # the herglotz verify.py prints a long report while it is imported; only the probe's last line counts
    lines = r.stdout.strip().splitlines()
    return r.returncode, (lines[-1] if lines else ''), r.stderr.strip()


class ModulePin(unittest.TestCase):
    def setUp(self):
        code, out, err = run_probe(ASTRA)
        if 'mpmath' in err or 'ModuleNotFoundError' in err:
            self.skipTest('verify_fast cannot be imported here (missing module): ' + err.splitlines()[-1])

    def test_normal_import_uses_neighbour(self):
        code, out, err = run_probe(ASTRA)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith('OK '), out + err)
        ref, fast = out[3:].split(' | ')
        self.assertTrue(os.path.samefile(os.path.dirname(ref), os.path.dirname(fast)))
        self.assertTrue(os.path.samefile(os.path.dirname(ref), ASTRA))
        self.assertEqual(os.path.basename(ref).lower().replace('.pyc', '.py'), 'verify.py')

    def _assert_refused(self, decoy_dir):
        decoy = os.path.join(decoy_dir, 'verify.py')
        code, out, err = run_probe(decoy_dir, ASTRA)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith('IMPORTERROR '), 'expected ImportError, got: ' + out + err)
        self.assertIn(decoy, out)
        self.assertIn(os.path.join(ASTRA, 'verify_fast.py'), out)

    def test_decoy_verify_ahead_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'verify.py'), 'w') as f:
                # the names verify_fast imports from the reference, so only the pin can stop it
                f.write('det = resultant = mul = lift = divlin = check = None\n')
            self._assert_refused(d)

    def test_herglotz_verify_ahead_is_refused(self):
        if not os.path.isfile(os.path.join(HERGLOTZ, 'verify.py')):
            self.skipTest('muse-resume/handoff_verify/herglotz/verify.py is absent here')
        code, out, err = run_probe(HERGLOTZ, ASTRA)
        self.assertEqual(code, 0, err)
        # that file may itself fail to provide the names verify_fast imports; either way it must not run
        self.assertTrue(out.startswith('IMPORTERROR '), 'expected ImportError, got: ' + out + err)
        self.assertNotIn('OK ', out)


if __name__ == '__main__':
    unittest.main()
