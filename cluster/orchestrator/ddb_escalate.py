"""Authenticated DynamoDB symmetric capacity step-up helper (orchestrator only).

Workers never hold dynamodb:UpdateTable. This helper validates that the requested
capacity target is strictly one of (100, 200, 300, 400, 500, 600, 700), greater than both
the caller's current value and the table's live capacity (via describe_table),
and never above 700, then applies symmetric ReadCapacityUnits = WriteCapacityUnits
= target via boto3 update_table. Off by default when token or table config is absent.
"""
import hmac
import os

ALLOWED_TARGETS = (100, 200, 300, 400, 500, 600, 700)
MAX_CAP = 700


class EscalationError(Exception):
    """Raised with an HTTP-friendly status code when an escalation request is refused."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def validate_target(target, current):
    """Validate target is strictly 100 to 700 in steps of 100, > current, and <= 700."""
    if isinstance(target, bool) or not isinstance(target, int) or target not in ALLOWED_TARGETS:
        raise EscalationError('target must be 100, 200, 300, 400, 500, 600, or 700', status=400)
    if isinstance(current, bool) or not isinstance(current, (int, float)) or current < 0:
        raise EscalationError('current must be a non-negative number', status=400)
    if not (target > current and target <= MAX_CAP):
        raise EscalationError(
            f'target must be greater than current ({current}) and at most {MAX_CAP}',
            status=400,
        )
    return target


def serves(tables_text):
    """{table: region} of the pool tables this updater serves, from PISOT_DDB_TABLES ("name:region,...")."""
    out = {}
    for part in (tables_text or '').split(','):
        if part.strip():
            name, _, region = part.strip().partition(':')
            if name and region:
                out[name] = region
    return out


def verify_bearer(auth_header, secret):
    """Timing-safe Bearer token verification. Empty secret means disabled."""
    if not secret:
        raise EscalationError('escalation disabled', status=503)
    if not auth_header or not auth_header.startswith('Bearer '):
        raise EscalationError('unauthorized', status=401)
    token = auth_header[len('Bearer '):]
    if not hmac.compare_digest(token.encode('utf-8'), secret.encode('utf-8')):
        raise EscalationError('unauthorized', status=401)


def escalate_table(target, current, *, auth_header=None, secret=None,
                   table_name=None, client=None, table=None, tables=None):
    """Validate auth & bounds, then call DynamoDB update_table symmetrically.

    `table` (from the request) names one of the pool tables in PISOT_DDB_TABLES; left out, the
    default table PISOT_DDB_TABLE is raised, as before.  Any other name is refused.

    Returns a JSON-serializable dict describing the updated capacity.
    """
    if secret is None:
        secret = os.environ.get('PISOT_DDB_ESCALATE_TOKEN', '')
    verify_bearer(auth_header, secret)
    cap = validate_target(target, current)

    if table_name is None:
        table_name = os.environ.get('PISOT_DDB_TABLE', '')
    if not table_name:
        raise EscalationError('dynamodb table not configured', status=501)
    table_region = None
    if table:
        if not isinstance(table, str):
            raise EscalationError('table must be a table name', status=400)
        pool = serves(tables if tables is not None else os.environ.get('PISOT_DDB_TABLES', ''))
        if table != table_name and table not in pool:
            raise EscalationError(f'table {table} is not served here', status=400)
        table_name, table_region = table, pool.get(table)

    if client is None:
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise EscalationError('boto3 not installed', status=501) from exc
        region = table_region or os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION')
        client = boto3.client('dynamodb', region_name=region) if region else boto3.client('dynamodb')

    if hasattr(client, 'describe_table'):
        desc = None
        try:
            desc = client.describe_table(TableName=table_name)
        except Exception as exc:
            code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
            if code == 'ResourceNotFoundException':
                raise EscalationError(f'table not found: {table_name}', status=404) from exc
            if code in ('AccessDenied', 'AccessDeniedException', 'UnauthorizedOperation'):
                # Live pisot-ddb-escalate-role may only grant dynamodb:UpdateTable.
                # Fall back to caller-supplied current until DescribeTable is added.
                print(f'warning: describe_table denied ({code}); using caller current={current}', flush=True)
            else:
                raise EscalationError(f'describe_table failed: {exc}', status=502) from exc
        if desc is not None:
            table = (desc or {}).get('Table') or {}
            status = table.get('TableStatus')
            if status and status != 'ACTIVE':
                raise EscalationError(f'table is {status}; wait until ACTIVE', status=409)
            pt = table.get('ProvisionedThroughput') or {}
            live_cap = max(int(pt.get('ReadCapacityUnits', 0) or 0),
                           int(pt.get('WriteCapacityUnits', 0) or 0))
            cap = validate_target(cap, max(current, live_cap))

    try:
        client.update_table(
            TableName=table_name,
            ProvisionedThroughput={
                'ReadCapacityUnits': cap,
                'WriteCapacityUnits': cap,
            },
        )
    except Exception as exc:
        code = getattr(exc, 'response', {}).get('Error', {}).get('Code', '')
        if code == 'ResourceInUseException':
            raise EscalationError('table is already updating', status=409) from exc
        if code == 'ValidationException':
            raise EscalationError(f'dynamodb rejected update: {exc}', status=400) from exc
        raise
    return {
        'ok': True,
        'table': table_name,
        'actual': cap,
        'max': MAX_CAP,
        'read_capacity_units': cap,
        'write_capacity_units': cap,
    }
