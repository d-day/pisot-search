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
STATUS_BUCKET = os.environ.get('STATUS_S3_BUCKET', '').strip()
STATUS_KEY = os.environ.get('STATUS_S3_KEY', 'status_ddb.json').strip() or 'status_ddb.json'
STATUS_REGION = os.environ.get('STATUS_S3_REGION', 'us-east-2').strip() or 'us-east-2'
HARD_MAX_UNITS = int(os.environ.get('HARD_MAX_UNITS', '500'))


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


def _publish_status(s3, bucket, key, *, table_name, rcu, wcu, result, now):
    if not s3 or not bucket:
        return
    doc = {
        'table': table_name,
        'actual': max(int(rcu), int(wcu)),
        'rcu': int(rcu),
        'wcu': int(wcu),
        'max': HARD_MAX_UNITS,
        'action': result.get('action'),
        'reason': result.get('reason'),
        'ts': int(now.timestamp()),
    }
    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=json.dumps(doc, sort_keys=True).encode('utf-8'),
            ContentType='application/json',
            CacheControl='no-cache, max-age=0',
        )
    except Exception as exc:
        print(json.dumps({'status_publish_error': str(exc)[:200]}, sort_keys=True))


def check_and_lower(*, ddb, cw, s3=None, status_bucket=STATUS_BUCKET, status_key=STATUS_KEY,
                    table_name=TABLE_NAME, base_units=BASE_UNITS,
                    idle_minutes=IDLE_MINUTES, active_threshold=ACTIVE_SUM_THRESHOLD,
                    now=None):
    """Describe table, check cooldown and CloudWatch activity, and lower directly to base_units."""
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    table = ddb.describe_table(TableName=table_name)['Table']
    pt = table.get('ProvisionedThroughput') or {}
    rcu = int(pt.get('ReadCapacityUnits', 0))
    wcu = int(pt.get('WriteCapacityUnits', 0))

    def _done(out, *, final_rcu=rcu, final_wcu=wcu):
        _publish_status(s3, status_bucket, status_key, table_name=table_name,
                        rcu=final_rcu, wcu=final_wcu, result=out, now=now)
        return out

    if table.get('TableStatus') != 'ACTIVE':
        return _done({'action': 'skip', 'reason': f"status_{table.get('TableStatus')}"})
    if (table.get('BillingModeSummary') or {}).get('BillingMode') == 'PAY_PER_REQUEST':
        return _done({'action': 'noop', 'reason': 'on_demand'})

    if rcu <= base_units and wcu <= base_units:
        return _done({'action': 'noop', 'reason': 'already_base', 'rcu': rcu, 'wcu': wcu})

    dec_today = int(pt.get('NumberOfDecreasesToday', 0))
    last_dec = pt.get('LastDecreaseDateTime')
    if dec_today >= 4 and last_dec is not None:
        if last_dec.tzinfo is None:
            last_dec = last_dec.replace(tzinfo=datetime.timezone.utc)
        elapsed = (now - last_dec).total_seconds()
        if elapsed < 3600:
            return _done({
                'action': 'skip',
                'reason': 'decrease_cooldown',
                'decreases_today': dec_today,
                'retry_in_sec': int(3600 - elapsed),
            })

    last_inc = pt.get('LastIncreaseDateTime')
    if idle_minutes > 0 and last_inc is not None:
        if last_inc.tzinfo is None:
            last_inc = last_inc.replace(tzinfo=datetime.timezone.utc)
        inc_elapsed = (now - last_inc).total_seconds()
        if inc_elapsed < idle_minutes * 60:
            return _done({
                'action': 'skip',
                'reason': 'recently_raised',
                'retry_in_sec': int(idle_minutes * 60 - inc_elapsed),
            })

    if idle_minutes > 0:
        start = now - datetime.timedelta(minutes=idle_minutes)
        max_w = _max_consumed(cw, table_name, 'ConsumedWriteCapacityUnits', start, now)
        max_r = _max_consumed(cw, table_name, 'ConsumedReadCapacityUnits', start, now)
        if max_w > active_threshold or max_r > active_threshold:
            return _done({
                'action': 'skip',
                'reason': 'active',
                'idle_minutes': idle_minutes,
                'max_wcu_per_min': round(max_w, 1),
                'max_rcu_per_min': round(max_r, 1),
            })

    try:
        ddb.update_table(
            TableName=table_name,
            ProvisionedThroughput={'ReadCapacityUnits': base_units, 'WriteCapacityUnits': base_units},
        )
    except Exception as exc:
        code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
        if code == 'ResourceInUseException':
            return _done({'action': 'skip', 'reason': 'updating'})
        raise
    return _done({
        'action': 'lowered',
        'table': table_name,
        'from_rcu': rcu,
        'from_wcu': wcu,
        'to': base_units,
        'idle_minutes': idle_minutes,
    }, final_rcu=base_units, final_wcu=base_units)


def handler(event, _context):
    import boto3  # type: ignore
    event = event or {}
    idle_min = event.get('idle_minutes', IDLE_MINUTES)
    if isinstance(idle_min, bool) or not isinstance(idle_min, int) or idle_min < 0:
        idle_min = IDLE_MINUTES
    s3 = boto3.client('s3', region_name=STATUS_REGION) if STATUS_BUCKET else None
    out = check_and_lower(
        ddb=boto3.client('dynamodb', region_name=REGION),
        cw=boto3.client('cloudwatch', region_name=REGION),
        s3=s3,
        idle_minutes=idle_min,
    )
    print(json.dumps(out, sort_keys=True))
    return out
