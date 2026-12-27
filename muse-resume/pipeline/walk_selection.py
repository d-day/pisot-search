"""Which Astra walk the proof path runs: PISOT_ASTRA_WALK=python|fast (docs/ASTRA_WALK_FAST.md).

Absent, empty or "python" is the reference walk (verify.check in analysis/astra/verify.py), as always.
Anything else but "fast" stops the program at start-up; nothing falls back quietly.

This is not a test setting. Test runs choose their walk with PISOT_TEST_WALK (check_run.py), and refuse
PISOT_ASTRA_WALK. The setting is read here only, once per process, so every survivor of a process gets the
same walk. In python mode this module imports nothing beyond the standard library.

fast runs only as reviewed. Before the first walk of a process, check_code() proves that the code in memory
is verify.py and verify_fast.py of the solver's own analysis/astra folder, in the exact versions that
analysis/astra/walk_reviewed.json names. Anything else is a WalkSelectionError.
"""
import hashlib
import inspect
import json
import os
import types

ENV = 'PISOT_ASTRA_WALK'
ENGINES = ('python', 'fast')
REVIEWED = 'walk_reviewed.json'     # in analysis/astra: the one list of reviewed versions
REVIEW_NEEDED = ('Any change to verify.py or verify_fast.py needs a new review by math-fable or ASTRA before the '
                 'fast walk may be selected; after it, update the ids in analysis/astra/' + REVIEWED)
UNRESOLVED = 'astra_unresolved'      # pisot_solver.ASTRA_UNRESOLVED
SHARED = ('det', 'resultant', 'mul', 'lift', 'divlin')      # what verify_fast imports from verify
_engine = None
_identity = None


class WalkSelectionError(RuntimeError):
    """The selected walk must not run. Raised outside every `except Exception` around a survivor's check."""


def engine_from(env):
    """The engine PISOT_ASTRA_WALK names, or WalkSelectionError."""
    v = env.get(ENV, '')
    if v == '':
        return 'python'
    if v not in ENGINES:
        raise WalkSelectionError(f'{ENV} must be python or fast, not {v!r}')
    return v


def selected():
    """This process's engine. The environment is read at the first call and never again."""
    global _engine
    if _engine is None:
        _engine = engine_from(os.environ)
    return _engine


def current():
    """This process's engine, after check_code() when it is fast. Call it before a survivor's check."""
    global _identity
    engine = selected()
    if engine != 'python' and _identity is None:
        import pisot_solver
        _identity = check_code(pisot_solver)
    return engine


def file_ids(path):
    """(git blob id, SHA-256) of a source file as git stores it, so a Windows checkout gives the same ids."""
    with open(path, 'rb') as f:
        data = f.read().replace(b'\r\n', b'\n')
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest(), hashlib.sha256(data).hexdigest()


def reviewed(astra_dir):
    """{file name: (git blob id, SHA-256)} from walk_reviewed.json."""
    with open(os.path.join(astra_dir, REVIEWED), encoding='utf-8') as f:
        files = json.load(f)['files']
    return {n: (files[n]['git_blob'], files[n]['sha256']) for n in ('verify.py', 'verify_fast.py')}


def _check_module(mod, path, want):
    """The module was loaded from `path`, that file is the reviewed one, and the functions in memory are the
    ones that source compiles to (so neither a stale .pyc nor a replaced function passes)."""
    name = os.path.basename(path)
    at = getattr(mod, '__file__', None)
    if not at or os.path.realpath(at) != os.path.realpath(path):
        raise WalkSelectionError(f'{name} was loaded from {at}, not from {path}')
    if file_ids(path) != want:
        raise WalkSelectionError(f'{path} is not the reviewed version. {REVIEW_NEEDED}')
    with open(path, 'rb') as f:
        code = compile(f.read(), path, 'exec', dont_inherit=True)
    for c in code.co_consts:
        if isinstance(c, types.CodeType) and not c.co_name.startswith('<'):
            fn = getattr(mod, c.co_name, None)
            # A class (verify_fast._Fallback) has no __code__ of its own: only that it is there is checked.
            if fn is None or (isinstance(fn, types.FunctionType) and fn.__code__ != c) \
                    or not isinstance(fn, (types.FunctionType, type)):
                raise WalkSelectionError(f'{name}: {c.co_name} in memory is not the one in the reviewed file')


