"""Tests for the repository checks. Synthetic data only; no real identifiers."""
import contextlib, gzip, io, json, os, re, shlex, shutil, subprocess, sys, tempfile, unittest, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_docs, check_results, check_secrets, check_survivors
import row_origin                       # check_results puts muse-resume/pipeline on the path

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

    def test_disk_ids_and_placeholders(self):
        # Built from parts so this file does not hold anything that looks like a real id.
        snap, vol = 'snap' + '-' + '0a1b2c3d4e5f60718', 'vol' + '-' + '0a1b2c3d4e5f60718'
        ocid = 'ocid1.' + 'bootvolume.oc1.iad.' + 'a' * 30
        self.assertIn('EBS snapshot or volume ID', self.names(f'keep {snap} until'))
        self.assertIn('EBS snapshot or volume ID', self.names(f'volume: {vol}'))
        self.assertIn('Oracle resource ID (OCID)', self.names(f'disk {ocid}'))
        for ph in ('snap-0123456789abcdef0', 'vol-' + '0' * 17, 'snap-' + 'f' * 17):
            self.assertEqual(self.names(f'id={ph}'), [], ph)
        self.assertEqual(self.names('ocid1.tenancy.oc1..aaaaaaaaexampleexampleexample'), [])   # placeholder
        self.assertEqual(self.names('alias aws-e1-unwind, 30 GB'), [])      # aliases are fine

    def test_disk_id_file_is_never_committable(self):
        self.assertTrue(check_secrets.forbidden('docs/disk_ids.local.json'))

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

    def test_bark_literal_vs_variable(self):
        self.assertIn('Bark key', self.names('curl https://api.day' + '.app/AbCdEfGh12345678/x'))
        self.assertIn('Bark key', self.names('PISOT_BARK_' + 'KEY="${PISOT_BARK_KEY:-AbCdEfGh1234}"'))
        self.assertEqual(self.names('https://api.day.app/push'), [])
        self.assertEqual(self.names('PISOT_BARK_KEY=$PISOT_BARK_KEY'), [])
        self.assertEqual(self.names('PISOT_BARK_KEY='), [])

    def test_allowlist_by_hash(self):
        s = '-' + '3' * 12 + '.s3.'
        self.assertEqual(self.names(f'https://b{s}x', {check_secrets.sha(s)}), [])

    def test_forbidden_files(self):
        self.assertTrue(check_secrets.forbidden('cluster/ops/clusters/aws-east1.env'))
        self.assertFalse(check_secrets.forbidden('cluster/ops/clusters/aws-east1.env.example'))
        self.assertTrue(check_secrets.forbidden('keys/node.pem'))


