#!/usr/bin/env python3
"""Decide which node announces that the whole fleet's job is finished.

A worker exits 0 only when every cell in the S3 queue is done, so several
nodes can reach that point. Each one calls this; the first to create
<queue>/fleet/finished.json (a conditional put, the same mechanism as task
claims) wins and announces it. Exit 0 and print the number of done cells if
this node won; exit 1 if another node already did; exit 2 on an error.
"""
import argparse
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from s3_queue import S3WorkQueue  # noqa: E402


def claim(q, node):
    """(won, cells done)."""
    done = len(q.list_done())
    body = json.dumps({'node': node, 'host': socket.gethostname(),
                       'ts': int(time.time()), 'done': done}).encode('utf-8')
    return q._put(q._k('fleet', 'finished'), body, if_none_match=True), done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--s3-queue', required=True)
    ap.add_argument('--node', default=os.environ.get('PISOT_NODE_NAME') or socket.gethostname())
    a = ap.parse_args(argv)
    try:
        won, done = claim(S3WorkQueue(a.s3_queue), a.node)
    except Exception as e:
        print(f'fleet_done: {e}', file=sys.stderr)
        return 2
    if won:
        print(done)
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
