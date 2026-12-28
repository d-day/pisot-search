#!/usr/bin/env python3
"""Keep docs/fleet.json (the list of every node) honest, and docs/FLEET.md in step with it.

    python3 checks/check_fleet.py            check; exit 1 on any problem
    python3 checks/check_fleet.py --write    rewrite docs/FLEET.md from docs/fleet.json
    python3 checks/check_fleet.py --refresh  read the clouds and print how they differ; writes nothing

What it compares (all offline; it never talks to a cloud):
  * the node counts the plan promises (1 Google, 3 AWS, Oracle small 3 or big 1, Arm 1, local 1)
  * every cluster/ops/clusters/*.env.example file is a node or a named template
  * each node's shape, place, disk, workers and modelled $/h against its example file
  * each node's dashboard tag and status feed against docs/dashboard.html
  * the Oracle small and big groups never exist at the same time
  * the free Arm and micro allowances are not oversubscribed, and an unproven node says why
  * each node's disk (smallest, now, largest) and the list of frozen disks: snapshots and the like
    that bill while nothing runs. Only aliases are written here; the cloud ids live in a gitignored file
  * docs/FLEET.md is exactly what the JSON renders to
An out-of-date verified_on date only warns: the file records what a person last looked at.

The file says whether a machine EXISTS, not whether it is running: that changes by the hour and
went stale within a day. Whether it is running is on the dashboard (status_orchestrator.json).
--refresh reads the clouds through cluster/ops/lib.sh (so run it where those cluster files and the
cloud CLIs are, in WSL) and prints what differs. It never changes a file.
"""
import argparse, datetime, json, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_secrets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_JSON = os.path.join(ROOT, 'docs', 'fleet.json')
FLEET_MD = os.path.join(ROOT, 'docs', 'FLEET.md')
DASHBOARD = os.path.join(ROOT, 'docs', 'dashboard.html')
CLUSTERS = os.path.join(ROOT, 'cluster', 'ops', 'clusters')
DISK_IDS = os.path.join(ROOT, 'docs', 'disk_ids.local.json')    # gitignored: alias -> the cloud's own id
STALE_DAYS = 30

STATES = {'exists', 'terminated', 'absent', 'planned'}
EXISTS = {'exists'}                              # the machine, or its share of the allowance, is in use
GROUPS = {'gcp', 'aws', 'oracle-small', 'oracle-big', 'oracle-free', 'oracle-free-micro', 'local'}
PLAN_KEY = {'gcp': 'gcp', 'aws': 'aws', 'oracle-small': 'oracle_small', 'oracle-big': 'oracle_big',
            'oracle-free': 'oracle_free_a1', 'oracle-free-micro': 'oracle_free_micro', 'local': 'local'}
REQUIRED = ('name', 'group', 'provider', 'status_feed', 'place', 'shape', 'state', 'state_note',
            'hourly_usd', 'hourly_basis')
PROVIDERS = ('aws', 'gcp', 'oci', 'local')
FROZEN_KINDS = {'snapshot', 'volume', 'image', 'backup'}
FROZEN_REQUIRED = ('alias', 'kind', 'provider', 'place', 'size_gb', 'made_on', 'source_node', 'purpose', 'keep_until')
ALIAS_RE = re.compile(r'[a-z0-9][a-z0-9-]{2,60}')
# Optional per frozen disk: how much data it holds (stored_gb) and the day that was read (stored_on).
# Per cloud with a frozen disk, disks.rates.<cloud> says what a stored GB costs a month.
RATE_REQUIRED = ('usd_per_gb_month', 'basis', 'read_on')
DISK_BILLS = EXISTS                              # a machine that exists has a disk that bills even while it is off


def load(path=FLEET_JSON):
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


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def node_disk(fleet, n):
    """(smallest, now, largest) in GB for a node; None where not known. The largest is the node's own
    override if it has one, else its provider's."""
    lim = fleet.get('disk_limits', {}).get(n.get('provider'), {})
    big = n['disk_max_gb'] if n.get('disk_max_gb') is not None else lim.get('max_gb')
    return lim.get('min_gb'), n.get('disk_gb'), big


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


