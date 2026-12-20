"""One controller, one outstanding command. Rotate the ticket before side effects."""
import json
import secrets
import time
from engine import number


class Mailbox:
    def __init__(self, fleet, bucket):
        self.fleet = fleet
        self.bucket = bucket
        self.ticket = secrets.token_hex(16)
        self.receipt = None

    def publish(self):
        f = self.fleet
        doc = dict(**f.state, view=f.view, enabled=f.cfg['enabled'],
                   ticket=self.ticket, receipt=self.receipt, published=int(time.time()))
        blob = self.bucket.blob('panel/state.json')
        blob.cache_control = 'private, no-store'
        blob.upload_from_string(json.dumps(doc, allow_nan=False), content_type='application/json',
                                timeout=8, retry=None)

    def poll(self):
        ticket = self.ticket
        blob = self.bucket.get_blob('commands/'+ticket, timeout=5, retry=None)
        if blob is None:
            return False
        if blob.size <= 1024 and not blob.content_encoding:
            raw = blob.download_as_bytes(if_generation_match=blob.generation,
                                         timeout=5, retry=None, raw_download=True)
        else:
            raw = b''
        self.ticket = secrets.token_hex(16)
        try:
            body = json.loads(raw)
            if not isinstance(body,dict) or set(body) != {'op','key','amount','issued','ticket'}:
                raise ValueError('Malformed command')
            op, key, amount = body['op'], body['key'], body['amount']
            if body['ticket'] != ticket or not isinstance(key,str) or not isinstance(op,str):
                raise ValueError('Invalid ticket or command')
            now = time.time()
            if not all(number(t) and -10 <= now-t <= 120 for t in
                       (body['issued'], blob.time_created.timestamp())):
                raise ValueError('Expired command')
            if op in ('arm','disarm','stop-all'):
                valid = key == ''
            elif op == 'budget':
                valid = (key in self.fleet.nodes or key == 'fleet') and number(amount) and 0 < amount <= 100000
            else:
                valid = op in ('resume','manage','pause','restart') and key in self.fleet.nodes
            if not valid or (op!='budget' and amount is not None):
                raise ValueError('Invalid command')
            result = self.fleet.command(op,key,amount)
            status = 'Provider error' if result is False else 'Processed. Check provider states.'
        except (ValueError, TypeError, OverflowError, RecursionError):
            status = 'Rejected. Check age, access, power and budgets.'
        except Exception as exc:
            status = 'Uncertain outcome. Check activity before retrying.'
            print('Command failure',type(exc).__name__,flush=True)
        self.receipt = {'ticket':ticket,'status':status}
        self.fleet.save('Queue '+ticket[:8]+' '+status)
        return True
