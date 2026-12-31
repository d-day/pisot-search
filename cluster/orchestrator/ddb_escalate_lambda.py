"""Lambda Function URL entry point for the DynamoDB capacity step-up (`pisot-ddb-escalate`).

`ddb_escalate.py` holds the rules; this file only reads the Function URL request and
writes the reply. The relay calls it with a POST: a JSON body `{target, current, ...}` and
an `Authorization: Bearer <token>` header. `action: "lower"` in the body lowers instead of raising. The token is the Lambda setting
`DDB_UPDATE_TOKEN`, the same name the relay uses. The table name comes from
`PISOT_DDB_TABLE`; a request may name another pool table, which must be in
`PISOT_DDB_TABLES` ("name:region,..."). In the zip this file is `lambda_function.py` (handler
`lambda_function.handler`) next to `ddb_escalate.py`; `deploy_ddb_escalate.sh` builds it.
"""
import base64
import json
import os

from ddb_escalate import EscalationError, escalate_table, lower_table

TOKEN_ENV = 'DDB_UPDATE_TOKEN'


def _reply(status, body):
    return {
        'statusCode': status,
        'headers': {'content-type': 'application/json'},
        'body': json.dumps(body, sort_keys=True),
    }


def _method(event):
    http = (event.get('requestContext') or {}).get('http') or {}
    return (http.get('method') or event.get('httpMethod') or 'POST').upper()


def _body(event):
    raw = event.get('body') or ''
    if event.get('isBase64Encoded') and raw:
        raw = base64.b64decode(raw).decode('utf-8')
    return json.loads(raw) if raw else {}


def handler(event, _context):
    event = event or {}
    if _method(event) != 'POST':
        return _reply(405, {'ok': False, 'error': 'POST only'})
    headers = {str(k).lower(): v for k, v in (event.get('headers') or {}).items()}
    try:
        body = _body(event)
    except (ValueError, UnicodeDecodeError):
        return _reply(400, {'ok': False, 'error': 'invalid JSON body'})
    if not isinstance(body, dict):
        return _reply(400, {'ok': False, 'error': 'body must be a JSON object'})
    try:
        common = {'auth_header': headers.get('authorization'),
                  'secret': os.environ.get(TOKEN_ENV, ''),
                  'table': body.get('table') or None}
        action = body.get('action') or 'raise'
        if action == 'lower':
            result = lower_table(body.get('target'), **common)
        elif action == 'raise':
            result = escalate_table(body.get('target'), body.get('current'), **common)
        else:
            raise EscalationError('action must be raise or lower', status=400)
    except EscalationError as exc:
        print(json.dumps({'ok': False, 'status': exc.status, 'error': str(exc)[:200]}))
        return _reply(exc.status, {'ok': False, 'error': str(exc)})
    except Exception as exc:  # the role may refuse or AWS may throttle; say so, never crash the URL
        print(json.dumps({'ok': False, 'status': 500, 'error': repr(exc)[:200]}))
        return _reply(500, {'ok': False, 'error': 'update failed: ' + type(exc).__name__})
    print(json.dumps({'ok': True, 'actual': result.get('actual')}))
    return _reply(200, result)