def disk_problems(fleet, ids, today=None):
    """Errors and warnings about disk sizes and the frozen-disk list."""
    err, warn = [], []
    nodes = fleet.get('nodes', [])
    names = {n.get('name') for n in nodes}
    limits = fleet.get('disk_limits', {})
    for prov in sorted({n.get('provider') for n in nodes} | set(PROVIDERS)):
        lim = limits.get(prov)
        if not isinstance(lim, dict) or 'max_gb' not in lim or 'min_gb' not in lim or not lim.get('basis'):
            err.append(f"disk_limits.{prov} needs min_gb, max_gb and a basis saying where they come from")
    for n in nodes:
        lo, now, hi = node_disk(fleet, n)
        if 'takes_jobs' in n and not isinstance(n['takes_jobs'], bool):
            err.append(f"node {n['name']}: `takes_jobs` must be true or false")
        if n.get('disk_max_gb') is not None and not n.get('disk_max_note'):
            err.append(f"node {n['name']}: disk_max_gb needs a disk_max_note saying why it differs from the provider's")
        if now is not None and lo is not None and now < lo:
            err.append(f"node {n['name']}: disk is {now} GB, below the {lo} GB minimum")
        if now is not None and hi is not None and now > hi:
            err.append(f"node {n['name']}: disk is {now} GB, above the {hi} GB maximum")
        if lo is not None and hi is not None and lo > hi:
            err.append(f"node {n['name']}: disk minimum {lo} GB is above the maximum {hi} GB")

    disks = fleet.get('disks')
    if not isinstance(disks, dict):
        return err + ['`disks` is missing from fleet.json'], warn
    if not date_ok(disks.get('verified_on')):
        err.append('disks.verified_on must be a date like 2026-12-25')
    else:
        age = ((today or datetime.date.today()) - datetime.date.fromisoformat(disks['verified_on'])).days
        if age > STALE_DAYS:
            warn.append(f"disks.verified_on is {age} days old: list the clouds' disks again and update docs/fleet.json")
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
            err.append(f"frozen disk {a}: source_node `{d['source_node']}` is not a node in fleet.json")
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
    # The repository is public. Nothing in this file may look like a cloud's own id.
    for i, line in enumerate(json.dumps(fleet, indent=1).splitlines(), 1):
        for rule, _ in check_secrets.scan_line(line):
            err.append(f"fleet.json holds something that looks like a private identifier ({rule}); "
                       "write an alias and keep the id in docs/disk_ids.local.json")
    if ids is not None:                          # only on a machine that has the private file
        for d in disks.get('frozen', []):
            if not ids.get(d.get('alias')):
                err.append(f"frozen disk {d.get('alias')}: no id in docs/disk_ids.local.json")
        known = seen | {f'disk:{n}' for n in names}
        for a in sorted(set(ids) - known):
            warn.append(f"docs/disk_ids.local.json has `{a}`, which fleet.json does not list: track it or forget it")
    return err, warn


