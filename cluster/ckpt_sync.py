#!/usr/bin/env python3
"""Portable task checkpoints for the S3 work queue.

Why: a task's split checkpoint used to live only on the disk of the node that
ran it. When that node stopped (Spot reclaim, idle poweroff), its lease was
released or expired and the next claimant started the cell over from zero,
while the 95-99% copy sat stranded on a stopped volume (2026-12-21: E1 held
four t=13 cells at 95-99% while E2 re-ran them from 13-45%).

Now the lease holder uploads its checkpoint periodically and before it
releases the lease, and a claimant pulls the remote copy first when it is
further along than its own. A stopped node therefore strands at most one sync
interval of work, never a whole cell.

Layout under the queue prefix:
  ckpt/<task>.tar.gz  split_*.json + surv_*.jsonl + qparts_*/  (q_search layout)
  ckpt/<task>.json    {"nodes_total", "subtasks_done", "complete", "sha256", ...}

Safety rules:
  * The snapshot is self-consistent: the survivor sidecar is cut to exactly the
    count recorded in the split state it ships with, and a sidecar shorter than
    that count is refused (never ship state that has lost survivors).
  * Push never overwrites a remote copy that is further along: it adds this node's answers to that copy's
    metadata and leaves the tarball, its hash and its progress as they are.
  * Pull never replaces a local copy that is as far along or further, checks the
    tarball's sha256 and member names, and archives (never deletes) the local
    copy it supersedes, via q_search._archive_split.
  * Incompatible copies (enum_version / trace_k / mode / Astra walk) are ignored.
  * A solution or an unresolved direct test (docs/ASTRA_WALK_FAST.md) is never lost with a copy: the
    metadata lists such survivors, a push carries over the ones already listed there, and a pull adds them
    to the node's kept evidence (q_search.keep_evidence) even when it does not take the checkpoint.
    With no checkpoint to send, a push still sends them: metadata without a sha256 has no tarball.
  * Pushes of one cell take turns, from reading the metadata to writing it, so an older one that ends later
    still adds to what is there and never removes an answer. This holds within one process: the lease keeps
    other nodes away, so the caller keeps it until its last push has returned.
  * Metadata that cannot be read is not missing metadata: push and pull raise, and nothing is replaced.
"""
import hashlib, io, json, os, shutil, socket, sys, tarfile, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'muse-resume', 'pipeline'))
import evidence  # noqa: E402

PREFIX = 'ckpt'


def task_name(key):
    case, t, delta, L = key
    return f'{case}_{t}_d{delta}_L{L}'


def progress(d):
    """Comparable progress of a split state or a metadata record. nodes_total
    counts only completed enumeration (timeouts add nothing), so it is
    comparable between copies that split their queues differently."""
    return (bool(d.get('complete')), int(d.get('nodes_total', 0) or 0),
            int(d.get('subtasks_done', 0) or 0))


