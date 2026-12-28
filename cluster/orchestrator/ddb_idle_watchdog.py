"""AWS Lambda idle watchdog for DynamoDB symmetric capacity (pisot-pieces).

Scheduled via EventBridge (rate(10 minutes)) — runs completely in AWS, never on
a developer laptop. When pisot-pieces sits above BASE_UNITS (25) with zero
significant CloudWatch traffic for IDLE_MINUTES (20 min), lowers it straight
back to BASE_UNITS in a single update_table call (respecting AWS's 4 decreases
per UTC day + 1-hour post-4 cooldown).
"""
import datetime
import json
import os

BASE_UNITS = int(os.environ.get('BASE_UNITS', '25'))
IDLE_MINUTES = int(os.environ.get('IDLE_MINUTES', '20'))
ACTIVE_SUM_THRESHOLD = float(os.environ.get('ACTIVE_SUM_THRESHOLD', '5.0'))
TABLE_NAME = os.environ.get('PISOT_DDB_TABLE', 'pisot-pieces')
REGION = os.environ.get('PISOT_DDB_REGION', 'us-east-1')


def _max_consumed(cw, table_name, metric_name, start, end):
    res = cw.get_metric_statistics(
        Namespace='AWS/DynamoDB',
        MetricName=metric_name,
        Dimensions=[{'Name': 'TableName', 'Value': table_name}],
        StartTime=start,
        EndTime=end,
        Period=60,
        Statistics=['Sum'],
    )
    pts = res.get('Datapoints') or []
    return max((float(p.get('Sum', 0.0)) for p in pts), default=0.0)


def check_and_lower(*, ddb, cw, table_name=TABLE_NAME, base_units=BASE_UNITS,
                    idle_minutes=IDLE_MINUTES, active_threshold=ACTIVE_SUM_THRESHOLD,
                    now=None):
    """Describe table, check cooldown and CloudWatch activity, and lower directly to base_units."""
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    table = ddb.describe_table(TableName=table_name)['Table']
    if table.get('TableStatus') != 'ACTIVE':
        return {'action': 'skip', 'reason': f"status_{table.get('TableStatus')}"}
    if (table.get('BillingModeSummary') or {}).get('BillingMode') == 'PAY_PER_REQUEST':
        return {'action': 'noop', 'reason': 'on_demand'}

    pt = table['ProvisionedThroughput']
    rcu = int(pt['ReadCapacityUnits'])
    wcu = int(pt['WriteCapacityUnits'])
    if rcu <= base_units and wcu <= base_units:
        return {'action': 'noop', 'reason': 'already_base', 'rcu': rcu, 'wcu': wcu}

    dec_today = int(pt.get('NumberOfDecreasesToday', 0))
    last_dec = pt.get('LastDecreaseDateTime')
    if dec_today >= 4 and last_dec is not None:
        if last_dec.tzinfo is None:
            last_dec = last_dec.replace(tzinfo=datetime.timezone.utc)
        elapsed = (now - last_dec).total_seconds()
        if elapsed < 3600:
            return {
                'action': 'skip',
                'reason': 'decrease_cooldown',
                'decreases_today': dec_today,
                'retry_in_sec': int(3600 - elapsed),
            }

    if idle_minutes > 0:
        start = now - datetime.timedelta(minutes=idle_minutes)
        max_w = _max_consumed(cw, table_name, 'ConsumedWriteCapacityUnits', start, now)
        max_r = _max_consumed(cw, table_name, 'ConsumedReadCapacityUnits', start, now)
        if max_w > active_threshold or max_r > active_threshold:
            return {
                'action': 'skip',
                'reason': 'active',
                'idle_minutes': idle_minutes,
                'max_wcu_per_min': round(max_w, 1),
                'max_rcu_per_min': round(max_r, 1),
            }

    ddb.update_table(
        TableName=table_name,
        ProvisionedThroughput={'ReadCapacityUnits': base_units, 'WriteCapacityUnits': base_units},
    )
    return {
        'action': 'lowered',
        'table': table_name,
        'from_rcu': rcu,
        'from_wcu': wcu,
        'to': base_units,
        'idle_minutes': idle_minutes,
    }


def handler(event, _context):
    import boto3  # type: ignore
    event = event or {}
    idle_min = event.get('idle_minutes', IDLE_MINUTES)
    if isinstance(idle_min, bool) or not isinstance(idle_min, int) or idle_min < 0:
        idle_min = IDLE_MINUTES
    out = check_and_lower(
        ddb=boto3.client('dynamodb', region_name=REGION),
        cw=boto3.client('cloudwatch', region_name=REGION),
        idle_minutes=idle_min,
    )
    print(json.dumps(out, sort_keys=True))
    return out