def problems(fleet, clusters_dir=CLUSTERS, html=None, today=None, ids=False):
    """Return (errors, warnings), two lists of plain-English lines. ids=False reads the private
    id file if this machine has one; pass None to say there is none, or a dict to supply it."""
    err, warn = [], []
    nodes = fleet.get('nodes', [])
    by_name = {}
    for n in nodes:
        for k in REQUIRED:
            if k not in n:
                err.append(f"node {n.get('name', '?')}: missing field `{k}`")
        if n.get('group') not in GROUPS:
            err.append(f"node {n.get('name')}: unknown group `{n.get('group')}`")
        if n.get('state') not in STATES:
            err.append(f"node {n.get('name')}: state `{n.get('state')}` is not one of {sorted(STATES)}")
        if n.get('name') in by_name:
            err.append(f"node name `{n.get('name')}` appears twice")
        cap = n.get('pacing_cap_usd')
        if cap is None:
            if n.get('takes_jobs') is not False and n.get('provider') != 'local':
                err.append(f"node {n.get('name')}: missing `pacing_cap_usd` (the most auto-wake lets it spend before a person looks)")
        elif not (is_number(cap) and cap > 0):
            err.append(f"node {n.get('name')}: `pacing_cap_usd` must be a number above 0, not {cap!r}")
        by_name[n.get('name')] = n
    feeds = [n.get('status_feed') for n in nodes]
    for f in {f for f in feeds if feeds.count(f) > 1}:
        err.append(f"status feed `{f}` is used by more than one node")

    # 1. The counts the plan promises.
    plan = fleet.get('plan', {})
    for group, key in PLAN_KEY.items():
        have = sum(1 for n in nodes if n.get('group') == group)
        if plan.get(key) != have:
            err.append(f"plan says {plan.get(key)} node(s) for `{key}` but nodes lists {have}")

    # 2. Cluster files: each is a node or a named template.
    templates = set(fleet.get('templates', {}))
    files = {f[:-len('.env.example')] for f in os.listdir(clusters_dir) if f.endswith('.env.example')}
    claimed = {n['cluster_file'] for n in nodes if n.get('cluster_file')}
    for f in sorted(files - claimed - templates):
        err.append(f"cluster file `{f}.env.example` is neither a node's `cluster_file` nor a template")
    for f in sorted(claimed - files):
        err.append(f"a node names cluster file `{f}` but cluster/ops/clusters/{f}.env.example does not exist")
    for f in sorted(templates - files):
        err.append(f"template `{f}` has no cluster/ops/clusters/{f}.env.example")

    # 3. Each node against its example file.
    for n in nodes:
        cf = n.get('cluster_file')
        if not cf or cf not in files:
            continue
        env = parse_env(os.path.join(clusters_dir, cf + '.env.example'))
        want = {'PROVIDER': n.get('provider')}
        if n.get('provider') != 'local':          # the local file has no price: it costs nothing
            want['PISOT_HOURLY_USD'] = n.get('hourly_usd')
        if n.get('provider') == 'aws':
            want.update(AWS_REGION=n['place'], AWS_INSTANCE_TYPE=n['shape'],
                        AWS_SPOT=1 if n.get('spot') else 0, AWS_VOLUME_GB=n.get('disk_gb'))
        elif n.get('provider') == 'gcp':
            want.update(GCP_ZONE=n['place'], GCP_MACHINE_TYPE=n['shape'],
                        GCP_SPOT=1 if n.get('spot') else 0, GCP_DISK_GB=n.get('disk_gb'))
        elif n.get('provider') == 'oci':
            want.update(OCI_SHAPE=n['shape'], OCI_OCPUS=n.get('ocpus'),
                        OCI_MEMORY_GB=n.get('memory_gb'), OCI_BOOT_GB=n.get('disk_gb'),
                        OCI_PREEMPTIBLE=1 if n.get('spot') else 0)
        elif n.get('provider') == 'local':
            want.update(PISOT_WORKERS=n.get('workers'))
        for k, v in want.items():
            have = env.get(k)
            same = (have == str(v)) if not isinstance(v, (int, float)) else (num(have) == float(v))
            if not same:
                err.append(f"node {n['name']}: fleet.json says {k}={v} but {cf}.env.example has {have}")

    # 4. Dashboard.
    if html is None:
        with open(DASHBOARD, encoding='utf-8') as f:
            html = f.read()
    dash = dashboard_feeds(html)
    shown = {n['dashboard_tag']: n for n in nodes if n.get('dashboard_tag')}
    for tag, n in shown.items():
        if tag not in dash:
            err.append(f"node {n['name']}: dashboard tag `{tag}` is not in docs/dashboard.html")
        elif dash[tag] != n['status_feed']:
            err.append(f"node {n['name']}: fleet.json feed `{n['status_feed']}` but the dashboard reads `{dash[tag]}` for `{tag}`")
    for tag in sorted(set(dash) - set(shown)):
        err.append(f"docs/dashboard.html shows `{tag}` (`{dash[tag]}`) but no node in fleet.json has that tag")
    for n in nodes:
        if not n.get('dashboard_tag') and not n.get('dashboard_note'):
            err.append(f"node {n['name']}: no dashboard tag and no `dashboard_note` saying why")

    # 5. Oracle small and big never exist together.
    ora = fleet.get('oracle', {})
    active = ora.get('active_group')
    if active not in ('small', 'big', 'none'):
        err.append("oracle.active_group must be small, big or none")
    if ora.get('groups_are_exclusive'):
        for group, name in (('oracle-small', 'small'), ('oracle-big', 'big')):
            if name != active:
                for n in nodes:
                    if n.get('group') == group and n.get('state') in EXISTS:
                        err.append(f"node {n['name']} is {n['state']} but the active Oracle group is `{active}`; "
                                   "the small and big groups cannot both exist")

    # 6. The free Arm allowance.
    allow = ora.get('free_allowance', {})
    a1 = [n for n in nodes if n.get('shape') == 'VM.Standard.A1.Flex' and n.get('state') in EXISTS | {'planned'}]
    if sum(n.get('ocpus') or 0 for n in a1) > allow.get('a1_ocpus', 0):
        err.append("the A1 nodes need more OCPU than the free allowance")
    if sum(n.get('memory_gb') or 0 for n in a1) > allow.get('a1_memory_gb', 0):
        err.append("the A1 nodes need more memory than the free allowance")

    # 6b. The free x86 micro machines.
    micro = [n for n in nodes if n.get('shape') == 'VM.Standard.E2.1.Micro' and n.get('state') in EXISTS | {'planned'}]
    if len(micro) > allow.get('micro_count', 0):
        err.append("more free micro nodes than the free allowance (VM.Standard.E2.1.Micro)")

    # 6c. A node marked unproven must say what has not been seen.
    for n in nodes:
        if n.get('proven') is False and not n.get('proven_note'):
            err.append(f"node {n['name']}: `proven` is false but there is no `proven_note` saying what is missing")

    # 6d. The standing preference must be written down.
    pref = fleet.get('preference', {})
    order = pref.get('order', [])
    if [o.get('cloud') for o in order] != ['oracle', 'google', 'aws']:
        err.append("preference.order must list oracle, google, aws in that order, each with a `why`")
    for o in order:
        if not o.get('why'):
            err.append(f"preference.order: `{o.get('cloud')}` has no `why`")
    if not pref.get('other_credits'):
        err.append("preference.other_credits is missing")

    # 7. Disk sizes and the frozen disks.
    e, w = disk_problems(fleet, read_ids() if ids is False else ids, today)
    err += e
    warn += w

    # 8. Freshness (a warning only).
    try:
        seen = datetime.date.fromisoformat(fleet['verified_on'])
        age = ((today or datetime.date.today()) - seen).days
        if age > STALE_DAYS:
            warn.append(f"verified_on is {age} days old: look at the clouds again and update docs/fleet.json")
    except (KeyError, ValueError):
        err.append("verified_on must be a date like 2026-12-24")
    return err, warn


