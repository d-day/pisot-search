"""Which Astra walk this process runs, the proof that it is the reviewed one, and what its rows say about it
(docs/ASTRA_WALK_FAST.md).

Two settings can ask for the fast walk, and one Selection, read here once per process, answers for both:

  PISOT_ASTRA_WALK=python|fast   proof work. Refused in a test run.
  PISOT_WALK_ENGINE=python|fast  test-only search runs; run.sh sets it from PISOT_TEST_WALK. Refused outside one.

Absent, empty or "python" is the reference walk (verify.check in analysis/astra/verify.py), as always.
Any other value stops the program at start-up; nothing falls back quietly. The engine a survivor's check
runs, its fingerprint and its record all come from that Selection, so a fast row is never unmarked.

In proof work fast runs only as reviewed. Before the first walk, bind() reads verify.py and verify_fast.py of
the solver's own analysis/astra folder, compares the bytes with analysis/astra/walk_reviewed.json, and runs
those bytes as fresh private modules. The solver gets the functions of that Bound for every survivor, so a
module or function replaced elsewhere in the process is never used. intact() checks the Bound itself before
each survivor. The modules the solver had loaded must be the same too: a difference means something is wrong.

In python mode this module imports nothing beyond the standard library.
"""
import builtins
import functools
import hashlib
import inspect
import json
import os
import sys
import types
from typing import NamedTuple

import evidence

ENV = 'PISOT_ASTRA_WALK'
TEST_ENV = 'PISOT_WALK_ENGINE'
ENGINES = ('python', 'fast')
REVIEWED = 'walk_reviewed.json'     # in analysis/astra: the one list of reviewed versions
REVIEW_NEEDED = ('Any change to verify.py or verify_fast.py needs a new review by math-fable or ASTRA before the '
                 'fast walk may be selected; after it, update the ids in analysis/astra/' + REVIEWED)
UNRESOLVED = evidence.HELD_METHOD
PATHS = ('_ref_file', '_here_dir')          # verify_fast's globals that hold a path: the spelling may differ


class WalkSelectionError(RuntimeError):
    """The selected walk must not run. Raised outside every `except Exception` around a survivor's check."""


class Selection(NamedTuple):
    engine: str         # python or fast: what every survivor of this process gets
    scope: str          # proof or test
    run: str            # the test run's id, '' in proof work


class Bound(NamedTuple):
    """The reviewed walk, loaded privately from the checked bytes."""
    check: types.FunctionType       # verify_fast.check
    outside: types.FunctionType     # verify.outside and verify.mul, for the exact root count
    mul: types.FunctionType
    stats: dict                     # verify_fast.STATS
    ids: dict                       # {file name: git blob id}
    state: tuple                    # what intact() compares


_selection = None
_bound = None


def _setting(env, name):
    v = env.get(name, '')
    if v == '':
        return 'python'
    if v not in ENGINES:
        raise WalkSelectionError(f'{name} must be python or fast, not {v!r}')
    return v


def engine_from(env):
    """The engine PISOT_ASTRA_WALK names, or WalkSelectionError."""
    return _setting(env, ENV)


def test_run_id(env):
    """The id of the test run this process belongs to, '' in proof work. run.sh sets both variables; one
    without the other is not a test run, and counts as one only where that is the safer reading (refusal)."""
    mode = env.get('PISOT_RUN_MODE', '').strip().lower()
    return env.get('PISOT_TEST_RUN_ID', '').strip() if mode in ('speculative', 'speculation', 'test') else ''


def _any_test_mark(env):
    return bool(env.get('PISOT_TEST_RUN_ID', '').strip()) or \
        env.get('PISOT_RUN_MODE', '').strip().lower() not in ('', 'proof', 'production', 'prod')


