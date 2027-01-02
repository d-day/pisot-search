"""What we know about each node, in one place: its own cluster file. There is no other list of nodes.

The facts are: name, provider, cluster_file, place, vcpus, spot, hourly_usd, takes_jobs. A node with no cluster file on
this computer is unknown here; `job.py status` shows it from the orchestrator's published list.
Nothing secret is read out: only the settings in `_from_settings` leave a cluster file.
"""
import os
import re
import subprocess
import sys

OPS = os.environ.get('PISOT_OPS_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ops')
NO = ('0', 'no', 'false', 'off')
# The machine that runs the orchestrator. It takes no jobs, and that must hold on a computer with no cluster files too.
ORCHESTRATOR_HOST = 'oci-free-micro'
_AUTOPULL_TRIED = set()


def _has_env_files(d):
    try:
        return any(f.endswith('.env') for f in os.listdir(d))
    except OSError:
        return False


def _autopull_configs(home, ops_dir, cache_dir):
    """Best-effort pull from s3://<bucket>/config/*.json into cache_dir once per process."""
    if cache_dir in _AUTOPULL_TRIED:
        return
    jobs_uri = os.path.join(home, '.config', 'pisot', 'jobs_uri')
    if not os.path.isfile(jobs_uri):
        return
    script = os.path.join(ops_dir, 'config_store.py')
    if not os.path.isfile(script):
        return
    _AUTOPULL_TRIED.add(cache_dir)
    try:
        subprocess.run([sys.executable, script, 'pull', '--out-dir', cache_dir],
                       capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def clusters_dir(home=None, ops_dir=None, environ=None):
    """Where the real cluster files are. The first of these that holds a `*.env` file wins:
    PISOT_CLUSTERS_DIR; `clusters/` beside this checkout; the path in ~/.config/pisot/clusters_dir;
    the S3 cache ~/.config/pisot/clusters; the WSL ops clone ~/pisot-ops-main.
    If none holds `*.env` and ~/.config/pisot/jobs_uri exists, tries config_store.py pull once into
    ~/.config/pisot/clusters (disable with PISOT_CONFIG_AUTOPULL=0). Falls back to `clusters/` beside the checkout."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    ops = ops_dir or OPS
    here = os.path.join(ops, 'clusters')
    cache_dir = os.path.join(home, '.config', 'pisot', 'clusters')
    picked = []
    if environ.get('PISOT_CLUSTERS_DIR'):
        picked.append(environ['PISOT_CLUSTERS_DIR'])
    picked.append(here)
    try:
        with open(os.path.join(home, '.config', 'pisot', 'clusters_dir')) as f:
            picked.append(os.path.expanduser(f.read().strip()))
    except OSError:
        pass
    picked.append(cache_dir)
    picked.append(os.path.join(home, 'pisot-ops-main', 'cluster', 'ops', 'clusters'))
    for d in picked:
        if d and _has_env_files(d):
            return d
    if environ.get('PISOT_CONFIG_AUTOPULL', '1') != '0':
        _autopull_configs(home, ops, cache_dir)
        if _has_env_files(cache_dir):
            return cache_dir
    return here


def read_settings(path):
    """{name: value} of a cluster file's plain KEY=value lines. Quotes and trailing comments are removed. A value
    the shell would have to work out (`$`, backtick) is left out: unknown is better than wrong."""
    out = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            m = re.match(r'\s*(?:export\s+)?([A-Za-z_]\w*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s#]*))\s*(?:#.*)?$', line)
            if m:
                value = next((g for g in m.groups()[1:] if g is not None), '')
                out.pop(m[1], None)
                if '$' not in value and '`' not in value:
                    out[m[1]] = value
    return out


def _positive(text):
    try:
        v = float(text)
    except (TypeError, ValueError):
        return None
    return v if 0 < v < float('inf') else None


def _vcpus(s):
    """Cores from the machine type or size a cluster file names, or None when they do not say."""
    provider = s.get('PROVIDER')
    if provider == 'aws':
        m = re.search(r'\.(\d*)xlarge$', s.get('AWS_INSTANCE_TYPE', ''))
        return 4 * int(m[1] or 1) if m else None
    if provider == 'gcp':
        m = re.search(r'-(\d+)$', s.get('GCP_MACHINE_TYPE', ''))
        return int(m[1]) if m else None
    if provider == 'oci':
        if s.get('NODE_SHAPE') == 'flex':       # the largest size it may ask for
            return max((int(v) for v in s.get('FLEX_VCPUS', '').split() if v.isdigit()), default=None)
        ocpus = _positive(s.get('OCI_OCPUS'))
        per = 1 if '.A1.' in s.get('OCI_SHAPE', '') else 2      # only Arm A1 has one thread per OCPU
        return int(ocpus * per) if ocpus else None
    return None


def _from_settings(cluster, s):
    """The facts one cluster file states. A fact it does not state is absent: unknown."""
    provider = s.get('PROVIDER')
    out = {'name': s.get('PISOT_NODE_NAME') or cluster, 'cluster_file': cluster, 'provider': provider}
    # the same defaults as node.sh: AWS and Google are Spot unless the file says 0, Oracle is not unless it says 1
    spot = {'aws': s.get('AWS_SPOT', '1'), 'gcp': s.get('GCP_SPOT', '1'), 'oci': s.get('OCI_PREEMPTIBLE', '0')}
    out['spot'] = spot.get(provider) == '1'
    out['place'] = s.get({'aws': 'AWS_REGION', 'gcp': 'GCP_ZONE', 'oci': 'OCI_REGION'}.get(provider)) or None
    out['vcpus'] = _vcpus(s)
    price = s.get('PISOT_HOURLY_USD') or ('0' if provider == 'local' else None)      # this computer costs nothing
    out['hourly_usd'] = 0.0 if price == '0' else _positive(price)                   # a written 0 is a free machine
    if s.get('PISOT_TAKES_JOBS'):
        out['takes_jobs'] = s['PISOT_TAKES_JOBS'].lower() not in NO
    if out['name'] == ORCHESTRATOR_HOST:
        out['takes_jobs'] = False
    return {k: v for k, v in out.items() if v is not None}


def nodes(clusters):
    """{node name: facts}. clusters: the folder of cluster files. A file that cannot be read, or that names no cloud,
    adds nothing; an unreadable folder gives {}."""
    out = {}
    try:
        files = sorted(f for f in os.listdir(clusters) if f.endswith('.env')) if clusters else []
    except OSError:
        files = []
    for f in files:
        try:
            s = read_settings(os.path.join(clusters, f))
        except (OSError, ValueError):
            continue
        if s.get('PROVIDER'):
            facts = _from_settings(f[:-len('.env')], s)
            out[facts['name']] = facts
    return out
