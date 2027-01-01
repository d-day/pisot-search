#!/usr/bin/env python3
"""Check what is written about nodes and disks, with no hand-kept list of nodes.

    python3 checks/check_nodes.py            check; exit 1 on any problem

What it compares (all offline; it never talks to a cloud):
  * each cluster/ops/clusters/*.env.example names a known cloud, and is a node on the dashboard or a named template
  * each example file's disk is between the smallest and largest its cloud allows (docs/disks.json, `disk_limits`)
  * in docs/dashboard.html, every tag has a feed of its own, and the feed is named after the node the page gives the tag
  * the page's orchestrator tag reads the feed of the machine that takes no jobs (cluster/node_facts.py)
  * docs/disks.json: the frozen disks (snapshots and the like that bill while nothing runs) and what a stored GB costs.
    Only aliases are written there; the cloud ids live in a gitignored file
An out-of-date verified_on date only warns: the file records what a person last looked at.
"""
import datetime, json, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_secrets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))
import node_facts
DISKS_JSON = os.path.join(ROOT, 'docs', 'disks.json')
DASHBOARD = os.path.join(ROOT, 'docs', 'dashboard.html')
CLUSTERS = os.path.join(ROOT, 'cluster', 'ops', 'clusters')
DISK_IDS = os.path.join(ROOT, 'docs', 'disk_ids.local.json')    # gitignored: alias -> the cloud's own id
STALE_DAYS = 30

PROVIDERS = ('aws', 'gcp', 'oci', 'local')
DISK_SETTING = {'aws': 'AWS_VOLUME_GB', 'gcp': 'GCP_DISK_GB', 'oci': 'OCI_BOOT_GB'}
# Example files not named after a node: the node each one is for, or None for a starting point that is no node.
EXAMPLE_OF = {'gcp-central': 'gcs-cent1', 'oci-prod': None}
FROZEN_KINDS = {'snapshot', 'volume', 'image', 'backup'}
FROZEN_REQUIRED = ('alias', 'kind', 'provider', 'place', 'size_gb', 'made_on', 'source_node', 'purpose', 'keep_until')
ALIAS_RE = re.compile(r'[a-z0-9][a-z0-9-]{2,60}')
# Optional per frozen disk: how much data it holds (stored_gb) and the day that was read (stored_on).
# Per cloud with a frozen disk, disks.rates.<cloud> says what a stored GB costs a month.
RATE_REQUIRED = ('usd_per_gb_month', 'basis', 'read_on')


def load_disks(path=DISKS_JSON):
    """{'disk_limits': ..., 'disks': ...}: the limits per cloud, and the frozen disks with their rates."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def parse_env(path):
    """KEY=value lines of a cluster file; comments and blanks skipped."""
    out = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip()
    return out


def dashboard_feeds(html):
    """tag -> feed for the lists in dashboard.html, plus the GCP and local feeds."""
    tags = dict(re.findall(r"tag:\s*'([A-Z0-9-]+)',\s*url:\s*'[^']*/(status_[a-z0-9_]+\.json)'", html))
    for key, tag in (('GCP', 'GCP'), ('LOCAL', 'LOCAL'), ('ORCH_NODE', 'ORCH')):
        m = re.search(r"const DEFAULT_%s\s*=\s*'[^']*/(status_[a-z0-9_]+\.json)'" % key, html)
        if m:
            tags[tag] = m.group(1)
    return tags


def dashboard_names(html):
    """tag -> node name, from the page's own FEED_NODE_NAME table."""
    m = re.search(r'const FEED_NODE_NAME\s*=\s*\{(.*?)\}', html, re.S)
    return dict(re.findall(r"'?([A-Z0-9-]+)'?:\s*'([a-z0-9-]+)'", m.group(1))) if m else {}


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def read_ids(path=DISK_IDS):
    """alias -> id from the gitignored local file, or None when this machine does not have it."""
    try:
        with open(path, encoding='utf-8') as f:
            return {k: v.get('id') for k, v in json.load(f).get('ids', {}).items()}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError) as e:
        raise ValueError(f'{os.path.basename(path)} is not readable: {e}')


def date_ok(text):
    try:
        datetime.date.fromisoformat(text)
        return True
    except (TypeError, ValueError):
        return False


def is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def month_usd(d, rates):
    """What one frozen disk costs a month: the data it holds times its cloud's rate. None when either is unknown."""
    rate = (rates or {}).get(d.get('provider'), {}).get('usd_per_gb_month')
    if not is_number(d.get('stored_gb')) or not is_number(rate):
        return None
    return d['stored_gb'] * rate