def refusal(env, test_run=None):
    """Why these settings must not run, or None. test_run: the program's own --test-run, if it has one;
    None leaves it to the environment."""
    proof, test, run = engine_from(env), _setting(env, TEST_ENV), test_run_id(env)
    if proof != 'python' and (test_run or _any_test_mark(env)):
        return (f'{ENV}={proof} is the proof path\'s setting and a test run must not have it. '
                'A test run picks its walk with PISOT_TEST_WALK.')
    if test != 'python' and (not run or test_run == ''):
        return (f'{TEST_ENV}={test} is for test runs only, set by run.sh from PISOT_TEST_WALK, and this is not one. '
                f'Unset it; proof work picks its walk with {ENV}.')
    return None


def test_run_refusal(test_run, env=None):
    """refusal() for a program that knows whether it is a test run (its --test-run)."""
    try:
        return refusal(os.environ if env is None else env, test_run or '')
    except WalkSelectionError as e:
        return str(e)


def selection():
    """This process's Selection. The environment is read at the first call and never again."""
    global _selection
    if _selection is None:
        env = dict(os.environ)
        why = refusal(env)
        if why:
            raise WalkSelectionError(why)
        test = _setting(env, TEST_ENV)
        _selection = Selection('fast', 'test', test_run_id(env)) if test != 'python' else \
            Selection(engine_from(env), 'proof', '')
    return _selection


def selected():
    """This process's engine, without the check of the code that current() makes."""
    return selection().engine


def current():
    """This process's engine. In proof work with fast, the reviewed code is bound first and found intact.
    Call it before a survivor's check, outside its try."""
    global _bound
    sel = selection()
    if sel.engine != 'python' and sel.scope == 'proof':
        if _bound is None:
            import pisot_solver
            _bound = check_code(pisot_solver)
        intact(_bound)
    return sel.engine


def _read(path):
    with open(path, 'rb') as f:
        return f.read().replace(b'\r\n', b'\n')


