"""Why does a node's worker fail to import boto3 although the node installed the pinned library?

A read-only diagnostic for one program job (docs/JOBS.md, "Program jobs"). It writes what it
finds to {out}/diag.txt and to its own output (program.log). It changes nothing except what
cluster/node/aws_lib.py already does for the node: it runs that same command, the one run.sh runs
before every job, and keeps its stdout and stderr.

Usage: diag.py <out dir> <code dir>
Exit status: always 0, so a finding is never mistaken for a failed job.
"""
import os
import platform
import re
import subprocess
import sys
import traceback

OUT = sys.argv[1]
CODE = sys.argv[2]
LINES = []

# Text that names an account, a machine or a bucket never goes into the output.
PRIVATE = (
    re.compile(r'arn:aws[a-z-]*:\S+'), re.compile(r'(?:s3|gs)://\S+'),
    re.compile(r'ocid1\.[a-z0-9._-]+', re.I), re.compile(r'\bi-[0-9a-f]{8,17}\b'),
    re.compile(r'(?<!\d)\d{12}(?!\d)'), re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])'),
)


def clean(text):
    for rx in PRIVATE:
        text = rx.sub('<hidden>', text)
    return text


def say(text=''):
    text = clean(str(text))
    LINES.append(text)
    print(text, flush=True)


def head(title):
    say()
    say(f'== {title}')


def tb():
    return clean(traceback.format_exc(limit=6)).rstrip()


def tail(path, n=40):
    try:
        with open(path, errors='replace') as f:
            rows = f.read().splitlines()[-n:]
        say(f'{path}: {len(rows)} last lines')
        for r in rows:
            say('  | ' + r)
    except OSError as e:
        say(f'{path}: cannot read ({e.__class__.__name__}: {e.strerror})')


def listing(path, limit=40):
    try:
        names = sorted(os.listdir(path))
    except OSError as e:
        say(f'{path}: cannot list ({e.__class__.__name__}: {e.strerror})')
        return
    say(f'{path}: {len(names)} entries')
    for n in names[:limit]:
        p = os.path.join(path, n)
        kind = 'dir ' if os.path.isdir(p) else 'file'
        say(f'  {kind} {n}')
    if len(names) > limit:
        say(f'  ... {len(names) - limit} more')


def run(cmd, env=None, timeout=300):
    say('$ ' + ' '.join(cmd))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout, stdin=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001 - this is a diagnostic
        say(f'  could not run: {e!r}')
        return None
    say(f'  exit status {p.returncode}')
    for label, text in (('stdout', p.stdout), ('stderr', p.stderr)):
        for r in text.splitlines()[-30:]:
            say(f'  {label}| {r}')
    return p