class CheckpointSync:
    def __init__(self, queue, qs, trace_k=2, host=None):
        """queue: S3WorkQueue (put_blob/get_blob/read_blob). qs: the q_search module
        (path helpers, _archive_split, ENUM_Q_VERSION, _enum_q_mode)."""
        self.q = queue
        self.qs = qs
        self.trace_k = trace_k
        self.host = host or socket.gethostname()
        self._turn = {}         # key -> the lock that one push of that cell holds
        self._bad_remote = set()  # keys whose remote tarball failed hash/tar verification

    # ---- names ----------------------------------------------------------
    def _meta_name(self, key):
        return f'{PREFIX}/{task_name(key)}.json'

    def _tar_name(self, key):
        return f'{PREFIX}/{task_name(key)}.tar.gz'

    def _paths(self, key):
        return (self.qs._split_state_path(*key), self.qs._surv_path(*key),
                self.qs._parts_dir(*key))

    # ---- reads ----------------------------------------------------------
    def remote_meta(self, key):
        """The metadata of the remote copy, or None if there is none. Raises if it cannot be read or
        is not such metadata: it may list a solution."""
        raw = self.q.read_blob(self._meta_name(key))
        if raw is None:
            return None
        m = json.loads(raw)
        if not isinstance(m, dict) or 'nodes_total' not in m:
            raise ValueError(f'{self._meta_name(key)} is not checkpoint metadata')
        return m

    def local_state(self, key):
        try:
            with open(self._paths(key)[0]) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _research(self):
        """This node's research switches ('' when none, as on every proof node).
        A checkpoint made with a cut on is a different tree from one made with
        it off, so the two never resume each other."""
        fn = getattr(self.qs, 'research_settings', None)
        return fn() if fn else ''

    def _walk(self):
        """What the walk adds to a check's fingerprint: {} for the reference walk."""
        ws = getattr(self.qs, 'walk_selection', None)
        return ws.fingerprint() if ws else {}

    def _saved_evidence(self, key):
        fn = getattr(self.qs, 'saved_evidence', None)
        return fn(*key) if fn else []

    def _keep(self, key, rows):
        if rows:
            self.qs.keep_evidence(*key, rows)

    def _expected_compat(self, key):
        case, _, delta, _ = key
        return (self.qs.ENUM_Q_VERSION, self.trace_k, self.qs._enum_q_mode(case, delta),
                self._research(), self._walk())

    def _compat_of(self, key, d):
        case, _, delta, _ = key
        return (d.get('enum_version', 1), d.get('trace_k', self.trace_k),
                d.get('mode') or self.qs._enum_q_mode(case, delta),
                d.get('research', ''), d.get('walk') or {})

    @staticmethod
    def _same_but_walk(a, b):
        """Do two copies differ in nothing but the walk? Only then does the kept evidence of one hold for
        the other: a copy of another trace has the same name in the store."""
        # Known limit: this also drops the kept rows of a copy of the same trace made under another
        # ENUM_Q_VERSION, mode or research switch. Before this list existed, no such rows were kept at all.
        return a[:-1] == b[:-1]

    # ---- snapshot / push --------------------------------------------------
    def _metadata(self, key, st):
        """The metadata for the split state st, without the tarball's hash and size."""
        enum_version, trace_k, mode = self._compat_of(key, st)[:3]
        # The local split state records neither the research switches nor the walk; it was
        # made with this node's own (a test run refuses to resume with others, and each
        # survivor row names its walk).
        research, walk, kept = self._research(), self._walk(), self._saved_evidence(key)
        return {'task': task_name(key), 'host': self.host, 'ts': int(time.time()),
                'complete': bool(st.get('complete')),
                'nodes_total': int(st.get('nodes_total', 0) or 0),
                'subtasks_done': int(st.get('subtasks_done', 0) or 0),
                'queue_len': len(st.get('queue', []) or []),
                'surv_count': int(st.get('surv_count', len(st.get('survivors', []) or []))),
                'enum_version': enum_version, 'trace_k': trace_k, 'mode': mode,
                **({'research': research} if research else {}),
                **({'walk': walk} if walk else {}), **({'kept': kept} if kept else {})}

    def snapshot(self, key):
        """(tar.gz bytes, meta) for the local checkpoint, or None if there is
        none or it is inconsistent. Call from the thread that writes the split
        file so the state read is the state on disk."""
        split_p, surv_p, parts_d = self._paths(key)
        try:
            with open(split_p, 'rb') as f:
                raw = f.read()
            st = json.loads(raw)
        except (OSError, ValueError):
            return None
        if (st.get('case'), st.get('t'), st.get('delta'), st.get('L')) != tuple(key):
            return None
        legacy = len(st.get('survivors', []) or [])
        n_side = int(st.get('surv_count', legacy)) - legacy
        side = []
        if n_side > 0:
            try:
                with open(surv_p) as f:
                    for ln in f:
                        if ln.strip():
                            side.append(ln if ln.endswith('\n') else ln + '\n')
                            if len(side) == n_side:
                                break
            except OSError:
                pass
            if len(side) < n_side:
                return None   # sidecar lost survivors: never ship it
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as tf:
            def add(name, data):
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                ti.mtime = int(time.time())
                tf.addfile(ti, io.BytesIO(data))
            add(os.path.basename(split_p), raw)
            if n_side > 0:
                add(os.path.basename(surv_p), ''.join(side).encode())
            if os.path.isdir(parts_d):
                pbase = os.path.basename(parts_d)
                for fn in sorted(os.listdir(parts_d)):
                    if not fn.endswith('.txt') or fn.startswith('.'):
                        continue
                    try:
                        with open(os.path.join(parts_d, fn), 'rb') as f:
                            add(f'{pbase}/{fn}', f.read())
                    except OSError:
                        continue   # removed by a concurrent finish
        blob = buf.getvalue()
        return blob, dict(self._metadata(key, st), sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))

    def push(self, key, snap=None):
        """Upload the local checkpoint, and with it the solutions and unresolved tests saved here. Returns
          'pushed'        both are there now
          'remote_ahead'  a further copy was there: it stays, with this node's answers in its metadata
          'answers_only'  there is no usable local checkpoint: only the answers were sent
          'nothing'       no checkpoint and no such answer here
          'failed'        something was not sent.
        Raises, with nothing written, if the metadata there cannot be read."""
        with self._turn.setdefault(key, threading.Lock()):
            return self._push(key, snap)

    def _remote_meta_with_etag(self, key):
        """(metadata_dict_or_None, etag_or_None, cas_ok) for CAS metadata updates."""
        fn = getattr(self.q, 'read_blob_with_etag', None)
        if fn is not None:
            res = fn(self._meta_name(key))
            if isinstance(res, tuple) and len(res) == 2:
                raw, etag = res
                if raw is None:
                    return None, None, True
                rm = json.loads(raw)
                if not isinstance(rm, dict) or 'nodes_total' not in rm:
                    raise ValueError(f'checkpoint metadata for {task_name(key)} is not a metadata object')
                return rm, etag, True
        return self.remote_meta(key), None, False

    def _put_meta(self, key, meta, etag, had_remote, cas_ok=False):
        body = json.dumps(meta).encode()
        if cas_ok:
            if etag is not None:
                return self.q.put_blob(self._meta_name(key), body, 'application/json', if_match=etag)
            if not had_remote:
                return self.q.put_blob(self._meta_name(key), body, 'application/json', if_none_match=True)
        return self.q.put_blob(self._meta_name(key), body, 'application/json')

    def _push(self, key, snap):
        snap = snap or self.snapshot(key)
        if snap:
            blob, meta = snap
        else:
            compat = dict(zip(('enum_version', 'trace_k', 'mode'), self._expected_compat(key)))
            blob, meta = None, self._metadata(key, compat)
            if not meta.get('kept'):
                return 'nothing'
        rm, etag, cas_ok = self._remote_meta_with_etag(key)
        had_remote = rm is not None
        if rm and self._same_but_walk(self._compat_of(key, rm), self._compat_of(key, meta)):
            theirs = rm.get('kept') or []
            self._keep(key, theirs)
            best = evidence.by_q(theirs + (meta.get('kept') or []))
            kept = [s for _, s in best.values()]
            # A further copy made with another walk is not resumed here, but it is not overwritten either.
            if blob is None or (key not in self._bad_remote and progress(rm) > progress(meta)):
                old = evidence.by_q(theirs)
                if any(q not in old or old[q][0] != d for q, (d, _) in best.items()) and not self._put_meta(
                        key, dict(rm, kept=kept), etag, had_remote, cas_ok):
                    return 'failed'
                return 'answers_only' if blob is None else 'remote_ahead'
            if kept:
                meta = dict(meta, kept=kept)
        elif rm and blob is None:
            return 'failed'         # the copy there is of another search: nothing to add the answers to
        if blob is None:
            ok = self._put_meta(key, meta, etag, had_remote, cas_ok)
            return 'answers_only' if ok else 'failed'
        # Tarball first, conditional metadata second (CAS against observed ETag prevents stale
        # owners from overwriting a further checkpoint or wiping kept evidence).
        if not self.q.put_blob(self._tar_name(key), blob, 'application/gzip'):
            return 'failed'
        if not self._put_meta(key, meta, etag, had_remote, cas_ok):
            return 'failed'
        self._bad_remote.discard(key)
        return 'pushed'

    # ---- pull ------------------------------------------------------------
    def import_evidence(self, key):
        """Add the solutions and unresolved tests listed in the remote metadata to this node's kept
        evidence. Returns that metadata, or None if there is none. Raises if either step fails: the
        cell must then not be finished here."""
        rm = self.remote_meta(key)
        if rm and self._same_but_walk(self._compat_of(key, rm), self._expected_compat(key)):
            self._keep(key, rm.get('kept'))
        return rm

    def pull_if_further(self, key):
        """Replace the local checkpoint with the remote one iff the remote is
        compatible and strictly further along. Returns 'pulled', 'no_remote',
        'answers_only', 'kept_local', 'incompatible' or 'bad_blob'. Raises like import_evidence."""
        rm = self.import_evidence(key)
        if not rm:
            return 'no_remote'
        if self._compat_of(key, rm) != self._expected_compat(key):
            return 'incompatible'
        if not rm.get('sha256'):
            return 'answers_only'
        local = self.local_state(key)
        if local is not None and progress(local) >= progress(rm):
            return 'kept_local'
        blob = self.q.get_blob(self._tar_name(key))
        if not blob or hashlib.sha256(blob).hexdigest() != rm.get('sha256'):
            self._bad_remote.add(key)
            return 'bad_blob'
        split_p, surv_p, parts_d = self._paths(key)
        ckpt_dir = os.path.dirname(split_p)
        allowed = {os.path.basename(split_p), os.path.basename(surv_p)}
        pbase = os.path.basename(parts_d)
        stage = os.path.join(ckpt_dir, f'.incoming_{task_name(key)}_{os.getpid()}')
        shutil.rmtree(stage, ignore_errors=True)
        os.makedirs(stage)
        try:
            try:
                with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as tf:
                    for m in tf.getmembers():
                        name = m.name
                        ok = m.isfile() and (name in allowed or (
                            name.startswith(pbase + '/') and name.count('/') == 1 and
                            name.endswith('.txt') and '..' not in name))
                        if not ok:
                            return 'bad_blob'
                        dest = os.path.join(stage, *name.split('/'))
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        with open(dest, 'wb') as out:
                            out.write(tf.extractfile(m).read())
            except (tarfile.TarError, OSError, EOFError):
                return 'bad_blob'
            try:
                with open(os.path.join(stage, os.path.basename(split_p))) as f:
                    st = json.load(f)
            except (OSError, ValueError):
                return 'bad_blob'
            if (st.get('case'), st.get('t'), st.get('delta'), st.get('L')) != tuple(key) \
                    or progress(st) != progress(rm):
                return 'bad_blob'
            # Set the local copy aside (never delete), then move the remote in.
            # The split file goes last: an interrupted move can then only leave
            # extra survivor rows (rechecked, harmless), never lose any.
            if any(os.path.exists(p) for p in (split_p, surv_p, parts_d)):
                self.qs._archive_split(*key, 'superseded_by_remote')
            for name in (os.path.basename(surv_p), pbase, os.path.basename(split_p)):
                src = os.path.join(stage, name)
                if os.path.exists(src):
                    shutil.move(src, os.path.join(ckpt_dir, name))
            return 'pulled'
        finally:
            shutil.rmtree(stage, ignore_errors=True)
