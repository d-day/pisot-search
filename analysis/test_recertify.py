"""recertify.py: undecided survivors are rerun, resolved once, never rewritten."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'muse-resume', 'pipeline'))
import recertify

# A13 d0 L3 survivor that the inline check certifies EMPTY on GCP.
Q = [3, -62, 559, -2894, 9531, -20909, 31117, -31420, 21216, -9307, 2533, -398, 32, -1]


def test_recertify_resolves_and_is_idempotent():
    d = tempfile.mkdtemp()
    res = os.path.join(d, 'q_search_results.jsonl')
    row = {'case': 'A', 't': 13, 'delta': 0, 'L': 3, 'survivors': [
        {'Q': Q, 'lll_status': 'BUDGET_EXCEEDED'},
        {'Q': Q[:-1] + [-1], 'lll_status': 'EMPTY'}]}
    with open(res, 'w') as f:
        f.write(json.dumps(row) + '\n')
    before = open(res).read()
    assert len(recertify.undecided_survivors(res)) == 1
    rc = recertify.main(['--results', res, '--procs', '1', '--budgets', '2000000', '--no-nice'])
    assert rc == 0
    out = [json.loads(l) for l in open(os.path.join(d, 'recert_results.jsonl'))]
    assert len(out) == 1 and out[0]['status'] == 'EMPTY'
    assert open(res).read() == before
    recertify.main(['--results', res, '--procs', '1', '--no-nice'])  # nothing left to do
    assert len(open(os.path.join(d, 'recert_results.jsonl')).readlines()) == 1


if __name__ == '__main__':
    test_recertify_resolves_and_is_idempotent(); print('ok')
