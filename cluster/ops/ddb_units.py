"""Raise the piece table's capacity before a test starts, sized from the nodes the job is pinned to.

`job.py start ... --ddb-units auto` (or a number) calls this just before the job is written, so the table is
already big enough when the first node takes the job and nobody waits for a reaction. It only ever raises; the
idle watchdog (cluster/orchestrator/ddb_idle_watchdog.py) lowers the table again after 20 minutes of quiet.

Off unless the flag is given. Needs AWS credentials that may call dynamodb:UpdateTable (the operator's, in WSL).
"""
import datetime
import math
import os

LADDER = (25, 100, 200, 300, 400, 500)     # the same steps as the dashboard pill and the idle watchdog
FREE_UNITS = 25
UNITS_PER_CORE = 1.5     # first guess: a 32-core node throttled 25 slightly, six nodes were clean at 200 to 400
                         # (docs/PIECE_QUEUE.md). The first run's ddb_telemetry.jsonl fits the real constant.
# Estimated list prices in dollars per unit-hour, used only to print a rough cost. Not read from the bill.
USD_PER_WCU_HOUR = 0.00065
USD_PER_RCU_HOUR = 0.00013
DEFAULT_TABLE = 'pisot-pieces'
DEFAULT_REGION = 'us-east-1'


class DdbUnitsError(Exception):
    """The raise cannot be planned or done; nothing was changed."""


def rung_for(cores):
    """The smallest rung of LADDER with at least UNITS_PER_CORE x cores units, capped at the top rung."""
    need = math.ceil(UNITS_PER_CORE * max(0, cores))
    for rung in LADDER:
        if rung >= need:
            return rung
    return LADDER[-1]


def parse_units(text):
    """'auto' or a rung above the free 25. Returns 'auto' or an int; anything else raises DdbUnitsError."""
    if str(text).strip().lower() == 'auto':
        return 'auto'
    try:
        n = int(str(text).strip())
    except ValueError:
        n = None
    if n not in LADDER or n <= FREE_UNITS:
        raise DdbUnitsError(f'--ddb-units must be auto or one of {", ".join(str(r) for r in LADDER[1:])}, not {text!r}')
    return n


def hourly_usd(units):
    """Rough dollars an hour for `units` read and write units, above the free 25 of each."""
    extra = max(0, units - FREE_UNITS)
    return extra * (USD_PER_WCU_HOUR + USD_PER_RCU_HOUR)


def sized(nodes, vcpus_of):
    """(total cores, rung) for the pinned node names. vcpus_of(name) is the node's cores or None.
    A node with no known cores is an error: guessing would make the timing data unreliable."""
    if not nodes:
        raise DdbUnitsError('--ddb-units auto needs the nodes named with --node (the list the job is pinned to); '
                            'without one the system picks later, so the size is not known. '
                            'Name the nodes, or give a number such as --ddb-units 200')
    cores, unknown = 0, []
    for name in nodes:
        c = vcpus_of(name)
        if c is None:
            unknown.append(name)
        else:
            cores += c
    if unknown:
        raise DdbUnitsError(f'cores of {", ".join(unknown)} are not in docs/fleet.json, so --ddb-units auto cannot size '
                            'the table. Give a number such as --ddb-units 200')
    return cores, rung_for(cores)


def describe(nodes, cores, target, spec):
    why = (f'{cores} cores on {", ".join(nodes)} x {UNITS_PER_CORE:g}' if spec == 'auto'
           else f'set by hand for {", ".join(nodes) or "the job"}')
    return (f'ddb: pisot-pieces to {target} read and write units a second ({why}); '
            f'about ${hourly_usd(target):.2f} an hour while raised (list price estimate, not your bill)')


def make_client(environ=None):
    environ = os.environ if environ is None else environ
    try:
        import boto3  # type: ignore
    except ImportError as exc:
        raise DdbUnitsError('boto3 is not installed here; run job.py with ~/.venvs/pisot-aws/bin/python') from exc
    return boto3.client('dynamodb', region_name=environ.get('PISOT_PIECES_REGION') or DEFAULT_REGION)


def table_name(environ=None):
    return (os.environ if environ is None else environ).get('PISOT_PIECES_TABLE') or DEFAULT_TABLE


def raise_table(client, table, target, *, sleep=None, monotonic=None, wait_s=60.0, now=None):
    """Raise `table` to `target` units (read = write) unless it is already there or higher.
    Waits up to wait_s for a table that is still UPDATING. Returns a dict with 'action': raised | already |
    on_demand. Raises DdbUnitsError, having changed nothing, when it cannot."""
    import time
    sleep = sleep or time.sleep
    monotonic = monotonic or time.monotonic
    if target not in LADDER:
        raise DdbUnitsError(f'{target} is not a rung of {LADDER}')
    deadline = monotonic() + wait_s
    while True:
        try:
            table_doc = client.describe_table(TableName=table)['Table']
        except Exception as exc:
            raise DdbUnitsError(f'cannot read table {table}: {exc!r}') from exc
        if (table_doc.get('BillingModeSummary') or {}).get('BillingMode') == 'PAY_PER_REQUEST':
            return {'action': 'on_demand', 'table': table}
        if table_doc.get('TableStatus') == 'ACTIVE':
            break
        if monotonic() >= deadline:
            raise DdbUnitsError(f'table {table} is {table_doc.get("TableStatus")}, not ACTIVE, after {wait_s:g} s')
        sleep(2.0)
    pt = table_doc.get('ProvisionedThroughput') or {}
    cur = min(int(pt.get('ReadCapacityUnits', 0)), int(pt.get('WriteCapacityUnits', 0)))
    if cur >= target:
        return {'action': 'already', 'table': table, 'from': cur, 'to': cur}
    try:
        client.update_table(TableName=table, ProvisionedThroughput={
            'ReadCapacityUnits': target, 'WriteCapacityUnits': target})
    except Exception as exc:
        raise DdbUnitsError(f'update_table to {target} failed: {exc!r}') from exc
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime('%H:%M:%SZ')
    return {'action': 'raised', 'table': table, 'from': cur, 'to': target, 'at': stamp}


def say_result(res):
    if res['action'] == 'raised':
        return (f'ddb: raised {res["table"]} {res["from"]} -> {res["to"]} at {res["at"]}. The table may stay UPDATING '
                'for a while; the nodes see the new size within 30 s of it applying (ddb_telemetry.jsonl shows when). '
                'The idle watchdog lowers it after 20 minutes of quiet')
    if res['action'] == 'already':
        return f'ddb: {res["table"]} is already at {res["from"]}, so nothing was raised'
    return f'ddb: {res["table"]} is on demand, so there is no capacity to raise'