def _ids(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest(), hashlib.sha256(data).hexdigest()


def file_ids(path):
    """(git blob id, SHA-256) of a source file as git stores it, so a Windows checkout gives the same ids."""
    return _ids(_read(path))


def reviewed(astra_dir):
    """{file name: (git blob id, SHA-256)} from walk_reviewed.json."""
    with open(os.path.join(astra_dir, REVIEWED), encoding='utf-8') as f:
        files = json.load(f)['files']
    return {n: (files[n]['git_blob'], files[n]['sha256']) for n in evidence.WALK_FILES}


def _fresh(folder, want):
    """(verify, verify_fast) run from the reviewed bytes as new modules that nothing else refers to."""
    code = {}
    for name in evidence.WALK_FILES:
        path = os.path.join(folder, name)
        data = _read(path)
        if _ids(data) != want[name]:
            raise WalkSelectionError(f'{path} is not the reviewed version. {REVIEW_NEEDED}')
        code[name] = compile(data, path, 'exec', dont_inherit=True)      # these bytes, not a second read
    ref, fast = types.ModuleType('verify'), types.ModuleType('verify_fast')
    for mod, name in ((ref, 'verify.py'), (fast, 'verify_fast.py')):
        mod.__file__ = os.path.join(folder, name)
    exec(code['verify.py'], vars(ref))
    before = sys.modules.get('verify')
    sys.modules['verify'] = ref             # what verify_fast's own `import verify` finds, for this one line
    try:
        exec(code['verify_fast.py'], vars(fast))
    finally:
        if before is None:
            del sys.modules['verify']
        else:
            sys.modules['verify'] = before
    return ref, fast


def _public(mod):
    """The module's own names. A name added later could hide a builtin, so extra names count too."""
    return {n: v for n, v in vars(mod).items() if not (n.startswith('__') and n.endswith('__'))}


def _function(f):
    """Everything that decides what a function computes, apart from what its globals hold."""
    return f.__code__, repr(f.__defaults__), repr(f.__kwdefaults__), f.__closure__


def _same_module(got, want, name, partner=None):
    """Refuse unless the loaded module `got` holds exactly what the fresh one, `want`, holds. partner:
    (the loaded verify, the fresh verify), for what verify_fast imports from it."""
    a, b = _public(got), _public(want)

    def refuse(n):
        raise WalkSelectionError(f'{name}: {n} in memory is not the one in the reviewed file')
    if set(a) != set(b):
        refuse(sorted(set(a) ^ set(b))[0])
    for n, y in b.items():
        x = a[n]
        if partner and y is partner[1]:
            ok = x is partner[0]
        elif isinstance(y, types.FunctionType) and y.__globals__ is vars(want):
            ok = type(x) is types.FunctionType and x.__globals__ is vars(got) and _function(x) == _function(y) \
                and getattr(x, '__builtins__', vars(builtins)) is vars(builtins)
        elif isinstance(y, types.FunctionType) and partner and y.__globals__ is vars(partner[1]):
            ok = x is getattr(partner[0], n)
        elif isinstance(y, type) and y.__module__ == want.__name__:
            ok = type(x) is type(y) and x.__bases__ == y.__bases__ and x.__module__ == y.__module__ \
                and set(vars(x)) == set(vars(y))
        elif n in PATHS:
            ok = isinstance(x, str) and os.path.realpath(x) == os.path.realpath(y)
        elif n == 'STATS':                      # counters: they move
            ok = type(x) is dict and set(x) == set(y)
        elif isinstance(y, (int, str, float, tuple)):
            ok = type(x) is type(y) and x == y
        else:                                   # what both import from the standard library
            ok = x is y
        if not ok:
            refuse(n)


def _state(*mods):
    return tuple((vars(m), tuple(vars(m).items()),
                  tuple((f, f.__code__, f.__defaults__, f.__kwdefaults__) for f in vars(m).values()
                        if isinstance(f, types.FunctionType))) for m in mods)


def intact(bound):
    """Refuse if what the solver gets from `bound` is not what bind() took from the bound modules, or if
    anything in those modules was replaced, added or removed since."""
    (ref, _, _), (fast, _, _) = bound.state
    if bound.check is not fast.get('check') or bound.stats is not fast.get('STATS') \
            or bound.outside is not ref.get('outside') or bound.mul is not ref.get('mul'):
        raise WalkSelectionError('the bound walk is not the one that was checked at the start')
    for names, items, functions in bound.state:
        if len(names) != len(items) or any(names.get(n, names) is not v for n, v in items) or any(
                f.__code__ is not c or f.__defaults__ is not d or f.__kwdefaults__ is not k for f, c, d, k in functions):
            raise WalkSelectionError('the reviewed walk was changed in memory after the start-up check')


def bind(folder):
    """Load the reviewed walk from `folder`; (Bound, verify, verify_fast), or WalkSelectionError."""
    want = reviewed(folder)
    ref, fast = _fresh(folder, want)
    b = Bound(fast.check, ref.outside, ref.mul, fast.STATS, {n: ids[0] for n, ids in want.items()}, _state(ref, fast))
    return b, ref, fast


def check_code(solver):
    """The reviewed fast walk of the solver's folder as a Bound, or WalkSelectionError. The modules that
    `solver` itself loaded must hold the same code, constants and references, or the process is not trusted."""
    try:
        if os.environ.get('STAGE1_ASTRA', '1') == '0':
            raise WalkSelectionError(f'{ENV}=fast, but STAGE1_ASTRA=0 turns the walk off')
        folder, ref = solver._ASTRA_DIR, solver._astra_verify
        if ref is None:
            raise WalkSelectionError(f'the reference walk could not be imported from {folder}')
        for n in ('walk_engine', 'walk_record', 'walk_bound'):
            if not _takes(solver.certify_Q_simplex, n):
                raise WalkSelectionError(f'{ENV}=fast, but this verifier has no {n}')
        walk = solver.walk_check('fast')        # a failed import stops the process here, once
        import verify_fast
        for mod, name in ((ref, 'verify.py'), (verify_fast, 'verify_fast.py')):
            at, path = getattr(mod, '__file__', None), os.path.join(folder, name)
            if not at or os.path.realpath(at) != os.path.realpath(path):
                raise WalkSelectionError(f'{name} was loaded from {at}, not from {path}')
        bound, fresh_ref, fresh_fast = bind(folder)
        _same_module(ref, fresh_ref, 'verify.py')
        _same_module(verify_fast, fresh_fast, 'verify_fast.py', (ref, fresh_ref))
        if walk is not verify_fast.check:
            raise WalkSelectionError('the solver\'s fast walk is not verify_fast.check')
    except WalkSelectionError:
        raise
    except Exception as e:
        raise WalkSelectionError(f'the fast walk cannot be checked: {e!r}') from e
    return bound


def start():
    """Call once when a program starts: SystemExit if the selection cannot be used."""
    try:
        engine = current()
    except WalkSelectionError as e:
        raise SystemExit(f'ERROR: {e}')
    if engine != 'python':
        sel = selection()
        print(f'Astra walk: {engine} ' + (
            f'({ENV}), reviewed versions ' + ', '.join(f'{n} {b}' for n, b in _bound.ids.items())
            if sel.scope == 'proof' else f'({TEST_ENV}), test run {sel.run}: its results never count'), flush=True)
    return engine


@functools.lru_cache
def _folder_ids(folder):
    return {n: file_ids(os.path.join(folder, n))[0] for n in evidence.WALK_FILES}


def _source():
    """{file name: git blob id} of the walk this process runs."""
    if selection().scope == 'proof':
        return dict(_bound.ids)
    import pisot_solver
    return dict(_folder_ids(pisot_solver._ASTRA_DIR))


def new_record(engine):
    """The provenance a survivor's row will carry, or None for the reference walk, whose rows stay as they
    always were. certify_Q_simplex fills in the rest. Blob ids are cut to 12 digits: 500,000 rows carry them.
    A test run's rows say so in `scope`, and no reader of proof results accepts them."""
    if engine == 'python':
        return None
    sel = selection()
    return {'engine': engine, **({'scope': sel.scope} if sel.scope != 'proof' else {}),
            'source': {n: b[:12] for n, b in _source().items()}}


def store(row, record, error=None, method='lll_method'):
    """Put the provenance in a survivor's ledger row or recheck record; nothing in python mode.
    `method` is the row's own name for the method: an unresolved direct test shows there even when
    a later step raised (the status is then ERROR, which is undecided too)."""
    if record is not None:
        if error is not None:
            record['error'] = repr(error)[:300]
        if record.get('unresolved') and record.get('method') is None:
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
    """What the fast walk adds to the fingerprint of a resumable check: {} for the reference walk, so it adds
    nothing there. This file decides which walk runs, so it counts too. A test run's progress is bound to
    that run and never passes for proof work's, or the reverse."""
    engine = current()
    if engine == 'python':
        return {}
    import pisot_solver
    sel = selection()
    walk = {'engine': engine, 'cap': pisot_solver.ASTRA_CAP, **_source(),
            'walk_selection.py': file_ids(os.path.abspath(__file__))[0]}
    return {'astra_walk': walk} if sel.scope == 'proof' else {'walk_engine': engine, 'test_walk': {'run': sel.run, **walk}}


def _takes(certify, name):
    known = inspect.signature(certify).parameters
    return name in known or any(p.kind is p.VAR_KEYWORD for p in known.values())


def solver_kwargs(certify, engine, record=None):
    """The walk arguments for pisot_solver.certify_Q_simplex. A test run may swap in a verifier from
    before an argument existed (PISOT_TEST_VERIFIER); it then goes without. Proof work with fast needs all."""
    if not _takes(certify, 'walk_engine'):
        if engine != 'python':
            raise WalkSelectionError(f'the {engine} walk is selected, but this verifier has no walk_engine')
        return {}
    kw = {'walk_engine': engine}
    if engine == 'python':
        return kw
    if record is not None and _takes(certify, 'walk_record'):
        kw['walk_record'] = record
    if selection().scope == 'proof':
        kw['walk_bound'] = _bound
    return kw
