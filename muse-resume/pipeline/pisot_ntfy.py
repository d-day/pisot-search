#!/usr/bin/env python3
"""Push notices to the operator's phone through ntfy.sh.

Every node-agent sender goes through here so they agree on the topic and the
title. The topic comes from PISOT_NTFY_TOPIC (NTFY_TOPIC is accepted for older
scripts). There is no default topic: with neither set, nothing is sent.

Titles are "<node>: <text>", where <node> is PISOT_NODE_NAME (the cluster name,
which includes the region) or the hostname. Keep <text> and body lines short:
phone notifications wrap past about 28 characters. docs/NOTIFICATIONS.md lists
every notice.

CLI (used by cluster/node/run.sh):
  python3 pisot_ntfy.py --title "job done" [--priority high] [--tags tada] BODY
"""
import argparse
import os
import socket
import sys
import urllib.parse
import urllib.request

PRIORITIES = ('min', 'low', 'default', 'high', 'urgent')


def topic(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_NTFY_TOPIC') or env.get('NTFY_TOPIC') or '').strip()


def node_name(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_NODE_NAME') or '').strip() or socket.gethostname()


def title_for(text, env=None):
    return f'{node_name(env)}: {text}'


def build_request(topic_, title, body, priority='default', tags=''):
    # HTTP headers are latin-1; keep titles ASCII so a stray symbol cannot
    # make the whole send fail.
    headers = {'Title': title.encode('ascii', 'replace').decode('ascii'),
               'Priority': priority if priority in PRIORITIES else 'default'}
    if tags:
        headers['Tags'] = tags
    return urllib.request.Request(
        'https://ntfy.sh/' + urllib.parse.quote(topic_, safe=''),
        data=body.encode('utf-8'), headers=headers, method='POST')


def send(text, body, priority='default', tags='', env=None, opener=None, to=None):
    """Send a notice titled '<node>: <text>'. True if sent. Never raises.
    `to` overrides the topic from the environment (an empty string sends nothing)."""
    t = topic(env) if to is None else to.strip()
    if not t:
        return False
    req = build_request(t, title_for(text, env), body, priority, tags)
    try:
        (opener or urllib.request.urlopen)(req, timeout=15).read()
        return True
    except Exception as e:  # a failed notice must never stop the caller
        print(f'[ntfy] send failed: {e}', file=sys.stderr, flush=True)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description='Send one ntfy notice.')
    ap.add_argument('--title', required=True, help='short text after "<node>: "')
    ap.add_argument('--priority', default='default', choices=PRIORITIES)
    ap.add_argument('--tags', default='', help='ntfy tags (emoji names), comma separated')
    ap.add_argument('body', nargs='?', default='', help='message body; "-" reads stdin')
    a = ap.parse_args(argv)
    body = sys.stdin.read() if a.body == '-' else a.body
    send(a.title, body or a.title, a.priority, a.tags)
    return 0


if __name__ == '__main__':
    sys.exit(main())
