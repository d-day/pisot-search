"""Read-only completion sources and monotone runtime exclusions for a single run."""
import json
import os
import re
import time


def label(key):
    case, t, delta, L = key
    return f'{case}_{t}_d{delta}_L{L}'


def remote_done(queue):
    keys = set()
    for name in queue.list_done():
        m = re.fullmatch(r'([AB])_(\d+)_d([01])_L(\d+)', name)
        if m:
            keys.add((m[1], int(m[2]), int(m[3]), int(m[4])))
    return keys


class Results:
    """Tail complete lines. An atomic replacement starts a fresh scan.

    With archive_dir, cells kept as files under the committed ledger/ folder count
    as done too (read from file names only, so no big file is opened).
    """
    def __init__(self, path, archive_dir=None):
        self.path = path
        self.archive_dir = archive_dir
        self.identity = None
        self.offset = 0

    def archived(self):
        if not self.archive_dir:
            return set()
        import committed_ledger
        return committed_ledger.archived_keys(self.archive_dir)

    def read(self):
        keys = self.archived()
        try:
            stream = open(self.path, 'rb')
        except FileNotFoundError:
            return keys
        with stream:
            st = os.fstat(stream.fileno())
            identity = st.st_dev, st.st_ino
            if identity == self.identity and self.offset <= st.st_size:
                stream.seek(self.offset)
            while True:
                pos = stream.tell()
                line = stream.readline()
                if not line:
                    break
                if line.strip():
                    try:
                        row = json.loads(line)
                        keys.add((row['case'], row['t'], row['delta'], row['L']))
                    except ValueError:
                        if not line.endswith(b'\n'):
                            break
                        raise
            self.identity, self.offset = identity, pos
        return keys


class Exclusions:
    """Explicit, append-only exact keys. No executable config or implicit caps."""
    def __init__(self, path):
        self.path = path
        self.version = 0
        self.keys = set()

    def refresh(self):
        if not self.path:
            return False
        with open(self.path, encoding='utf8') as src:
            data = json.load(src)
        if not isinstance(data, dict) or set(data) != {'version', 'trace_k', 'exclude'}:
            raise ValueError('expected version, trace_k and exclude')
        version = data['version']
        if (type(version) is not int or version < 1 or data['trace_k'] != 2
                or not isinstance(data['exclude'], list)):
            raise ValueError('invalid trace -2 exclusions')
        keys = set()
        for row in data['exclude']:
            if not (isinstance(row, list) and len(row) == 4 and row[0] in ('A','B')
                    and all(type(x) is int for x in row[1:])
                    and 1 <= row[1] <= 17 and row[2] in (0,1) and 2 <= row[3] <= 60):
                raise ValueError('invalid exclusion key')
            keys.add(tuple(row))
        if version == self.version and keys == self.keys:
            return False
        if version <= self.version or not self.keys <= keys:
            raise ValueError('expected a newer, cumulative exclusion list')
        self.version, self.keys = version, keys
        return True


class Poll:
    """Keep remote LIST latency out of the dispatch loop."""
    def __init__(self, results, queue, exclusions, executor, interval=60):
        self.results, self.queue, self.exclusions = results, queue, exclusions
        self.executor, self.interval = executor, interval
        self.deadline = time.monotonic() + interval
        self.future = None

    def update(self, done, report):
        if self.future is not None and self.future.done():
            try:
                done.update(self.future.result())
            except Exception as exc:
                report('remote_error', error=str(exc))
            self.future = None
        now = time.monotonic()
        if now < self.deadline:
            return
        self.deadline = now + self.interval
        done.update(self.results.read())
        try:
            if self.exclusions.refresh():
                report('caps_updated', version=self.exclusions.version)
        except (OSError, ValueError) as exc:
            report('caps_error', error=str(exc))
        if self.queue is not None and self.future is None:
            self.future = self.executor.submit(remote_done, self.queue)