def main():
    head('1. The program\'s own Python')
    say(f'python {sys.version.split()[0]} at {sys.executable}; {platform.machine()}; {platform.platform()}')
    say(f'user id {os.getuid()}; working dir {os.getcwd()}')
    say(f'sys.path: {sys.path}')

    head('2. Settings the program was given (names of other PISOT_ settings only)')
    for k in ('PISOT_AWS_LIB_DIR', 'PISOT_AWS_LIB', 'PISOT_TEST_AWS_LIB', 'PISOT_DATA', 'PISOT_SRC',
              'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'HOME'):
        say(f'{k} = {os.environ.get(k, "(not set)")}')
    say('other PISOT_ names set: ' + ' '.join(sorted(k for k in os.environ if k.startswith('PISOT_')
                                                  and k not in ('PISOT_AWS_LIB_DIR', 'PISOT_AWS_LIB',
                                                                'PISOT_TEST_AWS_LIB', 'PISOT_DATA', 'PISOT_SRC'))))

    data = os.environ.get('PISOT_DATA') or '/var/lib/pisot/data'
    root = os.path.abspath(os.path.join(data, '..', 'aws_lib'))
    head('3. The node\'s library folder and its log')
    say(f'data dir {data}; library root {root}')
    listing(root)
    for sub in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        p = os.path.join(root, sub)
        if os.path.isdir(p):
            listing(p, limit=25)
    tail(os.path.join(data, 'aws_lib.log'))
    for cand in ('aws_lib.txt',):
        p = os.path.join(CODE, 'cluster', 'node', cand)
        try:
            say(f'{cand} in this commit: ' + ' | '.join(
                l.strip() for l in open(p) if l.strip() and not l.startswith('#')))
        except OSError as e:
            say(f'{cand}: cannot read ({e.strerror})')

    head('4. The command run.sh runs before every job, run again with its output kept')
    say('This only installs or confirms the node\'s pinned folder, as run.sh does.')
    p = run([sys.executable, os.path.join(CODE, 'cluster', 'node', 'aws_lib.py'), '--root', root])
    folder = ''
    if p is not None and p.returncode == 0:
        folder = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ''
    say(f'aws_lib.py gave the folder: {folder or "(nothing)"}')
    after = os.environ.get('PISOT_AWS_LIB_DIR') or folder

    head('5. import boto3 in a clean process, three ways')
    base = {k: v for k, v in os.environ.items() if k not in ('PISOT_AWS_LIB_DIR', 'PYTHONPATH')}
    code = 'import sys; import boto3, botocore; print(boto3.__version__, botocore.__version__, boto3.__file__)'
    say('(a) as the worker would have it if PISOT_AWS_LIB_DIR were not passed at all')
    run([sys.executable, '-c', code], env=base)
    if after:
        say('(b) with the folder first on sys.path, as s3_queue.py does when it is passed')
        run([sys.executable, '-c', f'import sys; sys.path.insert(0, {after!r})\n{code}'], env=base)
        say('(c) with the folder in PYTHONPATH')
        run([sys.executable, '-c', code], env=dict(base, PYTHONPATH=after))

    head('6. The repository\'s own code, with and without the folder passed')
    probe = (
        "import os, sys\n"
        f"sys.path.insert(0, {os.path.join(CODE, 'cluster')!r})\n"
        "try:\n"
        "    import s3_queue\n"
        "    b = s3_queue.boto3\n"
        "    print('s3_queue.boto3 =', None if b is None else (b.__version__, b.__file__))\n"
        "    print('pinned:', None if b is None else s3_queue._pinned())\n"
        "except Exception as e:\n"
        "    import traceback; traceback.print_exc(limit=4)\n"
        "try:\n"
        "    import work_list_s3\n"
        "    c = work_list_s3.make_client()\n"
        "    print('work_list_s3.make_client(): ok')\n"
        "except Exception as e:\n"
        "    print('work_list_s3.make_client():', type(e).__name__, e, '| cause:', repr(e.__cause__))\n"
    )
    say('(a) PISOT_AWS_LIB_DIR not passed')
    run([sys.executable, '-c', probe], env=base)
    if after:
        say('(b) PISOT_AWS_LIB_DIR passed')
        run([sys.executable, '-c', probe], env=dict(base, PISOT_AWS_LIB_DIR=after))
        say('(c) the worker\'s order: work_list_s3 imported first, s3_queue never, folder passed')
        only = probe.split("try:\n    import work_list_s3")[1]
        run([sys.executable, '-c', f"import os, sys\nsys.path.insert(0, {os.path.join(CODE, 'cluster')!r})\n"
                                    "try:\n    import work_list_s3" + only],
            env=dict(base, PISOT_AWS_LIB_DIR=after))

    head('7. System Python packages that could shadow the folder')
    run([sys.executable, '-m', 'pip', 'list', '--format=freeze'], timeout=60)


if __name__ == '__main__':
    try:
        main()
    except Exception:  # noqa: BLE001
        say('the diagnostic itself failed:')
        say(tb())
    finally:
        try:
            os.makedirs(OUT, exist_ok=True)
            tmp = os.path.join(OUT, 'diag.txt.tmp')
            with open(tmp, 'w') as f:
                f.write('\n'.join(LINES) + '\n')
            os.replace(tmp, os.path.join(OUT, 'diag.txt'))
        except OSError as e:
            print(f'could not write diag.txt: {e}', flush=True)
    sys.exit(0)