# ---------- docs/FLEET.md, rendered from the JSON ----------

def money(x):
    return 'n/a' if x is None else ('$0' if x == 0 else f'${x:g}/h')


def table(rows, cols):
    head = '| ' + ' | '.join(c for c, _ in cols) + ' |\n|' + '---|' * len(cols) + '\n'
    return head + ''.join('| ' + ' | '.join(str(f(r)) for _, f in cols) + ' |\n' for r in rows)


def size(n):
    if n.get('ocpus'):
        return f"{n['ocpus']:g} OCPU, {n['vcpus']} vCPU" + (f", {n['memory_gb']:g} GB" if n.get('memory_gb') else '')
    if n.get('workers'):
        return f"{n['workers']} workers"
    return f"{n['vcpus']} vCPU" if n.get('vcpus') else 'n/a'


def cols():
    return [('Node', lambda n: f"`{n['name']}`"), ('Shape', lambda n: f"`{n['shape']}`"),
            ('Place', lambda n: n['place']), ('Size', size),
            ('Dashboard', lambda n: f"`{n['dashboard_tag']}`" if n.get('dashboard_tag') else 'none'),
            ('Cost', lambda n: money(n['hourly_usd'])),
            ('State', lambda n: n['state'] + (' (unproven)' if n.get('proven') is False else ''))]


