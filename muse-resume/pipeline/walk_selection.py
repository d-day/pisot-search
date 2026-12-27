"""Which Astra walk the proof path runs: PISOT_ASTRA_WALK=python|fast (docs/ASTRA_WALK_FAST.md).

Absent, empty or "python" is the reference walk (verify.check in analysis/astra/verify.py), as always.
Anything else but "fast" stops the program at start-up; nothing falls back quietly.

This is not a test setting. Test runs choose their walk with PISOT_TEST_WALK (check_run.py), and refuse
PISOT_ASTRA_WALK. The setting is read here only, once per process, so every survivor of a process gets the
same walk. In python mode this module imports nothing beyond the standard library.
"""
import inspect
import os

ENV = 'PISOT_ASTRA_WALK'
ENGINES = ('python', 'fast')
_engine = None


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
        engine = selected()
    except WalkSelectionError as e:
        raise SystemExit(f'ERROR: {e}')
    if engine != 'python':
        print(f'Astra walk: {engine} ({ENV})', flush=True)
    return engine


def solver_kwargs(certify, engine):
    """The walk arguments for pisot_solver.certify_Q_simplex. A test run may swap in a verifier from
    before the argument existed (PISOT_TEST_VERIFIER); it has only the reference walk, so nothing is passed."""
    known = inspect.signature(certify).parameters
    if 'walk_engine' in known or any(p.kind is p.VAR_KEYWORD for p in known.values()):
        return {'walk_engine': engine}
    if engine != 'python':
        raise WalkSelectionError(f'{ENV}={engine}, but this verifier has no walk_engine')
    return {}
