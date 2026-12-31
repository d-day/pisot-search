#!/usr/bin/env python3
"""Lower a DynamoDB piece table from the dashboard, confirmed by a Bark tap (cluster/relay/README.md).

The same desk as the CI limits (ci_limits.py): one-time token, only its hash kept, ten minutes, the
numbers kept here and never taken from the relay again.  When the phone confirms, it asks the relay for the
lowering (`POST /ddb/lower`, the token the two already share), and the relay asks the updater Lambda.

Off unless ORCH_DDB_LOWER=1.
"""
import re

import ci_limits

ICON = 'https://d-day.github.io/pisot-search/icons/fire.png'
TARGETS = (25, 100)
TABLE_RE = re.compile(r'[A-Za-z0-9._-]{3,255}')


class Desk(ci_limits.Desk):
    NAME = 'ddb-lower'
    LINK = 'ddb-lower'

    def fields(self, req):
        table, target, current = req.get('table'), req.get('target'), req.get('current')
        if not (isinstance(table, str) and TABLE_RE.fullmatch(table)):
            return None
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (target, current)):
            return None
        if target not in TARGETS or not target < current <= 700:
            return None
        return {'table': table, 'target': target, 'current': current}

    def notice(self, p):
        return 'Lower the piece table?', ('%s from %d to %d units. Tap to confirm. Valid 10 minutes.'
                                          % (p['table'], p['current'], p['target']))

    def short(self, p):
        return '%s %d -> %d' % (p['table'], p['current'], p['target'])

    def apply(self, p, now):
        status, reply = self.http('POST', self.relay.replace('/ddb-lower/', '/ddb/lower'), self.rtoken,
                                  {'target': p['target'], 'current': p['current'], 'table': p['table']})
        if status != 200 or not reply.get('ok'):
            raise ci_limits.Refused(str(reply.get('error') or 'the relay answered %s' % status))