def make_zip(members):
    """In-memory zip from {name: str or bytes}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


class SecretsInZips(unittest.TestCase):
    def scan(self, data):
        return check_secrets.scan_zip(data, 'a.zip', frozenset())

    def test_finds_a_key_inside_a_zip_with_its_location(self):
        found, problems = self.scan(make_zip({'d/n.txt': f'ok\nkey = {FAKE_AWS_KEY}\n'}))
        self.assertEqual([(m, ln, r) for m, ln, r, _ in found], [('a.zip!d/n.txt', 2, 'AWS access key ID')])
        self.assertEqual(problems, [])

    def test_clean_zip_passes(self):
        self.assertEqual(self.scan(make_zip({'n.txt': 'nothing here\n', 'b.bin': bytes(range(256))})), ([], []))

    def test_finds_a_key_in_a_zip_inside_a_zip(self):
        inner = make_zip({'x.txt': FAKE_GH})
        found, _ = self.scan(make_zip({'inner.zip': inner}))
        self.assertEqual([(m, r) for m, _, r, _ in found], [('a.zip!inner.zip!x.txt', 'GitHub token')])

    def test_forbidden_name_inside_a_zip_is_a_problem(self):
        _, problems = self.scan(make_zip({'keys/node.pem': 'x'}))
        self.assertEqual(len(problems), 1)
        self.assertIn('never be committed', problems[0][1])

    def test_unreadable_and_oversize_are_not_a_pass(self):
        _, problems = self.scan(b'this is not a zip')
        self.assertIn('not scanned', problems[0][1])
        old = check_secrets.MAX_MEMBER
        check_secrets.MAX_MEMBER = 10
        try:
            _, problems = self.scan(make_zip({'big.txt': 'x' * 100}))
        finally:
            check_secrets.MAX_MEMBER = old
        self.assertIn('over the scan limit', problems[0][1])

    def test_too_deeply_nested_is_a_problem(self):
        data = make_zip({'x.txt': 'ok'})
        for _ in range(check_secrets.MAX_DEPTH):
            data = make_zip({'n.zip': data})
        _, problems = self.scan(data)
        self.assertTrue(any('nested' in m for _, m in problems))

    def test_zip_root_names(self):
        self.assertEqual(check_secrets.zip_root('r/a.zip'), 'r/a.zip')
        self.assertEqual(check_secrets.zip_root('r/a.zip.part002'), 'r/a.zip')
        self.assertIsNone(check_secrets.zip_root('r/a.zip.bak'))
        self.assertIsNone(check_secrets.zip_root('r/a.txt'))


def row(case='B', t=12, delta=1, L=4, surv=((2, -3, 1),), **extra):
    r = {'case': case, 't': t, 'delta': delta, 'L': L, 'Q_count': len(surv),
         'survivors': [{'Q': list(q)} for q in surv]}
    r.update(extra)
    return json.dumps(r)


PROOF_ORIGIN = {'v': 1, 'mode': 'proof', 'run': '', 'git_sha': 'abc123', 'table': '',
                'region': '', 'namespace': ''}
TEST_ORIGIN = dict(PROOF_ORIGIN, mode='test', run='some-test-1')


def row_o(origin=PROOF_ORIGIN, **kw):
    """A ledger line that carries an origin: what a current worker writes for a new row."""
    return row(origin=origin, **kw)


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


def archive(text, name, root=check_results.ARCHIVE):
    """Write one archived cell file, as cluster/ledger_archive.py does."""
    t = name.split('_')[1]
    path = f'{root}/t{t}/{name}.json.gz'
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(gzip.compress(text.encode('utf-8'), mtime=0))
    return path


class Archive(unittest.TestCase):
    def setUp(self):
        self.root = os.path.join(tempfile.mkdtemp(), 'ledger')

    def msgs(self, head=()):
        rows, _ = check_results.parse('\n'.join(head))
        problems, _ = check_results.check_archive(rows, self.root)
        return ' '.join(m for _, m in problems)

    def test_good_cell_passes(self):
        archive(row(L=5) + '\n', 'B_12_d1_L5', self.root)
        self.assertEqual(self.msgs([row(L=4)]), '')

    def test_wrong_name_hand_edit_and_overlap(self):
        archive(row(L=5) + '\n', 'B_12_d1_L6', self.root)                    # wrong file name
        archive(row(L=7).replace(', ', ',', 1), 'B_12_d1_L7', self.root)     # hand edit
        archive(row(L=4), 'B_12_d1_L4', self.root)                           # also in the main file
        archive(row(L=8) + '\n' + row(L=9), 'B_12_d1_L8', self.root)         # two lines
        with open(f'{self.root}/t12/B_12_d1_L9.json.gz', 'wb') as f:
            f.write(b'not gzip')
        m = self.msgs([row(L=4)])
        for want in ('belongs in', 'json.dumps', 'also in', 'exactly one', 'gzip'):
            self.assertIn(want, m)


class SlimArchive(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(HERE, '..', 'cluster'))
        import ledger_archive
        self.la = ledger_archive
        self.tmp = tempfile.mkdtemp()
        self.rec = {'case': 'B', 't': 1, 'delta': 0, 'L': 2, 'd': 4, 'Q_count': 2, 'extra': 'kept',
                    'origin': PROOF_ORIGIN,
                    'survivors': [{'Q': [2, -3], 'A_coeffs_asc': [2, 1, 2], 'F0': 1.5, 'LB': 1.0, 'lll_status': 'EMPTY'},
                                  {'Q': [2, -4], 'A_coeffs_asc': [2, 0, 2], 'F0': 1.5, 'LB': 1.0, 'lll_status': 'EMPTY'}]}

    def test_slim_record_drops_only_the_named_field_and_marks_the_row(self):
        out = self.la.slim_record(self.rec)
        self.assertEqual(out['slim'], ['A_coeffs_asc'])
        self.assertEqual([list(s) for s in out['survivors']], [['Q', 'F0', 'LB', 'lll_status']] * 2)
        self.assertEqual({k: v for k, v in out.items() if k not in ('slim', 'survivors')},
                         {k: v for k, v in self.rec.items() if k != 'survivors'})
        self.assertIn('A_coeffs_asc', self.rec['survivors'][0])           # the input is not changed
        self.assertEqual(self.la.slim_record(out)['slim'], ['A_coeffs_asc'])  # twice is the same

    def test_add_slim_writes_one_marked_file_the_checks_accept(self):
        src = os.path.join(self.tmp, 'done.json')
        with open(src, 'w') as f:
            json.dump(self.rec, f)
        ledger, archive = os.path.join(self.tmp, 'q.jsonl'), os.path.join(self.tmp, 'ledger')
        open(ledger, 'w').close()
        self.assertEqual(self.la.add([src], ledger, archive, slim=True), 0)
        path = self.la.archive_path(('B', 1, 0, 2), archive)
        got = self.la.read_record(path)
        self.assertEqual(got, self.la.slim_record(self.rec))
        self.assertEqual(self.la.read_text(path), json.dumps(got))      # the one-line rule check_results enforces
        self.assertEqual([p for p in check_survivors.check_row(got)[0] if 'ceiling' not in p], [])
        self.assertEqual(self.la.add([src], ledger, archive, slim=True), 0)   # same record again: already archived
        self.assertEqual(self.la.add([src], ledger, archive), 1)              # a full record differs: refused


class ArchiveSummaries(unittest.TestCase):
    def setUp(self):
        self.root = os.path.join(tempfile.mkdtemp(), 'ledger')

    def test_a_cell_file_without_a_summary_is_reported(self):
        archive(row(L=5) + '\n', 'B_12_d1_L5', self.root)
        archive(row(L=6) + '\n', 'B_12_d1_L6', self.root)
        open(f'{self.root}/t12/B_12_d1_L5.compact.json', 'w').write('{}')
        got = check_results.check_summaries(self.root)
        self.assertEqual(len(got), 1)
        self.assertIn('B_12_d1_L6.json.gz', got[0][0])
        self.assertIn('summary', got[0][1])

    def test_summary_files_are_not_cell_files(self):
        archive(row(L=5) + '\n', 'B_12_d1_L5', self.root)
        open(f'{self.root}/t12/B_12_d1_L5.compact.json', 'w').write('{}')
        self.assertEqual(check_results.check_summaries(self.root), [])
        self.assertEqual(len(check_results.archive_files(self.root)), 1)


class Survivors(unittest.TestCase):
    # Worked by hand. t=1, Q = 2y - 3: A = 2(z+1)^2 - 3z = 2z^2 + z + 2; delta=1 times (z+1).
    GOOD = {0: [2, 1, 2], 1: [2, 3, 3, 2]}

    def row(self, delta=0, statuses=('EMPTY',), **change):
        s = {'Q': [2, -3], 'A_coeffs_asc': self.GOOD[delta], 'F0': 1.5, 'LB': 1.0}
        s.update(change)
        # d = 4 + delta. Case B at t=1, L=2 has no positive ceiling, so problems() drops that.
        return {'case': 'B', 't': 1, 'delta': delta, 'L': 2, 'd': 4 + delta,
                'survivors': [dict(s, lll_status=st) for st in statuses]}

    def problems(self, r):
        return [p for p in check_survivors.check_row(r)[0] if 'ceiling' not in p]

    def test_hand_worked_polynomials_pass(self):
        for delta in (0, 1):
            self.assertEqual(self.problems(self.row(delta)), [], delta)
        # t=2, Q = y^2 - 5y + 7: (z+1)^4 - 5z(z+1)^2 + 7z^2 = z^4 - z^3 + 3z^2 - z + 1
        self.assertTrue(check_survivors.matches([1, -5, 7], [1, -1, 3, -1, 1], 0))

    def test_any_changed_coefficient_is_caught(self):
        A = [1, -1, 3, -1, 1]
        for i in range(5):
            for step in (1, -1, 10 ** 30):
                wrong = A[:i] + [A[i] + step] + A[i + 1:]
                self.assertFalse(check_survivors.matches([1, -5, 7], wrong, 0), (i, step))
        self.assertFalse(check_survivors.matches([1, -5, 7], A + [0], 0))
        self.assertIn('A_coeffs_asc', self.problems(self.row(A_coeffs_asc=[2, 2, 2]))[0])
        self.assertIn('A_coeffs_asc', self.problems(self.row(A_coeffs_asc=None))[0])

    def test_slim_row_may_leave_out_a_coeffs_asc_and_only_then(self):
        def slim(r, marks=('A_coeffs_asc',)):
            r = dict(r, slim=list(marks))
            r['survivors'] = [{k: v for k, v in s.items() if k != 'A_coeffs_asc'} for s in r['survivors']]
            return r
        for delta in (0, 1):
            self.assertEqual(self.problems(slim(self.row(delta))), [], delta)
        self.assertIn('A_coeffs_asc', self.problems(slim(self.row(), marks=()))[0])      # left out, not marked
        self.assertIn('A_coeffs_asc', self.problems(slim(self.row(), marks=('F0',)))[0])  # marked for another field
        marked_but_present = dict(self.row(A_coeffs_asc=[2, 2, 2]), slim=['A_coeffs_asc'])
        self.assertIn('A_coeffs_asc', self.problems(marked_but_present)[0])              # a stored copy is still checked
        self.assertEqual(self.problems(dict(self.row(), slim=['A_coeffs_asc'])), [])     # a correct stored copy passes
        self.assertTrue(any('leading' in p for p in self.problems(slim(self.row(Q=[3, -3])))))  # other checks still run

    def test_row_and_status_rules(self):
        for change, text in (({'LB': 2.0}, 'LB'), ({'LB': float('nan')}, 'LB'), ({'F0': None}, 'LB'),
                             ({'Q': [3, -3]}, 'leading'), ({'Q': [2, -3, 1]}, 'integers'),
                             ({'Q': [2, -3.0]}, 'integers'),
                             ({'pisot_solutions': [1]}, 'EMPTY with')):
            self.assertTrue(any(text in p for p in self.problems(self.row(**change))), change)
        self.assertIn('FOUND without', self.problems(self.row(statuses=('FOUND',)))[0])
        self.assertIn('unknown', self.problems(self.row(statuses=('DONE',)))[0])
        self.assertIn('degree', self.problems(dict(self.row(), d=9))[0])
        self.assertIn('ceiling', check_survivors.check_row(dict(self.row(1), L=2))[0][0])
        self.assertTrue(check_survivors.check_row([])[0] and check_survivors.check_row({})[0])

    def test_the_provenance_of_another_walk_must_be_complete(self):
        good = {'engine': 'fast', 'source': {'verify.py': '3526faee1f1d', 'verify_fast.py': 'f3d723c90b1c'}, 'calls': 1,
                'fallbacks': 0, 'method': 'lll', 'caps': {'walk': 2000, 'late': 0, 'lll': 1000000}}
        self.assertEqual(self.problems(self.row(astra_walk=good, lll_method='lll')), [])
        for bad in (None, {}, dict(good, engine='python'), dict(good, source={}), dict(good, fallbacks=None),
                    dict(good, source={'verify.py': '3526faee1f1d'}), dict(good, method='astra_exact'),
                    {k: v for k, v in good.items() if k != 'calls'}):
            self.assertIn('astra_walk', self.problems(self.row(astra_walk=bad, lll_method='lll'))[0])
        held = dict(good, unresolved=[{'cap': 2000}], method='astra_unresolved')
        self.assertEqual(self.problems(self.row(statuses=('BUDGET_EXCEEDED',), astra_walk=held,
                                                lll_method='astra_unresolved')), [])
        self.assertIn('unresolved', ' '.join(self.problems(self.row(astra_walk=held))))
        self.assertIn('undecided', ' '.join(self.problems(self.row(lll_method='astra_unresolved'))))

    def test_repeats_are_notes_unless_they_disagree(self):
        r = self.row(statuses=('EMPTY', 'EMPTY', 'BUDGET_EXCEEDED', None))
        _, repeats, undecided = check_survivors.check_row(r)
        self.assertEqual((self.problems(r), repeats, undecided), ([], 3, 2))
        r = self.row(statuses=('EMPTY', None, 'FOUND'), )
        r['survivors'][2]['pisot_solutions'] = [1]
        self.assertEqual(self.problems(r), ['survivor 2: EMPTY in one copy of this Q, FOUND in another'])

    def test_exit_codes(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, 'ledger.jsonl')
        arch = os.path.join(d, 'no-archive')
        self.assertEqual(check_survivors.main(['--ledger', p, '--archive', arch]), 1)  # nothing checked
        good = {'case': 'B', 't': 2, 'delta': 0, 'L': 1, 'd': 6, 'survivors': [
            {'Q': [1, -5, 7], 'A_coeffs_asc': [1, -1, 3, -1, 1], 'F0': 1.5, 'LB': 1.0,
             'lll_status': 'EMPTY'}]}
        for text, code in ((json.dumps(good) + '\n', 0), (json.dumps(good) + '\n{"case"\n', 1),
                           (json.dumps(dict(good, d=7)) + '\n', 1)):
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text)
            self.assertEqual(check_survivors.main(['--ledger', p, '--archive', arch]), code, text)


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
        text = f'- {long}\n\n| A | B |\n|---|---|\n| x | y |\n\n```\n{long}\n```\n\n$$\n{long}\n$$\n\n# {long}\n'
        self.assertEqual(check_docs.check_file(self.write(text)), [])

    def test_abbreviations_and_decimals_not_sentences(self):
        s, _ = check_docs.measure('Use e.g. v0.8 and 1.5 s, i.e. fast. Then stop.')
        self.assertEqual(s, 2)

    def test_table_shape_warns(self):
        wide = '| A | B | C | D |\n|---|---|---|---|\n| 1 | 2 | 3 | 4 |\n'
        self.assertEqual(len(check_docs.check_file(self.write(wide))), 1)
        long_head = '| A very long header | B |\n|---|---|\n| 1 | 2 |\n'
        self.assertEqual(len(check_docs.check_file(self.write(long_head))), 1)
        long_cell = '| A | B |\n|---|---|\n| one two three four five six seven | 2 |\n'
        self.assertEqual(len(check_docs.check_file(self.write(long_cell))), 1)
        ok = '| A | B |\n|---|---|\n| short cell | 2 |\n'
        self.assertEqual(check_docs.check_file(self.write(ok)), [])

    def test_section_opening_and_plain_label_warn(self):
        no_prose = '## Things\n\n| A | B |\n|---|---|\n| 1 | 2 |\n'
        self.assertEqual(len(check_docs.check_file(self.write(no_prose))), 1)
        prose = '## Things\n\nThese things matter here.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n'
        self.assertEqual(check_docs.check_file(self.write(prose)), [])
        labelled = 'Plain English: short version.\n'
        self.assertEqual(len(check_docs.check_file(self.write(labelled))), 1)

    def test_opt_out_and_exempt_paths(self):
        long = ' '.join(['One sentence here.'] * 4)
        self.assertEqual(check_docs.check_file(self.write(check_docs.OFF + '\n\n' + long)), [])
        self.assertTrue(check_docs.exempt('certificates/old.md'))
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
            f.write(row_o(L=5) + '\n')
        self.commit('ok')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)
        self.assertEqual(check_docs.main(['--base', 'HEAD~1']), 0)

    def append_row(self, line):
        with open(check_results.PATH, 'a') as f:
            f.write(line + '\n')
        self.commit('add a row')

    def test_new_row_without_origin_fails_and_old_rows_are_not_asked(self):
        self.append_row(row(L=5))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)       # new, no origin
        self.append_row(row_o(L=6))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)       # L=4 and L=5 are old now

    def test_new_row_with_a_proof_origin_naming_no_commit_fails(self):
        self.append_row(row_o(dict(PROOF_ORIGIN, git_sha=''), L=5))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_a_test_origin_passes_only_when_its_run_is_approved(self):
        self.append_row(row_o(TEST_ORIGIN, L=5))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)       # nothing approved
        os.makedirs('checks', exist_ok=True)
        with open(row_origin.APPROVED, 'w') as f:
            json.dump({'runs': {'some-test-1': 'reviewed by hand'}}, f)
        self.commit('approve the run')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)

    def test_an_exception_excuses_a_missing_origin_but_never_a_test_run(self):
        os.makedirs('checks', exist_ok=True)
        with open(row_origin.EXCEPTIONS, 'w') as f:
            json.dump({'cells': {'B_12_d1_L5': 'written by an older worker, checked by hand',
                                 'B_12_d1_L6': 'a reason'}}, f)
        self.append_row(row(L=5))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)       # excused: no origin
        self.append_row(row_o(TEST_ORIGIN, L=6))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)       # an unapproved test run

    def test_a_broken_approval_file_fails_the_check(self):
        os.makedirs('checks', exist_ok=True)
        with open(row_origin.APPROVED, 'w') as f:
            f.write('{"runs": ["not", "a", "map"]}')
        self.append_row(row_o(L=5))
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_a_new_archived_cell_needs_an_origin_too(self):
        archive(row(L=5) + '\n', 'B_12_d1_L5')
        open(f'{check_results.ARCHIVE}/t12/B_12_d1_L5.compact.json', 'w').write('{}')
        self.commit('archive without origin')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_a_new_archived_cell_with_an_origin_passes(self):
        archive(row_o(L=5) + '\n', 'B_12_d1_L5')
        open(f'{check_results.ARCHIVE}/t12/B_12_d1_L5.compact.json', 'w').write('{}')
        self.commit('archive with origin')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)

    def test_added_zip_is_scanned(self):
        open('clean.zip', 'wb').write(make_zip({'n.txt': 'fine\n'}))
        self.commit('clean zip')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)
        open('bad.zip', 'wb').write(make_zip({'n.txt': f'key {FAKE_AWS_KEY}\n'}))
        self.commit('bad zip')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 1)

    def test_split_zip_parts_are_joined_and_scanned(self):
        data = make_zip({'n.txt': f'key {FAKE_AWS_KEY}\n' + 'filler line\n' * 200})
        cut = len(data) // 2
        os.makedirs('r')
        open('r/s.zip.part001', 'wb').write(data[:cut])
        open('r/s.zip.part002', 'wb').write(data[cut:])
        self.commit('split zip')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 1)

    def test_form_feed_in_text_does_not_break_the_diff_reader(self):
        open('notes.md', 'ab').write(b'\nsplit here\x0c@@ not a hunk header\n')
        self.commit('form feed')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)

    def test_unreadable_zip_fails_the_check(self):
        open('broken.zip', 'wb').write(b'not a zip at all')
        self.commit('broken zip')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 1)

    def test_allowlisted_value_in_a_zip_passes(self):
        s = FAKE_AWS_KEY
        open('ok.zip', 'wb').write(make_zip({'n.txt': f'key {s}\n'}))
        self.commit('zip with allowed value')
        old = check_secrets.load_allow
        check_secrets.load_allow = lambda: {check_secrets.sha(s)}
        try:
            self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)
        finally:
            check_secrets.load_allow = old

    def test_secret_and_lost_row_fail(self):
        open('notes.md', 'a').write(f'\nkey {FAKE_AWS_KEY}\n')
        open(check_results.PATH, 'w').write(row(L=5) + '\n')
        self.commit('bad')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 1)
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_archived_cell_may_be_added_never_changed(self):
        archive(row_o(L=5) + '\n', 'B_12_d1_L5')
        self.commit('archive a cell')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)   # no summary file beside it yet
        open(f'{check_results.ARCHIVE}/t12/B_12_d1_L5.compact.json', 'w').write('{}')
        self.commit('add its summary file')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 0)
        self.assertEqual(check_survivors.main([]), 1)   # synthetic rows have no A, LB: checked
        archive(row(L=5, surv=((9, 9),)) + '\n', 'B_12_d1_L5')
        self.commit('change it')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)
        subprocess.run(['git', 'rm', '-q', '-r', check_results.ARCHIVE], check=True)
        self.commit('remove it')
        self.assertEqual(check_results.main(['--base', 'HEAD~1']), 1)

    def test_old_secret_not_reported_as_new(self):
        open('old.sh', 'w').write(f'ID={FAKE_INSTANCE}\n')
        self.commit('old')
        open('notes.md', 'a').write('\nUnrelated.\n')
        self.commit('new')
        self.assertEqual(check_secrets.main(['--base', 'HEAD~1']), 0)


class RunParallel(unittest.TestCase):
    def test_parallel_passes_and_propagates_failure(self):
        import run_parallel
        ok = [(f'ok-{i}', [sys.executable, '-c', f'print("hi {i}")']) for i in range(4)]
        rc, res = run_parallel.run_all(ok, jobs=2)
        self.assertEqual((rc, len(res)), (0, 4))
        bad = ok + [('fail', [sys.executable, '-c', 'import sys; sys.exit(3)'])]
        rc, res = run_parallel.run_all(bad, jobs=2)
        self.assertEqual(rc, 1)
        self.assertEqual([r[0] for r in res if r[1] != 0], ['fail'])

    def test_a_slow_suite_only_warns_unless_a_fail_line_is_given(self):
        import run_parallel
        slow = [('slow', [sys.executable, '-c', 'import time; time.sleep(0.4)'])]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_parallel.run_all(slow, jobs=2, warn_sec=0.1)[0], 0)           # warning only
            self.assertEqual(run_parallel.run_all(slow, jobs=2, warn_sec=0.1, fail_sec=0.1)[0], 1)  # option still works
        src = open(run_parallel.__file__, encoding='utf-8').read()
        self.assertIn("'--fail-sec', type=float, default=0.0", src)      # the command line default is off

    def test_priority_orders_slowest_first(self):
        import run_parallel
        d = tempfile.mkdtemp()
        for name in ('test_a.py', 'test_b.py', 'test_slow.py', 'test_skip.py'):
            with open(os.path.join(d, name), 'w') as f:
                f.write('')
        ap = type('A', (), dict(discover_dir=d, skip=['test_skip.py'], script_dir=d,
                                scripts=['s1'], priority=['test_slow.py', 's1'],
                                python=sys.executable, stdin=False, shard=None, shard_unittest=[]))()
        cmds = run_parallel.build_commands(ap)
        names = [os.path.basename(lbl) for lbl, _ in cmds]
        self.assertEqual(names[:2], ['test_slow.py', 'test_s1.py'])
        self.assertNotIn('test_skip.py', names)

    def test_priority_ignores_the_directory_name(self):
        # mkdtemp() picks a random name; one that contains a priority word ("s1") once made
        # every command match it and broke the order about 1 run in 200.
        import run_parallel
        d = os.path.join(tempfile.mkdtemp(), 'tmps1dir')
        os.mkdir(d)
        for name in ('test_a.py', 'test_b.py', 'test_slow.py'):
            with open(os.path.join(d, name), 'w') as f:
                f.write('')
        ap = type('A', (), dict(discover_dir=d, skip=[], script_dir=d,
                                scripts=['s1'], priority=['test_slow.py', 's1'],
                                python=sys.executable, stdin=False, shard=None, shard_unittest=[]))()
        names = [os.path.basename(lbl) for lbl, _ in run_parallel.build_commands(ap)]
        self.assertEqual(names[:2], ['test_slow.py', 'test_s1.py'])

    def test_sharding_partitions_all_commands_without_overlap(self):
        import run_parallel
        d = tempfile.mkdtemp()
        for name in ('test_a.py', 'test_b.py', 'test_c.py', 'test_d.py', 'test_e.py'):
            with open(os.path.join(d, name), 'w') as f:
                f.write('')
        seen = []
        for k in (1, 2):
            ap = type('A', (), dict(discover_dir=d, skip=[], script_dir=d, scripts=[],
                                    priority=[], python=sys.executable, stdin=False,
                                    shard=f'{k}/2', shard_unittest=[]))()
            seen += [os.path.basename(lbl) for lbl, _ in run_parallel.build_commands(ap)]
        self.assertEqual(sorted(seen), ['test_a.py', 'test_b.py', 'test_c.py', 'test_d.py', 'test_e.py'])

    @staticmethod
    def cmds(names):
        return [(f'analysis/{n}', ['x']) for n in names]

    def test_weighted_shards_partition_every_command_once(self):
        import run_parallel
        weights = {'analysis/test_big.py': 60.0, 'analysis/test_mid.py': 30.0, 'analysis/test_a.py': 20.0,
                   'analysis/test_b.py': 20.0, 'analysis/test_c.py': 10.0}
        names = ['test_big.py', 'test_mid.py', 'test_a.py', 'test_b.py', 'test_c.py', 'test_new1.py', 'test_new2.py']
        for n in (1, 2, 3, 4):
            seen = []
            for k in range(1, n + 1):
                seen += [lbl for lbl, _ in run_parallel.weighted_shard(self.cmds(names), k, n, weights)]
            self.assertEqual(sorted(seen), sorted(f'analysis/{x}' for x in names), n)

    def test_weighted_shards_balance_by_seconds_not_by_count(self):
        import run_parallel
        weights = {'analysis/test_big.py': 60.0, 'analysis/test_mid.py': 30.0, 'analysis/test_a.py': 20.0,
                   'analysis/test_b.py': 20.0, 'analysis/test_c.py': 10.0}
        load = [sum(weights[lbl] for lbl, _ in run_parallel.weighted_shard(
            self.cmds(['test_big.py', 'test_mid.py', 'test_a.py', 'test_b.py', 'test_c.py']), k, 2, weights))
                for k in (1, 2)]
        self.assertEqual(sorted(load), [70.0, 70.0])
        # The 60 s file is alone with the 10 s one; round-robin by position would have paired it with others.
        big = [lbl for lbl, _ in run_parallel.weighted_shard(
            self.cmds(['test_big.py', 'test_mid.py', 'test_a.py', 'test_b.py', 'test_c.py']), 1, 2, weights)]
        self.assertIn('analysis/test_big.py', big)
        self.assertEqual(len(big), 2)

    def test_weighted_shard_is_the_same_on_every_call_and_heaviest_first(self):
        import run_parallel
        weights = {'analysis/test_a.py': 3.0, 'analysis/test_b.py': 9.0, 'analysis/test_c.py': 6.0}
        cmds = self.cmds(['test_a.py', 'test_b.py', 'test_c.py'])
        first = run_parallel.weighted_shard(cmds, 1, 1, weights)
        self.assertEqual([l for l, _ in first], ['analysis/test_b.py', 'analysis/test_c.py', 'analysis/test_a.py'])
        self.assertEqual(first, run_parallel.weighted_shard(list(reversed(cmds)), 1, 1, weights))

    def test_a_file_with_no_weight_counts_the_default_and_a_windows_path_matches(self):
        import run_parallel
        weights = {'analysis/test_a.py': 100.0}
        cmds = [('analysis\\test_a.py', ['x']), ('analysis\\test_new.py', ['x'])]
        self.assertEqual([l for l, _ in run_parallel.weighted_shard(cmds, 1, 2, weights, default=5.0)],
                         ['analysis\\test_a.py'])
        self.assertEqual([l for l, _ in run_parallel.weighted_shard(cmds, 2, 2, weights, default=5.0)],
                         ['analysis\\test_new.py'])

    def test_build_commands_uses_weights_only_when_given(self):
        import run_parallel
        d = tempfile.mkdtemp()
        names = ('test_a.py', 'test_b.py', 'test_c.py', 'test_d.py')
        for name in names:
            with open(os.path.join(d, name), 'w') as f:
                f.write('')
        wfile = os.path.join(d, 'w.json')
        with open(wfile, 'w') as f:
            json.dump({os.path.join(d, 'test_a.py').replace('\\', '/'): 50.0}, f)
        base = dict(discover_dir=d, skip=[], script_dir=d, scripts=[], priority=[], python=sys.executable,
                    stdin=False, shard='1/2', shard_unittest=[])
        plain = run_parallel.build_commands(type('A', (), base)())
        self.assertEqual([os.path.basename(l) for l, _ in plain], ['test_a.py', 'test_c.py'])      # by position
        weighted = run_parallel.build_commands(type('A', (), dict(base, weights=wfile, default_weight=5.0))())
        self.assertEqual([os.path.basename(l) for l, _ in weighted], ['test_a.py'])               # alone: 50 s

    def test_weights_come_from_the_median_of_the_logs(self):
        import run_parallel
        logs = ['2026-12-28T06:50:37Z == analysis/test_a.py [OK, 8.0s]\n'
                '2026-12-28T06:50:38Z == analysis.test_share_long [2/3] [OK, 50.0s]\n'
                '2026-12-28T06:50:39Z == analysis/test_b.py [FAILED (exit 1), 99.0s]\n',
                '== analysis/test_a.py [OK, 10.0s]\n', '== analysis/test_a.py [OK, 30.0s]\n']
        # A piece of a split module is weighed like a file (the balancer deals pieces out too); a failed suite is not.
        self.assertEqual(run_parallel.weights_from_logs(logs),
                         {'analysis.test_share_long [2/3]': 50.0, 'analysis/test_a.py': 10.0})

    def test_update_weights_writes_the_file_and_refuses_an_empty_log(self):
        import run_parallel
        d = tempfile.mkdtemp()
        log, out = os.path.join(d, 'a.log'), os.path.join(d, 'w.json')
        with open(log, 'w') as f:
            f.write('== analysis/test_a.py [OK, 4.26s]\n')
        self.assertEqual(run_parallel.main(['--update-weights', out, log]), 0)
        with open(out) as f:
            self.assertEqual(json.load(f), {'analysis/test_a.py': 4.3})
        with open(log, 'w') as f:
            f.write('nothing timed here\n')
        self.assertEqual(run_parallel.main(['--update-weights', out, log]), 1)
        with open(out) as f:
            self.assertEqual(json.load(f), {'analysis/test_a.py': 4.3})             # left as it was

    def test_a_refresh_keeps_the_hand_set_weights(self):
        import run_parallel
        d = tempfile.mkdtemp()
        log, out = os.path.join(d, 'a.log'), os.path.join(d, 'w.json')
        with open(os.path.join(d, run_parallel.PINNED_NAME), 'w') as f:
            json.dump({'analysis/test_hog.py': 160.0}, f)
        with open(log, 'w') as f:
            f.write('== analysis/test_a.py [OK, 4.0s]\n== analysis/test_hog.py [OK, 30.0s]\n')
        self.assertEqual(run_parallel.main(['--update-weights', out, log]), 0)
        with open(out) as f:
            self.assertEqual(json.load(f), {'analysis/test_a.py': 4.0, 'analysis/test_hog.py': 160.0})

    def test_the_shipped_pinned_weights_are_in_the_weights_file(self):
        import run_parallel
        pinned = run_parallel.load_pinned(os.path.join(HERE, 'shard_weights.json'))
        self.assertTrue(pinned)
        weights = run_parallel.load_weights(os.path.join(HERE, 'shard_weights.json'))
        for label, sec in pinned.items():
            self.assertEqual(weights.get(label), sec, label)


if __name__ == '__main__':
    unittest.main()
