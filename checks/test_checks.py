"""Tests for the repository checks. Synthetic data only; no real identifiers."""
import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_docs, check_results, check_secrets

FAKE_AWS_KEY = 'AKIA' + 'ABCDEFGHIJKLMNOP'           # split so this file never matches itself
FAKE_GH = 'ghp_' + 'a' * 18 + 'B' * 18
FAKE_INSTANCE = 'i-0' + '9a8b7c6d5e4f3a2b'


class Secrets(unittest.TestCase):
    def names(self, text, allow=frozenset()):
        return [n for n, _ in check_secrets.scan_line(text, allow)]

    def test_flags_keys_and_tokens(self):
        self.assertIn('AWS access key ID', self.names(f'key = {FAKE_AWS_KEY}'))
        self.assertIn('GitHub token', self.names(f'token: {FAKE_GH}'))
        self.assertIn('private key block', self.names('-----BEGIN OPENSSH ' + 'PRIVATE KEY-----'))
        self.assertIn('Anthropic/OpenAI API key', self.names('sk-ant-' + 'x' * 40))

    def test_instance_ids_and_placeholders(self):
        self.assertIn('EC2 instance ID', self.names(f'AWS_NODE_ID={FAKE_INSTANCE}'))
        for ph in ('i-0123456789abcdef0', 'i-' + '0' * 17, 'i-' + 'f' * 17):
            self.assertEqual(self.names(f'AWS_NODE_ID={ph}'), [], ph)

    def test_account_ids_only_in_context(self):
        acct = '1' + '2' * 11
        self.assertIn('AWS account ID', self.names(f'arn:aws:iam::{acct}:role/x'))
        self.assertIn('AWS account ID', self.names(f'https://bucket-{acct}.s3.us-east-2.amazonaws.com/a'))
        self.assertEqual(self.names(f'nodes_total={acct}'), [])     # big numbers are not IDs

    def test_ntfy_literal_vs_variable(self):
        self.assertIn('ntfy topic', self.names('curl https://ntfy' + '.sh/my-private-topic'))
        self.assertIn('ntfy topic', self.names('NTFY_' + 'TOPIC="${NTFY_TOPIC:-mytopic}"'))
        self.assertEqual(self.names("url='https://ntfy.sh/'+sys.argv[1]"), [])
        self.assertEqual(self.names('NTFY_TOPIC=$NTFY_TOPIC'), [])

    def test_allowlist_by_hash(self):
        s = '-' + '3' * 12 + '.s3.'
        self.assertEqual(self.names(f'https://b{s}x', {check_secrets.sha(s)}), [])

    def test_forbidden_files(self):
        self.assertTrue(check_secrets.forbidden('cluster/ops/clusters/aws-east1.env'))
        self.assertFalse(check_secrets.forbidden('cluster/ops/clusters/aws-east1.env.example'))
        self.assertTrue(check_secrets.forbidden('keys/node.pem'))


def row(case='B', t=12, delta=1, L=4, surv=((2, -3, 1),), **extra):
    r = {'case': case, 't': t, 'delta': delta, 'L': L, 'Q_count': len(surv),
         'survivors': [{'Q': list(q)} for q in surv]}
    r.update(extra)
    return json.dumps(r)


class Results(unittest.TestCase):
    def test_clean_ledger(self):
        rows, problems = check_results.parse('\n'.join([row(L=4), row(L=5)]) + '\n')
        self.assertEqual(problems, [])
        self.assertEqual(len(rows), 2)

    def test_hand_edit_and_duplicates(self):
        hand = row().replace(', ', ',', 1)
        _, problems = check_results.parse('\n'.join([hand, row(L=5), row(L=5)]))
        msgs = ' '.join(m for _, m in problems)
        self.assertIn('json.dumps', msgs)
        self.assertIn('duplicate task', msgs)

    def test_removed_row_and_changed_survivors(self):
        base, _ = check_results.parse('\n'.join([row(L=4), row(L=5)]))
        head, _ = check_results.parse(row(L=4, surv=((9, 9),)))
        errors, _ = check_results.compare(base, head)
        msgs = ' '.join(m for _, m in errors)
        self.assertIn('removed', msgs)
        self.assertIn('survivor set', msgs)

    def test_appended_rows_and_metadata_changes_pass(self):
        base, _ = check_results.parse(row(L=4))
        head, _ = check_results.parse('\n'.join([row(L=4, elapsed=3.0), row(L=6)]))
        errors, notes = check_results.compare(base, head)
        self.assertEqual(errors, [])
        self.assertEqual(len(notes), 1)


class Docs(unittest.TestCase):
    def write(self, text, name='doc.md'):
        d = tempfile.mkdtemp()
        p = os.path.join(d, name)
        open(p, 'w', encoding='utf-8').write(text)
        return p

    def test_long_paragraph_warns(self):
        long = ' '.join(['One sentence here.'] * 4)
        self.assertEqual(len(check_docs.check_file(self.write(long + '\n'))), 1)

    def test_lists_code_tables_maths_skipped(self):
        long = ' '.join(['word'] * 80)
        text = f'- {long}\n\n| {long} |\n\n```\n{long}\n```\n\n$$\n{long}\n$$\n\n# {long}\n'
        self.assertEqual(check_docs.check_file(self.write(text)), [])

    def test_abbreviations_and_decimals_not_sentences(self):
        s, _ = check_docs.measure('Use e.g. v0.8 and 1.5 s, i.e. fast. Then stop.')
        self.assertEqual(s, 2)

    def test_opt_out_and_exempt_paths(self):
        long = ' '.join(['One sentence here.'] * 4)
        self.assertEqual(check_docs.check_file(self.write(check_docs.OFF + '\n\n' + long)), [])
        self.assertTrue(check_docs.exempt('docs/archive/old.md'))
        self.assertFalse(check_docs.exempt('docs/NEW.md'))


@unittest.skipUnless(subprocess.run(['git', '--version'], capture_output=True).returncode == 0, 'needs git')
class EndToEnd(unittest.TestCase):
    """Run the scanners against a throwaway git repository."""
    def setUp(self):
        self.old = os.getcwd()
        self.d = tempfile.mkdtemp()
        os.chdir(self.d)
        for c in (['init', '-q', '-b', 'main'], ['config', 'user.email', 't@example.invalid'],
                  ['config', 'user.name', 't']):
            subprocess.run(['git', *c], check=True)
        os.makedirs('muse-resume/pipeline')
        open(check_results.PATH, 'w').write(row(L=4) + '\n')
        open('notes.md', 'w').write('Short.\n')
        self.commit('base')

    def tearDown(self):
        os.chdir(self.old)

    def commit(self, msg):
        subprocess.run(['git', 'add', '-A'], check=True)
        subprocess.run(['git', 'commit', '-q', '-m', msg], check=True)

    def test_clean_change_passes(self):
        open('notes.md', 'a').write('\nAnother short line.\n')
        with open(check_results.PATH, 'a') as f:
            f.write(row(L=5) + '\n')
        self.commit('ok')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)
        self.assertEqual(check_docs.main(['--base', 'HEAD~1']), 0)

    def test_secret_and_lost_row_fail(self):
        open('notes.md', 'a').write(f'\nkey {FAKE_AWS_KEY}\n')
        open(check_results.PATH, 'w').write(row(L=5) + '\n')
        self.commit('bad')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 1)
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_old_secret_not_reported_as_new(self):
        open('old.sh', 'w').write(f'ID={FAKE_INSTANCE}\n')
        self.commit('old')
        open('notes.md', 'a').write('\nUnrelated.\n')
        self.commit('new')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)


if __name__ == '__main__':
    unittest.main()