def check_code(solver):
    """Prove that `solver` would run the reviewed fast walk; {file name: git blob id}, or WalkSelectionError."""
    try:
        if os.environ.get('STAGE1_ASTRA', '1') == '0':
            raise WalkSelectionError(f'{ENV}=fast, but STAGE1_ASTRA=0 turns the walk off')
        folder, ref = solver._ASTRA_DIR, solver._astra_verify
        if ref is None:
            raise WalkSelectionError(f'the reference walk could not be imported from {folder}')
        solver_kwargs(solver.certify_Q_simplex, 'fast')
        walk = solver.walk_check('fast')        # a failed import stops the process here, once
        import verify_fast
        want = reviewed(folder)
        _check_module(ref, os.path.join(folder, 'verify.py'), want['verify.py'])
        _check_module(verify_fast, os.path.join(folder, 'verify_fast.py'), want['verify_fast.py'])
        if verify_fast._ref is not ref or any(getattr(verify_fast, n) is not getattr(ref, n) for n in SHARED):
            raise WalkSelectionError('verify_fast does not use the solver\'s own verify module as its reference')
        if walk is not verify_fast.check:
            raise WalkSelectionError('the solver\'s fast walk is not verify_fast.check')
    except WalkSelectionError:
        raise
    except Exception as e:
        raise WalkSelectionError(f'the fast walk cannot be checked: {e!r}') from e
    return {n: ids[0] for n, ids in want.items()}


def test_run_refusal(test_run, env=None):
    """Refusal message when a test run has a proof-side selection, or None."""
    env = os.environ if env is None else env
    v = env.get(ENV, '')
    if test_run and v not in ('', 'python'):
        return (f'{ENV}={v} is the proof path\'s setting and a test run must not have it. '
                'A checker run picks its walk with PISOT_TEST_WALK.')
    return None


def start():
    """Call once when a program starts: SystemExit if the selection cannot be used."""
    try:
        engine = current()
    except WalkSelectionError as e:
        raise SystemExit(f'ERROR: {e}')
    if engine != 'python':
        print(f'Astra walk: {engine} ({ENV}), reviewed versions '
              + ', '.join(f'{n} {b}' for n, b in _identity.items()), flush=True)
    return engine


def new_record(engine):
    """The provenance a survivor's row will carry, or None for the reference walk, whose rows stay as they
    always were. certify_Q_simplex fills in the rest. Blob ids are cut to 12 digits: 500,000 rows carry them."""
    if engine == 'python':
        return None
    return {'engine': engine, 'source': {n: b[:12] for n, b in (_identity or {}).items()}}


def store(row, record, error=None, method='lll_method'):
    """Put the provenance in a survivor's ledger row or recheck record; nothing in python mode.
    `method` is the row's own name for the method: an unresolved direct test shows there even when
    a later step raised."""
    if record is not None:
        if error is not None:
            record['error'] = repr(error)[:300]
        if record.get('unresolved') and record['method'] is None:
            record['method'] = row[method] = UNRESOLVED
        row['astra_walk'] = record


def withhold(res):
    """A recheck result for a survivor with an unresolved direct test on record: an EMPTY does not
    clear it, whichever walk gave it. The record stays undecided and keeps the flag."""
    if res['status'] == 'FOUND' or res.get('method') == UNRESOLVED:
        return res
    return {**res, 'status': 'BUDGET_EXCEEDED' if res['status'] == 'EMPTY' else res['status'],
            'method': UNRESOLVED, 'withheld': {'status': res['status'], 'method': res.get('method')}}


def fingerprint():
    """What the fast walk adds to the fingerprint of a resumable check; {} in python mode, so its
    fingerprint is the one it always was. This file decides which walk runs, so it counts too."""
    engine = current()
    if engine == 'python':
        return {}
    import pisot_solver
    return {'astra_walk': {'engine': engine, 'cap': pisot_solver.ASTRA_CAP, **_identity,
                           'walk_selection.py': file_ids(os.path.abspath(__file__))[0]}}


def solver_kwargs(certify, engine, record=None):
    """The walk arguments for pisot_solver.certify_Q_simplex. A test run may swap in a verifier from
    before the argument existed (PISOT_TEST_VERIFIER); it has only the reference walk, so nothing is passed."""
    known = inspect.signature(certify).parameters
    if 'walk_engine' in known or any(p.kind is p.VAR_KEYWORD for p in known.values()):
        return {'walk_engine': engine, **({} if record is None else {'walk_record': record})}
    if engine != 'python':
        raise WalkSelectionError(f'{ENV}={engine}, but this verifier has no walk_engine')
    return {}
