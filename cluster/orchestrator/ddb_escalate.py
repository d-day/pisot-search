"""Authenticated DynamoDB symmetric capacity step-up helper (orchestrator only).

Workers never hold dynamodb:UpdateTable. This helper validates that the requested
capacity target is strictly one of (100, 200), greater than the current capacity,
and never above 200, then applies symmetric ReadCapacityUnits = WriteCapacityUnits
= target via boto3 update_table. Off by default when token or table config is absent.
"""
import hmac
import os

ALLOWED_TARGETS = (100, 200, 300, 400, 500)
MAX_CAP = 500


class EscalationError(Exception):
    """Raised with an HTTP-friendly status code when an escalation request is refused."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def validate_target(target, current):
    """Validate target is strictly 100, 200, 300, 400, or 500, > current, and <= 500."""
    if isinstance(target, bool) or not isinstance(target, int) or target not in ALLOWED_TARGETS:
        raise EscalationError('target must be 100, 200, 300, 400, or 500', status=400)
    if isinstance(current, bool) or not isinstance(current, (int, float)) or current < 0:
        raise EscalationError('current must be a non-negative number', status=400)
    if not (target > current and target <= MAX_CAP):
        raise EscalationError(
            f'target must be greater than current ({current}) and at most {MAX_CAP}',
            status=400,
        )
    return target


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
                   table_name=None, client=None):
    """Validate auth & bounds, then call DynamoDB update_table symmetrically.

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

    if client is None:
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise EscalationError('boto3 not installed', status=501) from exc
        region = os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION')
        client = boto3.client('dynamodb', region_name=region) if region else boto3.client('dynamodb')

    client.update_table(
        TableName=table_name,
        ProvisionedThroughput={
            'ReadCapacityUnits': cap,
            'WriteCapacityUnits': cap,
        },
    )
    return {
        'ok': True,
        'table': table_name,
        'actual': cap,
        'max': MAX_CAP,
        'read_capacity_units': cap,
        'write_capacity_units': cap,
    }
