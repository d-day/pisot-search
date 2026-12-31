"""Take a piece table for a job: read the facts, run the rule (cluster/table_pool.py), record the hold.

Used by the node's job loop (cluster/node/job_loop.py) only for a job whose `table` is set; a job
without one never comes here.  The hold file is one S3 object beside the job list,
`<queue prefix>/tables/pool.json`:

    {"tables": {"<name>": {"job": "<id>", "node": "<node>", "at": <epoch seconds>} | null, ...}}

It is written with a conditional write, so two nodes that choose at the same moment cannot both
win.  Nothing renews or releases a hold: it is live while its job is on and a node reports running it,
or for HOLD_GRACE_SEC after it was written (table_pool.live_holds).  The heat of each table always
comes from `describe_table`; nothing about it is stored.
"""
import time

import table_pool as tp

SUB, NAME = 'tables', 'pool'
REPORT_FRESH_SEC = 15 * 60          # a node report older than this does not count as running the job


class PoolUnavailable(Exception):
    """The table state or the hold file could not be read or written just now; try again later."""


def describe_state(tables, client_for):
    """{name: {units, decreases_today, last_decrease}} from describe_table of each table.

    client_for(region) -> a boto3 DynamoDB client.  PoolUnavailable when any read fails."""
    out = {}
    for name, region in tables:
        try:
            t = client_for(region).describe_table(TableName=name)['Table']
        except Exception as e:
            raise PoolUnavailable(f'cannot read table {name}: {e!r}'[:200]) from e
        pt = t.get('ProvisionedThroughput') or {}
        last = pt.get('LastDecreaseDateTime')
        out[name] = {'units': max(int(pt.get('ReadCapacityUnits') or 0), int(pt.get('WriteCapacityUnits') or 0)),
                     'decreases_today': int(pt.get('NumberOfDecreasesToday') or 0),
                     'last_decrease': last.timestamp() if hasattr(last, 'timestamp') else (last or 0)}
    return out


def running_jobs(reports, now):
    """The ids of jobs some node reports running, from the node reports of the job store."""
    return {r['job'] for r in reports.values()
            if isinstance(r, dict) and r.get('job') and now - (r.get('ts') or 0) < REPORT_FRESH_SEC}


class Pool:
    """store: a cluster.jobs.JobStore.  state(): {name: {units, ...}} (describe_state, with its
    arguments bound).  tables: [(name, region)]."""

    def __init__(self, store, tables, state, wall=time.time):
        self.store, self.tables, self.state, self.wall = store, list(tables), state, wall

    def read(self):
        try:
            raw, etag = self.store._read(SUB, NAME)
        except Exception as e:
            raise PoolUnavailable(f'cannot read the hold file: {e!r}'[:200]) from e
        doc = raw if isinstance(raw, dict) and isinstance(raw.get('tables'), dict) else {'tables': {}}
        return {n: doc['tables'].get(n) for n, _ in self.tables}, etag

    def write(self, pool, etag):
        body = {'tables': pool}
        try:
            if etag:
                return self.store._write(SUB, NAME, body, if_match=etag)
            return self.store._write(SUB, NAME, body, if_none_match=True)
        except Exception as e:
            raise PoolUnavailable(f'cannot write the hold file: {e!r}'[:200]) from e

    def decide(self, job, jobs, reports):
        """(name or None, reason, pool, etag, held).  Reads only; take() and preview() both use it."""
        now = self.wall()
        pool, etag = self.read()
        running = running_jobs(reports, now)
        status = {j: {'on': s['state'] == 'on', 'running': j in running, 'proof': bool(s['proof'])}
                  for j, s in jobs.items() if j != job['id']}
        held = tp.live_holds(pool, status, now)
        mine = next((n for n, h in pool.items() if h and h.get('job') == job['id']), None)
        pin = job['table'] if job['table'] not in ('', 'auto') else mine
        if pin is not None and pin not in dict(self.tables):
            return None, f'table {pin} is not in the pool ({", ".join(n for n, _ in self.tables)})', pool, etag, held
        facts = {n: {} for n, _ in self.tables} if pin else self.state()   # a pinned job needs no heat
        name, why = tp.choose_table({'proof': bool(job['proof']), 'expedite': bool(job['expedite']), 'pin': pin},
                                    facts, held)
        return name, why, pool, etag, held

    def preview(self, job, jobs, reports):
        """What take() would answer now, with nothing written: (name or None, reason, [ids of the jobs
        that hold a table it is waiting for]).  For `job.py start --pick-only`."""
        name, why, pool, _, held = self.decide(job, jobs, reports)
        behind = sorted({h['job'] for n, h in pool.items() if h and held.get(n) and h.get('job') != job['id']}) \
            if name is None else []
        return name, why, behind

    def take(self, job, node, jobs, reports):
        """(table name or None, reason).  None: the job waits (or the pool could not be read: the
        reason says which).  On a name the hold is written and, for `auto`, the job's spec now
        names the table."""
        now = self.wall()
        name, why, pool, etag, _ = self.decide(job, jobs, reports)
        if name is None:
            return None, why
        pool[name] = {'job': job['id'], 'node': node, 'at': int(now)}
        for n, h in pool.items():                     # one job holds one table
            if n != name and h and h.get('job') == job['id']:
                pool[n] = None
        if not self.write(pool, etag):
            return None, 'another node changed the hold file first; trying again'
        if job['table'] == 'auto':
            try:
                got = self.store.change(job['id'], lambda j: dict(j, table=name) if j['table'] == 'auto' else None)
            except Exception as e:
                raise PoolUnavailable(f'cannot write the table into {job["id"]}: {e!r}'[:200]) from e
            if got['table'] != name:
                return None, f'{job["id"]} was given {got["table"]} meanwhile; trying again'
        return name, why
