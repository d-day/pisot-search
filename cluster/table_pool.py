"""Which DynamoDB piece table a run should use: the rule for the two-table pool.

OFF by default and not called by anything yet.  This file holds only the decision, as pure
functions of facts the caller reads (`describe_table` of each table, the hold file, the job
list), so the rule can be tested without AWS.  docs/PIECE_QUEUE.md ("The table pool") has the
design.

Labels (derived, never stored):

    hot   raised above the minimum (BASE_UNITS) and not yet lowered by the watchdog
    warm  at the minimum and not the most recently lowered; when one table is hot the other is warm
    cold  at the minimum and lowered most recently (compared only when both are at the minimum)

The rule, `choose_table`, in order:

  1. A job already pinned to a table takes it when it is free, otherwise waits.
  2. A proof job waits while another proof run holds a table.
  3. Tables held by a proof run are left out of the pool.
  4. A table is "active" when it is hot or a test holds it.  With no active table, take the best
     (warm) table; with a free active table, take that one (this is the reuse that saves a lowering).
  5. When every active table is held: an expedited job takes the other free table, others wait.
  6. A held table is never chosen.

Same inputs, same answer; the caller writes the choice into the hold file with a conditional write.
"""

BASE_UNITS = 25
HOLD_GRACE_SEC = 15 * 60
# The tables of the pool, as (name, region).  PISOT_POOL_TABLES ("name:region,name:region") replaces this list.
DEFAULT_TABLES = (('pisot-pieces', 'us-east-1'), ('pisot-pieces-2', 'us-east-2'))

HOT, WARM, COLD = 'hot', 'warm', 'cold'


def known_tables(env=None):
    """[(name, region)] of the pool: PISOT_POOL_TABLES, else DEFAULT_TABLES.  ValueError on a bad setting."""
    text = ((env if env is not None else {}).get('PISOT_POOL_TABLES') or '').strip()
    if not text:
        return list(DEFAULT_TABLES)
    out = []
    for part in text.split(','):
        name, _, region = part.strip().partition(':')
        if not name or not region:
            raise ValueError(f'PISOT_POOL_TABLES: {part!r} is not name:region')
        out.append((name, region))
    return out


def region_of(name, env=None):
    """The region of a pool table, or None when `name` is not in the pool."""
    return dict(known_tables(env)).get(name)


def _key(name, t):
    """Smaller is preferred: fewer lowerings today, then the older last lowering, then the name."""
    return (t.get('decreases_today') or 0, t.get('last_decrease') or 0, name)


def is_hot(t):
    return (t.get('units') or 0) > BASE_UNITS


def labels(tables):
    """{name: 'hot' | 'warm' | 'cold'} from {name: {units, decreases_today, last_decrease}}."""
    out = {n: HOT for n, t in tables.items() if is_hot(t)}
    rest = sorted((n for n in tables if n not in out), key=lambda n: _key(n, tables[n]))
    for n in rest:
        out[n] = WARM
    if len(rest) > 1 and not out.keys() - set(rest):     # all at the minimum: the one to use last is cold
        out[rest[-1]] = COLD
    return out


def live_holds(pool, jobs, now):
    """{table: None | 'test' | 'proof'} from the hold file and the job list.

    `pool` is {table: {'job': id, 'node': .., 'at': epoch} or None}; `jobs` is {id: {'on': bool,
    'running': bool, 'proof': bool}}.  A hold is live while its job is on and either a node reports
    running it or the hold was written within HOLD_GRACE_SEC (the nodes have not picked it up yet).
    Nothing is renewed or released: a hold that stops being live is simply ignored."""
    out = {}
    for name, h in pool.items():
        j = jobs.get(h.get('job')) if h else None
        live = bool(j and j.get('on') and (j.get('running') or now - (h.get('at') or 0) < HOLD_GRACE_SEC))
        out[name] = None if not live else ('proof' if j.get('proof') else 'test')
    return out


def choose_table(job, tables, held):
    """(table or None, reason).  None means wait.

    job: {'proof': bool, 'expedite': bool, 'pin': table name or None}
    tables: {name: {units, decreases_today, last_decrease}}
    held: {name: None | 'test' | 'proof'}, holds of OTHER jobs only."""
    pin = job.get('pin')
    if pin:
        if held.get(pin) is None:
            return pin, 'pinned to its table'
        return None, f'waits for {pin}, held by a {held[pin]} run'
    proof_held = [n for n in tables if held.get(n) == 'proof']
    if job.get('proof') and proof_held:
        return None, f'waits: a proof run holds {proof_held[0]}'
    pool = [n for n in sorted(tables) if n not in proof_held]
    if not pool:
        return None, 'waits: proof runs hold every table'
    free = lambda names: sorted((n for n in names if held.get(n) is None), key=lambda n: _key(n, tables[n]))
    active = [n for n in pool if is_hot(tables[n]) or held.get(n) == 'test']
    if not active:
        got = free(pool)
        why = 'no table in use: takes the warm one'
    else:
        got = free(active)
        why = 'reuses the hot table before it is lowered'
        if not got and job.get('expedite'):
            got = free(n for n in pool if n not in active)
            why = 'expedited: heats the other table'
    if got:
        return got[0], why
    return None, 'waits: ' + ', '.join(f'{n} is {held[n] or "hot"}' for n in active)