CLOUD = {'aws': 'AWS', 'gcp': 'Google', 'oci': 'Oracle', 'local': 'Laptop'}


def gb(x):
    return 'n/a' if x is None else f'{x:,.0f}' if float(x).is_integer() else f'{x:,g}'


def disk_sections(fleet):
    """The 'Disk sizes' and 'Frozen disks' sections of docs/FLEET.md."""
    nodes, lim, disks = fleet['nodes'], fleet['disk_limits'], fleet['disks']
    out = ['## Disk sizes\n',
           'A disk is where a machine keeps its files.\n'
           'Now is the size that exists, or is planned for a node that is not made yet.\n'
           'Sizes are in gigabytes (GB).\n',
           'Smallest is the least the provider will make for the image we use.\n'
           'Largest is the most one disk of ours could be, given what the account allows today.\n',
           table(nodes, [('Node', lambda n: f"`{n['name']}`"),
                         ('Now', lambda n: gb(node_disk(fleet, n)[1])),
                         ('Smallest', lambda n: gb(node_disk(fleet, n)[0])),
                         ('Largest', lambda n: gb(node_disk(fleet, n)[2])),
                         ('Billed while the node is off', lambda n: 'n/a' if n['provider'] == 'local'
                          else 'yes' if n['state'] in DISK_BILLS else 'no')])]
    out.append(f"Limits were read on `{lim['read_on']}`.\n"
               'A job that needs more room than a node has is the reason to make a disk bigger than the smallest one (docs/JOBS.md, "Disk size").\n')
    for prov in PROVIDERS:
        out.append(f"* **{CLOUD[prov]}:** {lim[prov]['basis']}")
    for n in nodes:
        if n.get('disk_max_gb') is not None:
            out.append(f"* **`{n['name']}`:** {n['disk_max_note']}")
    out.append('')
    frozen = disks['frozen']
    out += ['## Frozen disks\n',
            'A frozen disk is storage that keeps billing while no machine is using it.\n'
            'Most are snapshots, which are saved copies of a disk.\n'
            'They are listed so none is forgotten and none is deleted before its work is done.\n',
            'A snapshot is billed on the data it holds, so its size here is an upper bound.\n',
            f"Last listed from the clouds: `{disks['verified_on']}`.\n"]
    rows = []
    for prov in PROVIDERS:
        mine = [d for d in frozen if d['provider'] == prov]
        held = [n.get('disk_gb') or 0 for n in nodes if n['provider'] == prov and n['state'] in DISK_BILLS]
        if prov != 'local':
            rows.append((CLOUD[prov], len(mine), sum(d['size_gb'] for d in mine), len(held), sum(held)))
    out.append(table(rows, [('Cloud', lambda r: r[0]), ('Frozen disks', lambda r: r[1]),
                            ('Their size (GB)', lambda r: gb(r[2])), ('Nodes that exist', lambda r: r[3]),
                            ('Their disks (GB)', lambda r: gb(r[4]))]))
    out.append(table(frozen, [('Alias', lambda d: f"`{d['alias']}`"), ('Kind', lambda d: d['kind']),
                              ('Cloud', lambda d: CLOUD[d['provider']]), ('Place', lambda d: d['place']),
                              ('Size (GB)', lambda d: gb(d['size_gb'])), ('Made', lambda d: d['made_on']),
                              ('From node', lambda d: f"`{d['source_node']}`")]))
    rates = disks.get('rates', {})
    for d in frozen:
        extra = ''
        if d.get('stored_gb'):
            extra = f" It holds {d['stored_gb']:g} GB of data (read {d['stored_on']})"
            cost = month_usd(d, rates)
            if cost is not None:
                extra += f", {'at most' if rates[d['provider']].get('upper_bound') else 'about'} ${cost:.2f} a month"
            extra += '.'
        out.append(f"* **`{d['alias']}`:** {d['purpose']}{extra} Keep until: {d['keep_until']}{'' if d['keep_until'].endswith('.') else '.'}")
    if rates:
        out += ['', 'What a stored GB costs a month, used for the figures above and on the dashboard.\n'
                'Gigabytes here are the clouds\' own: 1 GB is 2^30 bytes.\n']
        for prov in PROVIDERS:
            if prov in rates:
                r = rates[prov]
                out.append(f"* **{CLOUD[prov]}:** ${r['usd_per_gb_month']:g} per GB-month (read {r['read_on']}). {r['basis']}")
    out += ['', 'Each alias stands for one cloud id.\n'
            f"The ids are in `{disks['ids_file']}` on the laptop, and git ignores that file.\n"
            f"{disks['ids_note']}\n",
            'The disk of each node has an id there too, under `disk:` and the node name.\n']
    return out


