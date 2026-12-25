#!/usr/bin/env python3
"""Put the pinned AWS library (aws_lib.txt) in a folder of its own on this node.

    python3 aws_lib.py --root DIR     install if needed, print the folder; exit 1 if there is none

run.sh calls this at each start when PISOT_AWS_LIB=1, and passes the folder on as
PISOT_AWS_LIB_DIR. cluster/s3_queue.py then calls S3 from inside the running program
instead of starting the `aws` command for every call.

The system's Python packages are not touched, so the `aws` command keeps the versions it
was installed with. No root is needed, so nodes that are already deployed get the library
the same way as new ones. The install happens once per version of aws_lib.txt.

Any failure prints the reason and exits 1, and the node then uses the `aws` command as
before. A failed install is not tried again for 10 minutes, so a node that restarts often
does not wait for pip each time.
"""
import argparse
import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIST = os.path.join(HERE, 'aws_lib.txt')
PIP_TIMEOUT = 180
RETRY_SEC = 600

# Run with the new folder first on the path. The queue is only safe with conditional
# writes, so a library without them is refused here, before any worker relies on it.
VERIFY = '''
import sys
sys.path.insert(0, sys.argv[1])
import boto3, botocore
if not botocore.__file__.startswith(sys.argv[1]):
    sys.exit(f"botocore came from {botocore.__file__}")
client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
members = client.meta.service_model.operation_model("PutObject").input_shape.members
if not {"IfNoneMatch", "IfMatch"} <= set(members):
    sys.exit("PutObject has no IfNoneMatch and IfMatch")
print(f"boto3 {boto3.__version__}, botocore {botocore.__version__}")
'''


def log(msg):
    print(f'[aws-lib] {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())} {msg}', file=sys.stderr, flush=True)


def folder(root, req=LIST):
    """The folder for this list and this Python version."""
    with open(req, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:12]
    return os.path.join(root, f'py{sys.version_info[0]}.{sys.version_info[1]}-{digest}')


def run(cmd, timeout):
    """(ok, last output). Never raises."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, repr(e)[:300]
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()[-300:]


def ensure(root, req=LIST, python=sys.executable, now=time.time):
    """The folder with the library, installed now if needed, or None."""
    root = os.path.abspath(root)
    dest = folder(root, req)
    if os.path.isfile(os.path.join(dest, '.ready')):
        return dest
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, '.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)       # two starts at once: the second one waits
        if os.path.isfile(os.path.join(dest, '.ready')):
            return dest
        failed = dest + '.failed'
        try:
            age = now() - os.path.getmtime(failed)
        except OSError:
            age = RETRY_SEC
        if 0 <= age < RETRY_SEC:
            log(f'the install failed {age:.0f} s ago; next try after {RETRY_SEC} s')
            return None
        tmp, t0 = os.path.join(root, 'tmp'), now()
        shutil.rmtree(tmp, ignore_errors=True)  # left by an install that was cut off
        ok, out = run([python, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check',
                       '--no-cache-dir', '--no-deps', '--only-binary=:all:', '--require-hashes',
                       '--break-system-packages', '--target', tmp, '-r', req], PIP_TIMEOUT)
        if ok:
            ok, out = run([python, '-c', VERIFY, tmp], 60)
        if not ok:
            shutil.rmtree(tmp, ignore_errors=True)
            open(failed, 'w').close()
            log(f'install failed: {out}')
            return None
        with open(os.path.join(tmp, '.ready'), 'w') as f:
            f.write(out + '\n')
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
        if os.path.exists(failed):
            os.remove(failed)
        log(f'installed {out} in {now() - t0:.1f} s: {dest}')
        return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', required=True, help='folder that holds one subfolder per version')
    try:
        dest = ensure(ap.parse_args(argv).root)
    except OSError as e:
        log(f'install failed: {e}')
        dest = None
    if dest is None:
        return 1
    print(dest)
    return 0


if __name__ == '__main__':
    sys.exit(main())