def real_run(cmd, timeout=120):
    """(returncode, stdout) of a command; never raises."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def limit_problems(limits, providers=PROVIDERS):
    """Errors about the smallest and largest disk per cloud."""
    err = []
    for prov in sorted(set(providers) | set(PROVIDERS)):
        lim = limits.get(prov)
        if not isinstance(lim, dict) or 'max_gb' not in lim or 'min_gb' not in lim or not lim.get('basis'):
            err.append(f"disk_limits.{prov} needs min_gb, max_gb and a basis saying where they come from")
    return err


def frozen_problems(doc, names, ids, today=None):
    """Errors and warnings about the frozen disks and their rates. names: the nodes a disk may come from."""
    err, warn = [], []
    disks = doc.get('disks')
    if not isinstance(disks, dict):
        return ['`disks` is missing from docs/disks.json'], []
    if not date_ok(disks.get('verified_on')):
        err.append('disks.verified_on must be a date like 2026-12-25')
    else:
        age = ((today or datetime.date.today()) - datetime.date.fromisoformat(disks['verified_on'])).days
        if age > STALE_DAYS:
            warn.append(f"disks.verified_on is {age} days old: list the clouds' disks again and update docs/disks.json")
    seen = set()
    for d in disks.get('frozen', []):
        a = d.get('alias', '?')
        for k in FROZEN_REQUIRED:
            if d.get(k) in (None, ''):
                err.append(f"frozen disk {a}: missing field `{k}`")
        if not ALIAS_RE.fullmatch(str(a)):
            err.append(f"frozen disk alias `{a}`: use lowercase letters, digits and dashes")
        if a in seen:
            err.append(f"frozen disk alias `{a}` appears twice")
        seen.add(a)
        if d.get('kind') not in FROZEN_KINDS:
            err.append(f"frozen disk {a}: kind `{d.get('kind')}` is not one of {sorted(FROZEN_KINDS)}")
        if d.get('provider') not in PROVIDERS:
            err.append(f"frozen disk {a}: unknown provider `{d.get('provider')}`")
        if not isinstance(d.get('size_gb'), (int, float)) or isinstance(d.get('size_gb'), bool) or d.get('size_gb', 0) <= 0:
            err.append(f"frozen disk {a}: size_gb must be a positive number")
        if d.get('made_on') and not date_ok(d['made_on']):
            err.append(f"frozen disk {a}: made_on must be a date like 2026-12-20")
        if d.get('source_node') and d['source_node'] not in names:
            err.append(f"frozen disk {a}: source_node `{d['source_node']}` is not a node we know")
        if d.get('stored_gb') is not None:
            if not is_number(d['stored_gb']) or d['stored_gb'] <= 0:
                err.append(f"frozen disk {a}: stored_gb must be a positive number")
            elif is_number(d.get('size_gb')) and d['stored_gb'] > d['size_gb']:
                err.append(f"frozen disk {a}: stored_gb {d['stored_gb']:g} is more than size_gb {d['size_gb']:g}")
            if not date_ok(d.get('stored_on')):
                err.append(f"frozen disk {a}: stored_gb needs a stored_on date like 2026-12-25 saying when it was read")
        elif d.get('stored_on') is not None:
            err.append(f"frozen disk {a}: stored_on without stored_gb")
        else:
            warn.append(f"frozen disk {a}: how much data it holds is not recorded, so the dashboard cannot show its cost "
                        "(run cluster/ops/disk_sizes.py in WSL)")
    rates = disks.get('rates', {})
    for prov in sorted({d.get('provider') for d in disks.get('frozen', []) if is_number(d.get('stored_gb'))}):
        r = rates.get(prov)
        if not isinstance(r, dict):
            err.append(f"disks.rates.{prov} is missing: a frozen {prov} disk has a stored size, so its cost needs a rate")
            continue
        for k in RATE_REQUIRED:
            if r.get(k) in (None, ''):
                err.append(f"disks.rates.{prov}: missing field `{k}`")
        if 'usd_per_gb_month' in r and (not is_number(r['usd_per_gb_month']) or r['usd_per_gb_month'] <= 0):
            err.append(f"disks.rates.{prov}: usd_per_gb_month must be a positive number")
        if r.get('read_on') and not date_ok(r['read_on']):
            err.append(f"disks.rates.{prov}: read_on must be a date like 2026-12-25")
    if ids is not None:                          # only on a machine that has the private file
        for d in disks.get('frozen', []):
            if not ids.get(d.get('alias')):
                err.append(f"frozen disk {d.get('alias')}: no id in docs/disk_ids.local.json")
        known = seen | {f'disk:{n}' for n in names}
        for a in sorted(set(ids) - known):
            warn.append(f"docs/disk_ids.local.json has `{a}`, which docs/disks.json does not list: track it or forget it")
    return err, warn


def private_id_problems(doc, name):
    """The repository is public. Nothing in this file may look like a cloud's own id."""
    return [f"{name} holds something that looks like a private identifier ({rule}); "
            "write an alias and keep the id in docs/disk_ids.local.json"
            for line in json.dumps(doc, indent=1).splitlines() for rule, _ in check_secrets.scan_line(line)]