def render(fleet):
    nodes, plan, ora = fleet['nodes'], fleet['plan'], fleet['oracle']
    g = lambda grp: [n for n in nodes if n['group'] == grp]
    out = ['<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->\n',
           '# Fleet\n',
           'This page lists every machine the search can use, and which ones can exist together.\n'
           'It is the one place that says how many nodes each cloud has.\n',
           f"Last looked at the clouds: `{fleet['verified_on']}`.\n"
           'The state column says whether a machine exists, not whether it is running.\n'
           'Running or stopped changes by the hour, so it is not recorded here.\n'
           "The dashboard's orchestrator bar shows it, and `python3 checks/check_fleet.py --refresh` prints how the clouds differ from this page.\n",
           '## Which cloud first\n',
           'We prefer to use the clouds in this order.\n\n'
           + '\n'.join(f"{i}. **{o['cloud'].capitalize() if o['cloud'] != 'aws' else 'AWS'}.** {o['why']}" for i, o in enumerate(fleet['preference']['order'], 1)) + '\n'
           '* **Other credits:** ' + fleet['preference']['other_credits'] + '\n',
           '## The Oracle rule\n',
           'You can have **either** the Oracle small group **or** the Oracle big node, **but not both**.\n\n'
           '* **Small group:** ' + ', '.join(f"`{n['name']}`" for n in g('oracle-small')) + f" ({len(g('oracle-small'))} nodes).\n"
           '* **Big node:** ' + ', '.join(f"`{n['name']}`" for n in g('oracle-big')) + f" ({len(g('oracle-big'))} node).\n"
           '* **Why:** ' + ora['why_exclusive'] + '\n'
           '* **Free nodes:** outside this rule, but each still has to fit inside the trial credit cap.\n'
           '* **Enforced:** `make check` fails if a node of the inactive group exists.\n',
           '## The plan\n',
           'These counts are what the fleet is meant to be.\n'
           '`make check` fails if the nodes below, the cluster files or the dashboard disagree with them.\n',
           table([('Google cluster', plan['gcp'], '`gcp`'), ('AWS cluster', plan['aws'], '`aws`'),
                  ('Oracle, small group', plan['oracle_small'], '`oracle-small`'),
                  ('Oracle, big group', plan['oracle_big'], '`oracle-big`'),
                  ('Oracle, Always Free Arm', plan['oracle_free_a1'], '`oracle-free`'),
                  ('Oracle, Always Free x86 micro', plan['oracle_free_micro'], '`oracle-free-micro`'),
                  ('Local', plan['local'], '`local`')],
                 [('Group', lambda r: r[0]), ('Nodes', lambda r: r[1]), ('Name in `fleet.json`', lambda r: r[2])]),
           f"Active Oracle group: `{ora['active_group']}`.\n",
           '## Spending caps\n',
           'Each node has two caps, and both are set per node.\n',
           '* **Pacing cap:** `pacing_cap_usd` on the node in `docs/fleet.json`. The most it may have spent over its life before auto-wake stops starting it.',
           '* **What it is for:** a pause for a person to look at the spend, not a hard stop. Raise it once the spend has been checked.',
           '* **Hard cap:** the node\'s own budget, `PISOT_BUDGET_USD` in its private cluster file (for example $90 on an Oracle node). The node powers itself off there.',
           '* **Auto-wake:** uses the smaller of the two.\n',
           table([n for n in nodes if n.get('pacing_cap_usd') is not None],
                 [('Node', lambda n: f"`{n['name']}`"), ('Pacing cap', lambda n: f"${n['pacing_cap_usd']:g}")])]
    sections = [('Google', 'gcp'), ('AWS', 'aws'), ('Oracle small group', 'oracle-small'),
                ('Oracle big group', 'oracle-big'), ('Oracle Always Free Arm', 'oracle-free'),
                ('Oracle Always Free x86 micro', 'oracle-free-micro'), ('Local', 'local')]
    intro = {'oracle-small': 'Either this group or the big node, never both (see "The Oracle rule" above).\n',
             'oracle-big': 'Either this node or the small group, never both (see "The Oracle rule" above). One node, as much compute as the allowance fits.\n',
             'oracle-free': 'Always Free allowance: ' + f"{ora['free_allowance']['a1_ocpus']} OCPU and "
                            f"{ora['free_allowance']['a1_memory_gb']} GB of A1 in total.\n"
                            + ora['free_allowance']['source'] + '\n',
             'oracle-free-micro': 'Oracle lets a tenancy keep up to ' + f"{ora['free_allowance']['micro_count']} free x86 micro machines "
                                  '(about 1/8 of a core and 1 GB each). Too small to run the search; useful as a monitor or spare.\n'}
    for title, grp in sections:
        out += [f'## {title}\n', intro.get(grp, ''), table(g(grp), cols())]
        for n in g(grp):
            out.append(f"* **`{n['name']}`:** {n['state_note']}" + (f" Unproven: {n['proven_note']}" if n.get('proven_note') else '')
                       + (f" {n['notes']}" if n.get('notes') else '')
                       + (f" {n['dashboard_note']}" if n.get('dashboard_note') else '') + '\n')
        out.append('')
    out += disk_sections(fleet)
    out += ['## Templates\n', 'Example cluster files that are not nodes.\n']
    out += [f"* `{k}`: {v}" for k, v in fleet.get('templates', {}).items()]
    out += ['', '## How this is kept right\n',
            'Change `docs/fleet.json` in the same pull request that deploys, resizes or deletes a node.\n'
            'Then run `python3 checks/check_fleet.py --write` and commit `docs/FLEET.md`.\n',
            '* **Counts:** `plan` must equal the nodes listed.',
            '* **Cluster files:** each `cluster/ops/clusters/*.env.example` is a node or a template, and its shape, place, disk, workers and cost match.',
            '* **Dashboard:** each tag and status feed in `docs/dashboard.html` is a node here, and the other way round.',
            '* **Exclusive groups:** the small and big Oracle groups cannot both exist.',
            '* **Free Arm:** the A1 nodes together stay inside the free allowance.',
            '* **Disk sizes:** each node\'s disk is between its smallest and largest, and a largest that differs from the provider\'s has a reason.',
            '* **Frozen disks:** each has an alias, size, date, source node and a keep-until; the file holds no cloud id (the secret scan rules apply to it).',
            '* **Private ids:** on the laptop, which has `docs/disk_ids.local.json`, every frozen disk must have an id there, and an id with no entry here is a warning. Elsewhere this is skipped.',
            '* **Not checked:** the live clouds. This file is only as new as `verified_on`; it warns after 30 days. `--refresh` reads the clouds and prints the differences, and changes nothing.',
            '']
    return '\n'.join(out).rstrip('\n') + '\n'


