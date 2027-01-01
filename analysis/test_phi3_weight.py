"""The Phi_3 test in enum_q.c must use the weight mu log L, not (mu/2) log L.

Derivation: docs/reviews/bookends_A7_phi3_forced_q1.md. With the smaller weight the test reports
"Q(1) = 0 is forced" on slices where nothing has been proved. This builds enum_q and pins
the number of forced E_1 slices on three small case-B, delta = 1 cells. The counts with
the wrong weight are 5, 7 and 11, so a revert fails here.
"""
import os, re, shutil, subprocess, tempfile, unittest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'muse-resume', 'pipeline', 'enum_q.c')
PINNED = {(8, 5): 2, (9, 6): 3, (10, 8): 8}        # (t, L) -> phi3_forced_e1


@unittest.skipUnless(shutil.which('gcc'), 'needs gcc')
class Phi3Weight(unittest.TestCase):
    def test_forced_slice_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, 'enum_q')
            subprocess.run(['gcc', '-O2', '-o', exe, SRC, '-lm'], check=True)
            for (t, L), want in PINNED.items():
                env = dict(os.environ, ENUM_Q_MODE='B1', ENUM_Q_TRACE='2')
                p = subprocess.run([exe, str(t), str(L), str(4 * t - 2 - L), '2'],
                                   env=env, capture_output=True, text=True, check=True)
                got = int(re.search(r'phi3_forced_e1=(\d+)', p.stderr).group(1))
                self.assertEqual(got, want, f't={t} L={L}')


if __name__ == '__main__':
    unittest.main()