def example_problems(clusters_dir, limits, shown):
    """Errors about the example cluster files. shown: the node names on the dashboard."""
    err = []
    files = sorted(f[:-len('.env.example')] for f in os.listdir(clusters_dir) if f.endswith('.env.example'))
    for f in sorted(set(EXAMPLE_OF) - set(files)):
        err.append(f"EXAMPLE_OF names `{f}` but cluster/ops/clusters/{f}.env.example does not exist")
    for f in files:
        node = EXAMPLE_OF.get(f, f)
        if node is not None and node not in shown:
            err.append(f"cluster file `{f}.env.example`: node `{node}` is not on the dashboard, and the file is not a "
                       "template (EXAMPLE_OF in checks/check_nodes.py)")
        env = parse_env(os.path.join(clusters_dir, f + '.env.example'))
        prov = env.get('PROVIDER')
        if prov not in PROVIDERS:
            err.append(f"cluster file `{f}.env.example`: unknown PROVIDER `{prov}`")
            continue
        if prov == 'local':                      # it has no disk setting and costs nothing
            continue
        size, lim = num(env.get(DISK_SETTING[prov])), limits.get(prov) or {}
        lo, hi = lim.get('min_gb'), lim.get('max_gb')
        if size is None:
            err.append(f"cluster file `{f}.env.example`: {DISK_SETTING[prov]} is not a number")
        elif lo is not None and size < lo:
            err.append(f"cluster file `{f}.env.example`: disk is {size:g} GB, below the {lo} GB minimum")
        elif hi is not None and size > hi:
            err.append(f"cluster file `{f}.env.example`: disk is {size:g} GB, above the {hi} GB maximum")
        if not (num(env.get('PISOT_HOURLY_USD')) or 0) > 0:
            err.append(f"cluster file `{f}.env.example`: PISOT_HOURLY_USD must be a number above 0")
    return err


def dashboard_problems(feeds, names):
    """Errors about the page's own tables: a tag, its feed file and its node name must agree."""
    err = []
    if not feeds or not names:
        return ['docs/dashboard.html: could not read its list of feeds or FEED_NODE_NAME']
    for tag in sorted(set(feeds) | set(names) | {'ORCH'}):
        if tag == 'ORCH':                        # the orchestrator's own machine is not in the page's node table
            want = f"status_{node_facts.ORCHESTRATOR_HOST.replace('-', '_')}.json"
            if feeds.get(tag) != want:
                err.append(f"docs/dashboard.html reads `{feeds.get(tag)}` for `ORCH`, which is not the feed of "
                           f"`{node_facts.ORCHESTRATOR_HOST}`, the machine that takes no jobs")
            continue
        if tag not in names:
            err.append(f"docs/dashboard.html shows `{tag}` but FEED_NODE_NAME does not name its node")
        elif tag not in feeds:
            err.append(f"docs/dashboard.html names a node for `{tag}` but has no feed for it")
        elif feeds[tag] != f"status_{names[tag].replace('-', '_')}.json":
            err.append(f"docs/dashboard.html reads `{feeds[tag]}` for `{tag}`, which is not the feed of `{names[tag]}`")
    used = list(feeds.values())
    for f in sorted({f for f in used if used.count(f) > 1}):
        err.append(f"docs/dashboard.html uses status feed `{f}` for more than one tag")
    return err


def problems(doc, clusters_dir=CLUSTERS, html=None, today=None, ids=False):
    """Return (errors, warnings), two lists of plain-English lines. doc: docs/disks.json. ids=False reads the private
    id file if this machine has one; pass None to say there is none, or a dict to supply it."""
    if html is None:
        with open(DASHBOARD, encoding='utf-8') as f:
            html = f.read()
    feeds, names = dashboard_feeds(html), dashboard_names(html)
    shown = set(names.values()) | {f[len('status_'):-len('.json')].replace('_', '-') for f in feeds.values()}
    limits = doc.get('disk_limits', {})
    err = limit_problems(limits) + example_problems(clusters_dir, limits, shown) + dashboard_problems(feeds, names)
    e, warn = frozen_problems(doc, shown, read_ids() if ids is False else ids, today)
    err += e + private_id_problems(doc, 'disks.json')
    return err, warn


def main():
    err, warn = problems(load_disks())
    for w in warn:
        print('WARN ', w)
    for e in err:
        print('FAIL ', e)
    print(f"node check: {len(err)} problem(s), {len(warn)} warning(s)")
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