# ---------- --refresh: read the clouds, print the differences, change nothing ----------

LIVE_STATES = ('running', 'stopped')                # what cluster/ops/lib.sh node_state says for a machine that exists
PRICE_DRIFT = 0.20                                  # report a recorded price that is this far from the Spot price


def real_run(cmd, timeout=120):
    """(returncode, stdout) of a command; never raises."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def live_state(name, run, clusters=CLUSTERS):
    """'running', 'stopped', 'none' (no such machine), 'no cluster file' or 'unreadable'."""
    if not os.path.exists(os.path.join(clusters, name + '.env')):
        return 'no cluster file'
    script = f'cd cluster/ops && . ./lib.sh && load_cluster {name} >/dev/null 2>&1 && node_state'
    rc, out = run(['bash', '-c', script])
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    return lines[-1] if rc == 0 and lines else 'unreadable'


def spot_range(n, run):
    """(low, high) of the latest Spot price per availability zone, or None."""
    region = n.get('place')
    if n.get('provider') != 'aws' or not n.get('spot') or not region:
        return None
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    rc, out = run(['aws', 'ec2', 'describe-spot-price-history', '--region', region, '--instance-types', n['shape'],
                   '--product-descriptions', 'Linux/UNIX', '--start-time', since,
                   '--query', 'SpotPriceHistory[].[AvailabilityZone,Timestamp,SpotPrice]', '--output', 'text'])
    if rc != 0:
        return None
    newest = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and (parts[0] not in newest or parts[1] > newest[parts[0]][0]):
            try:
                newest[parts[0]] = (parts[1], float(parts[2]))
            except ValueError:
                pass
    prices = [p for _, p in newest.values()]
    return (min(prices), max(prices)) if prices else None


def refresh_report(fleet, run=real_run, clusters=CLUSTERS):
    """Lines saying how the clouds differ from the file. Reads only; the caller writes nothing."""
    lines, differ = [], 0
    for n in fleet['nodes']:
        if n['provider'] == 'local':
            continue
        live = live_state(n['name'], run, clusters)          # the real cluster file is named after the node
        exists_now = live in LIVE_STATES
        recorded = n['state']
        if live in ('no cluster file', 'unreadable'):
            lines.append(f"?    {n['name']}: file says {recorded}; could not read the cloud ({live})")
        elif exists_now and recorded not in EXISTS:
            differ += 1
            lines.append(f"DIFF {n['name']}: file says {recorded}; the cloud has it ({live})")
        elif not exists_now and recorded in EXISTS:
            differ += 1
            lines.append(f"DIFF {n['name']}: file says it exists; the cloud has no such machine")
        else:
            lines.append(f"ok   {n['name']}: file says {recorded}; the cloud says {live} (running or stopped is not recorded)")
        band = spot_range(n, run)
        if band and n.get('hourly_usd'):
            lo, hi = band
            rec = n['hourly_usd']
            if rec < lo * (1 - PRICE_DRIFT) or rec > hi * (1 + PRICE_DRIFT) + 0.05:
                differ += 1
                lines.append(f"DIFF {n['name']}: file says ${rec:g}/h; Spot is now ${lo:.3f} to ${hi:.3f} per hour, "
                             "plus about $0.02 for the disk and address")
    lines.append(f"refresh: {differ} difference(s); nothing was changed. Change docs/fleet.json in a pull request if one is real.")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--write', action='store_true', help='rewrite docs/FLEET.md from docs/fleet.json')
    ap.add_argument('--refresh', action='store_true', help='read the clouds and print how they differ; writes nothing')
    a = ap.parse_args(argv)
    fleet = load()
    if a.refresh:
        print('\n'.join(refresh_report(fleet)))
        return 0
    if a.write:
        with open(FLEET_MD, 'w', encoding='utf-8', newline='\n') as f:
            f.write(render(fleet))
        print('wrote docs/FLEET.md')
        return 0
    err, warn = problems(fleet)
    try:
        with open(FLEET_MD, encoding='utf-8') as f:
            if f.read() != render(fleet):
                err.append('docs/FLEET.md is out of date: run `python3 checks/check_fleet.py --write`')
    except FileNotFoundError:
        err.append('docs/FLEET.md is missing: run `python3 checks/check_fleet.py --write`')
    for w in warn:
        print('WARN ', w)
    for e in err:
        print('FAIL ', e)
    n = len(fleet.get('nodes', []))
    print(f"fleet check: {n} nodes, {len(err)} problem(s), {len(warn)} warning(s)")
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
