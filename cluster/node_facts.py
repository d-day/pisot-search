"""What we know about each node, in one place: its own cluster file first, docs/fleet.json second.

docs/fleet.json is being retired (issue 968). Until it is gone, a fact missing from a cluster file, or a node with
no cluster file on this computer, still comes from it. With the file gone, the cluster files alone answer.

The facts have the names docs/fleet.json uses: name, provider, cluster_file, place, vcpus, spot, hourly_usd, takes_jobs, state.
Nothing secret is read out: only the settings in `_from_settings` leave a cluster file.
"""
import json
import os
import re

OPS = os.environ.get('PISOT_OPS_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ops')
NO = ('0', 'no', 'false', 'off')


def _has_env_files(d):
    try:
        return any(f.endswith('.env') for f in os.listdir(d))
    except OSError:
        return False


def clusters_dir(home=None, ops_dir=None, environ=None):
    """Where the real cluster files are. The first of these that holds a `*.env` file wins:
    PISOT_CLUSTERS_DIR; `clusters/` beside this checkout; the path in ~/.config/pisot/clusters_dir;
    the WSL ops clone ~/pisot-ops-main. The Windows checkout holds only `.example` files, so without
    the last two a run from there would see no nodes. Falls back to `clusters/` beside the checkout."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    here = os.path.join(ops_dir or OPS, 'clusters')
    picked = []
    if environ.get('PISOT_CLUSTERS_DIR'):
        picked.append(environ['PISOT_CLUSTERS_DIR'])
    picked.append(here)
    try:
        with open(os.path.join(home, '.config', 'pisot', 'clusters_dir')) as f:
            picked.append(os.path.expanduser(f.read().strip()))
    except OSError:
        pass
    picked.append(os.path.join(home, 'pisot-ops-main', 'cluster', 'ops', 'clusters'))
    for d in picked:
        if d and _has_env_files(d):
            return d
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
    """The facts one cluster file states. A fact it does not state is absent, so the caller can look elsewhere."""
    provider = s.get('PROVIDER')
    out = {'name': s.get('PISOT_NODE_NAME') or cluster, 'cluster_file': cluster, 'provider': provider}
    # the same defaults as node.sh: AWS and Google are Spot unless the file says 0, Oracle is not unless it says 1
    spot = {'aws': s.get('AWS_SPOT', '1'), 'gcp': s.get('GCP_SPOT', '1'), 'oci': s.get('OCI_PREEMPTIBLE', '0')}
    out['spot'] = spot.get(provider) == '1'
    out['place'] = s.get({'aws': 'AWS_REGION', 'gcp': 'GCP_ZONE', 'oci': 'OCI_REGION'}.get(provider)) or None
    out['vcpus'] = _vcpus(s)
    out['hourly_usd'] = _positive(s.get('PISOT_HOURLY_USD'))
    if s.get('PISOT_TAKES_JOBS'):
        out['takes_jobs'] = s['PISOT_TAKES_JOBS'].lower() not in NO
    return {k: v for k, v in out.items() if v is not None}


def nodes(fleet_path, clusters=None):
    """{node name: facts}. clusters: the folder of cluster files, or None to use docs/fleet.json alone.
    A file that cannot be read adds nothing; neither file readable gives {}."""
    out = {}
    try:
        with open(fleet_path, encoding='utf-8') as f:
            out = {n['name']: dict(n) for n in json.load(f).get('nodes', []) if isinstance(n, dict) and n.get('name')}
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    try:
        files = sorted(f for f in os.listdir(clusters) if f.endswith('.env')) if clusters else []
    except OSError:
        files = []
    for f in files:
        try:
            s = read_settings(os.path.join(clusters, f))
        except (OSError, ValueError):
            continue
        if not s.get('PROVIDER'):
            continue
        facts = _from_settings(f[:-len('.env')], s)
        out[facts['name']] = {'state': 'exists', **out.get(facts['name'], {}), **facts}
    return out
