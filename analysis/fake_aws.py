#!/usr/bin/env python3
"""A local stand-in for the aws CLI calls the queue and watcher make, so tests
can run several real workers against one shared "bucket" with no cloud.

Objects are files under $FAKE_AWS_ROOT/<bucket>/<key>. One file lock makes the
conditional puts atomic across processes, as S3's are. Anything not listed
below exits 2, so a test cannot quietly depend on an unsupported call.
"""
import datetime
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def etag(path):
    with open(path, 'rb') as f:
        return '"' + hashlib.md5(f.read()).hexdigest() + '"'


def main(argv):
    root = os.environ['FAKE_AWS_ROOT']
    os.makedirs(root, exist_ok=True)

    def path_of(bucket, key):
        return os.path.join(root, bucket, key)

    def split_uri(uri):
        bucket, _, key = uri[len('s3://'):].partition('/')
        return path_of(bucket, key)

    # FAKE_AWS_FAIL=<text>: any call whose words contain the text fails, as a network
    # error would. For tests of what happens when a copy fails.
    fail = os.environ.get('FAKE_AWS_FAIL')
    if fail and fail in ' '.join(argv):
        print(f'fake_aws: failing on purpose ({fail})', file=sys.stderr)
        return 1
    with open(os.path.join(root, '.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cmd, args = argv[:2], argv[2:]
        if cmd == ['s3api', 'put-object']:
            p = path_of(opt(args, '--bucket'), opt(args, '--key'))
            if '--if-none-match' in args and os.path.exists(p):
                return 254
            want = opt(args, '--if-match')
            if want and (not os.path.exists(p) or etag(p) != want):
                return 254
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copyfile(opt(args, '--body'), p + '.tmp')
            os.replace(p + '.tmp', p)
            return 0
        if cmd == ['s3api', 'head-object']:
            p = path_of(opt(args, '--bucket'), opt(args, '--key'))
            if not os.path.exists(p):
                return 254
            print(etag(p))
            return 0
        if cmd == ['s3api', 'get-object']:
            p = path_of(opt(args, '--bucket'), opt(args, '--key'))
            if not os.path.exists(p):
                print('aws: [ERROR]: An error occurred (NoSuchKey) when calling the GetObject operation: '
                      'The specified key does not exist.', file=sys.stderr)
                return 254
            shutil.copyfile(p, args[-1])
            return 0
        if cmd == ['s3api', 'delete-object']:
            p = path_of(opt(args, '--bucket'), opt(args, '--key'))
            if os.path.exists(p):
                os.remove(p)
            return 0
        if cmd == ['s3api', 'list-objects-v2']:
            base = os.path.join(root, opt(args, '--bucket'))
            prefix, found = opt(args, '--prefix', ''), []
            for d, _, files in os.walk(base):
                for name in files:
                    p = os.path.join(d, name)
                    key = os.path.relpath(p, base)
                    if key.startswith(prefix) and not name.endswith('.tmp'):
                        ts = datetime.datetime.fromtimestamp(os.path.getmtime(p),
                                                             datetime.timezone.utc)
                        found.append({'Key': key, 'LastModified': ts.isoformat(),
                                      'ETag': etag(p)})
            print(json.dumps({'Contents': found} if found else {}))
            return 0
        if cmd == ['s3', 'cp']:
            src, dst = args[:2]
            src = split_uri(src) if src.startswith('s3://') else src
            if not os.path.exists(src):
                print('fatal error: An error occurred (404) when calling the HeadObject operation: '
                      'Key does not exist', file=sys.stderr)
                return 1
            if dst == '-':
                with open(src, 'rb') as f:
                    sys.stdout.buffer.write(f.read())
                return 0
            dst = split_uri(dst) if dst.startswith('s3://') else dst
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst + '.tmp')
            os.replace(dst + '.tmp', dst)
            return 0
        if cmd == ['s3', 'sync']:
            # Folder to folder, either way. As aws does: a file that is new or differs in size is
            # copied. One of the same size goes up when the local file is newer. It comes down only
            # when the local file is newer, or with --exact-timestamps when the times differ.
            src, dst = (split_uri(x) if x.startswith('s3://') else x for x in args[:2])
            down = args[0].startswith('s3://')
            skip = [args[i + 1] for i, a in enumerate(args) if a == '--exclude']
            for d, _, files in os.walk(src):
                for name in files:
                    if name.endswith('.tmp'):
                        continue
                    s = os.path.join(d, name)
                    if any(fnmatch.fnmatchcase(os.path.relpath(s, src), pattern) for pattern in skip):
                        continue
                    t = os.path.join(dst, os.path.relpath(s, src))
                    if os.path.exists(t) and os.path.getsize(t) == os.path.getsize(s):
                        there, here = os.path.getmtime(t), os.path.getmtime(s)
                        if '--exact-timestamps' in args and down:
                            same = there == here
                        else:
                            same = there <= here if down else there >= here
                        if same:
                            continue
                    os.makedirs(os.path.dirname(t), exist_ok=True)
                    shutil.copyfile(s, t + '.tmp')
                    if down:        # aws gives a fetched file the time it has in S3
                        shutil.copystat(s, t + '.tmp')
                    os.replace(t + '.tmp', t)
            return 0
        if cmd == ['s3', 'ls']:
            d = split_uri(args[0])
            names = [n for n in sorted(os.listdir(d)) if not re.search(r'\.tmp$', n)] \
                if os.path.isdir(d) else []
            for n in names:
                print(f'2026-01-01 00:00:00 1 {n}')
            return 0 if names else 1
    print('fake_aws: unsupported call: ' + ' '.join(argv), file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
