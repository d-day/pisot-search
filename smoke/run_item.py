"""One item of a work-list smoke test: wait, then say who ran it and on which attempt.

  run_item.py <payload file> <item output folder>

The payload is {"k": n, "sleep_s": seconds}.  The result says which node ran the item and on
which attempt, so a take-over by another node can be seen in it.
"""
import json
import os
import socket
import sys
import time

payload = json.load(open(sys.argv[1]))
out = sys.argv[2]
time.sleep(float(payload.get('sleep_s', 5)))
result = {'complete': True, 'k': payload.get('k'), 'item': os.environ.get('PISOT_ITEM_ID'),
          'attempt': int(os.environ.get('PISOT_ITEM_ATTEMPT', '0')), 'host': socket.gethostname()}
with open(os.path.join(out, 'result.json'), 'w') as f:
    json.dump(result, f)
with open(os.path.join(out, 'note.txt'), 'w') as f:
    f.write('item %s, attempt %s, on %s\n' % (result['item'], result['attempt'], result['host']))
print('item', result['item'], 'attempt', result['attempt'], 'done')
