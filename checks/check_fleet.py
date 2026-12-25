#!/usr/bin/env python3
"""Keep docs/fleet.json (the list of every node) honest, and docs/FLEET.md in step with it.

    python3 checks/check_fleet.py            check; exit 1 on any problem
    python3 checks/check_fleet.py --write    rewrite docs/FLEET.md from docs/fleet.json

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
"""
import argparse, datetime, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_secrets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_JSON = os.path.join(ROOT, 'docs', 'fleet.json')
FLEET_MD = os.path.join(ROOT, 'docs', 'FLEET.md')
DASHBOARD = os.path.join(ROOT, 'docs', 'dashboard.html')
CLUSTERS = os.path.join(ROOT, 'cluster', 'ops', 'clusters')
DISK_IDS = os.path.join(ROOT, 'docs', 'disk_ids.local.json')    # gitignored: alias -> the cloud's own id
STALE_DAYS = 30

STATES = {'running', 'stopped', 'held', 'terminated', 'absent', 'planned'}
EXISTS = {'running', 'stopped', 'held'}          # the machine, or its share of the allowance, is in use
GROUPS = {'gcp', 'aws', 'oracle-small', 'oracle-big', 'oracle-free', 'oracle-free-micro', 'local'}
PLAN_KEY = {'gcp': 'gcp', 'aws': 'aws', 'oracle-small': 'oracle_small', 'oracle-big': 'oracle_big',
            'oracle-free': 'oracle_free_a1', 'oracle-free-micro': 'oracle_free_micro', 'local': 'local'}
REQUIRED = ('name', 'group', 'provider', 'status_feed', 'place', 'shape', 'state', 'state_note',
            'hourly_usd', 'hourly_basis')
PROVIDERS = ('aws', 'gcp', 'oci', 'local')
FROZEN_KINDS = {'snapshot', 'volume', 'image', 'backup'}
FROZEN_REQUIRED = ('alias', 'kind', 'provider', 'place', 'size_gb', 'made_on', 'source_node', 'purpose', 'keep_until')
ALIAS_RE = re.compile(r'[a-z0-9][a-z0-9-]{2,60}')
HELD = {'stopped', 'held'}                       # the machine is off but its disk still bills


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
    for key, tag in (('GCP', 'GCP'), ('LOCAL', 'LOCAL')):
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
    head = '| ' + ' | '.join(c for c, _ in cols) + ' |\n| ' + ' | '.join(':---' for _ in cols) + ' |\n'
    return head + ''.join('| ' + ' | '.join(str(f(r)) for _, f in cols) + ' |\n' for r in rows)


def size(n):
    if n.get('ocpus'):
        return f"{n['ocpus']:g} OCPU, {n['vcpus']} vCPU" + (f", {n['memory_gb']:g} GB" if n.get('memory_gb') else '')
    if n.get('workers'):
        return f"{n['workers']} workers"
    return f"{n['vcpus']} vCPU" if n.get('vcpus') else 'n/a'


def cols():
    return [('Node', lambda n: f"`{n['name']}`"), ('Shape', lambda n: f"`{n['shape']}`"),
            ('Place', lambda n: f"`{n['place']}`" if n['provider'] != 'local' else n['place']),
            ('Size', size),
            ('Dashboard', lambda n: f"`{n['dashboard_tag']}`" if n.get('dashboard_tag') else 'none'),
            ('Cost', lambda n: money(n['hourly_usd'])),
            ('State', lambda n: f"`{n['state']}`" + (' (unproven)' if n.get('proven') is False else ''))]


CLOUD = {'aws': 'AWS', 'gcp': 'Google', 'oci': 'Oracle', 'local': 'Laptop'}


def gb(x):
    return 'n/a' if x is None else f'{x:,.0f}' if float(x).is_integer() else f'{x:,g}'


def node_note(n):
    parts = [n['state_note']]
    if n.get('proven_note'):
        parts.append(f"Unproven: {n['proven_note']}")
    if n.get('notes'):
        parts.append(n['notes'])
    if n.get('dashboard_note'):
        parts.append(n['dashboard_note'])
    return ' '.join(parts)


def disk_sections(fleet):
    """The 'Disk sizes' and 'Frozen disks' sections of docs/FLEET.md."""
    nodes, lim, disks = fleet['nodes'], fleet['disk_limits'], fleet['disks']
    out = ['## Disk sizes\n',
           'A disk is where a machine keeps its files, sized in gigabytes (GB).\\\n'
           '`Now` is the existing or planned size, `Smallest` is the image minimum, and `Largest` is the current account ceiling.\n',
           table(nodes, [('Node', lambda n: f"`{n['name']}`"),
                         ('Now (GB)', lambda n: gb(node_disk(fleet, n)[1])),
                         ('Smallest (GB)', lambda n: gb(node_disk(fleet, n)[0])),
                         ('Largest (GB)', lambda n: gb(node_disk(fleet, n)[2])),
                         ('Billed while off', lambda n: 'n/a' if n['provider'] == 'local'
                          else 'yes' if n['state'] in HELD else 'no')])]
    out.append(f"Limits were read on `{lim['read_on']}`.\\\n"
               'Size a disk above the minimum only when a planned job requires the room (`docs/JOBS.md`, "Disk size").\n')
    basis_rows = [(CLOUD[prov], lim[prov]['basis']) for prov in PROVIDERS]
    basis_rows += [(f"`{n['name']}`", n['disk_max_note']) for n in nodes if n.get('disk_max_gb') is not None]
    out.append(table(basis_rows, [('Cloud / node', lambda r: r[0]), ('Limit basis', lambda r: r[1])]))
    frozen = disks['frozen']
    out += ['## Frozen disks\n',
            'A frozen disk is storage (usually a snapshot) that keeps billing while no machine uses it.\\\n'
            'Snapshots bill on stored data rather than full volume size, so the size below is an upper bound.\\\n'
            f"Last listed from the clouds: `{disks['verified_on']}`.\n"]
    rows = []
    for prov in PROVIDERS:
        mine = [d for d in frozen if d['provider'] == prov]
        held = [n.get('disk_gb') or 0 for n in nodes if n['provider'] == prov and n['state'] in HELD]
        if prov != 'local':
            rows.append((CLOUD[prov], len(mine), sum(d['size_gb'] for d in mine), len(held), sum(held)))
    out.append(table(rows, [('Cloud', lambda r: r[0]), ('Frozen disks', lambda r: r[1]),
                            ('Frozen size (GB)', lambda r: gb(r[2])), ('Stopped nodes', lambda r: r[3]),
                            ('Stopped node disks (GB)', lambda r: gb(r[4]))]))
    out.append(table(frozen, [('Alias', lambda d: f"`{d['alias']}`"), ('Kind', lambda d: f"`{d['kind']}`"),
                              ('Cloud', lambda d: CLOUD[d['provider']]), ('Place', lambda d: f"`{d['place']}`"),
                              ('Size (GB)', lambda d: gb(d['size_gb'])), ('Made', lambda d: f"`{d['made_on']}`"),
                              ('From node', lambda d: f"`{d['source_node']}`")]))
    out.append(table(frozen, [('Alias', lambda d: f"`{d['alias']}`"),
                              ('Purpose', lambda d: d['purpose']),
                              ('Stored', lambda d: f"{d['stored_gb']:g} GB" if d.get('stored_gb') else '—'),
                              ('Keep until', lambda d: d['keep_until'])]))
    out += [f"Each alias maps to one cloud ID in `{disks['ids_file']}` on the laptop (gitignored).\\\n"
            f"{disks['ids_note']}\\\n"
            'Each node disk ID also lives there under `disk:<node>`.\n']
    return out


def split_lines(text):
    return re.sub(r'\. (?=[A-Z])', '.\\\n', text)


def render(fleet):
    nodes, plan, ora = fleet['nodes'], fleet['plan'], fleet['oracle']
    g = lambda grp: [n for n in nodes if n['group'] == grp]
    out = ['<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->\n',
           '# Fleet\n',
           'This page lists every machine the search can use, which ones can exist together, and what storage bills while idle.\\\n'
           f"Last verified against the clouds on `{fleet['verified_on']}` (state reflects that check, not a live feed).\n",
           '## Terms\n',
           'These cloud terms appear in the node and disk tables below.\n',
           table([('`OCPU`', 'One Oracle physical CPU core (2 hardware threads / vCPUs on x86, 1 on Arm).'),
                  ('`vCPU`', 'One virtual CPU thread allocated to a machine.'),
                  ('`Spot` / `Preemptible`', 'Discounted spare cloud capacity that the provider can reclaim on short notice.'),
                  ('`held`', 'Running machine paused from proof work so it can take test runs or act as a monitor.'),
                  ('Frozen disk', 'Snapshot or unattached volume that keeps billing while no machine runs.')],
                 [('Term', lambda r: r[0]), ('Meaning', lambda r: r[1])]),
           '## Which cloud first\n',
           'This priority order spends expiring credits before lower-cap clouds.\n\n'
           + '\n'.join(f"{i}. **{o['cloud'].capitalize() if o['cloud'] != 'aws' else 'AWS'}.** {o['why']}" for i, o in enumerate(fleet['preference']['order'], 1)) + '\n\n'
           + f"**Other credits:** {split_lines(fleet['preference']['other_credits'])}\n",
           '## The Oracle rule\n',
           'You can have **either** the Oracle small group **or** the Oracle big node, **but not both**.\\\n'
           'Switch groups by deleting the active group before creating the other.\n',
           table([('Small group', ', '.join(f"`{n['name']}`" for n in g('oracle-small')) + f" ({len(g('oracle-small'))} nodes)"),
                  ('Big node', ', '.join(f"`{n['name']}`" for n in g('oracle-big')) + f" ({len(g('oracle-big'))} node)"),
                  ('Why exclusive', ora['why_exclusive']),
                  ('Free nodes', 'Outside this rule, though each still has to fit inside the trial credit cap.'),
                  ('Enforcement', '`make check` fails if any node of the inactive group exists.')],
                 [('Rule', lambda r: r[0]), ('Detail', lambda r: r[1])]),
           '## The plan\n',
           'These counts define the intended fleet size per group.\\\n'
           '`make check` fails if `docs/fleet.json`, cluster example files, or `docs/dashboard.html` disagree.\n',
           table([('Google cluster', plan['gcp'], '`gcp`'), ('AWS cluster', plan['aws'], '`aws`'),
                  ('Oracle, small group', plan['oracle_small'], '`oracle-small`'),
                  ('Oracle, big group', plan['oracle_big'], '`oracle-big`'),
                  ('Oracle, Always Free Arm', plan['oracle_free_a1'], '`oracle-free`'),
                  ('Oracle, Always Free x86 micro', plan['oracle_free_micro'], '`oracle-free-micro`'),
                  ('Local', plan['local'], '`local`')],
                 [('Group', lambda r: r[0]), ('Nodes', lambda r: r[1]), ('Key in `docs/fleet.json`', lambda r: r[2])]),
           f"Active Oracle group: `{ora['active_group']}`.\n"]
    sections = [('Google', 'gcp'), ('AWS', 'aws'), ('Oracle small group', 'oracle-small'),
                ('Oracle big group', 'oracle-big'), ('Oracle Always Free Arm', 'oracle-free'),
                ('Oracle Always Free x86 micro', 'oracle-free-micro'), ('Local', 'local')]
    intro = {'gcp': 'Google Cloud Spot node running a fixed shard until S3 queue access is added.\n',
             'aws': 'Three regional AWS Spot nodes forming the primary high-core search cluster.\n',
             'oracle-small': 'Three smaller Oracle Flex nodes that fit together under the trial cap.\\\n'
                             'Either this group or the big node may exist, never both (see "The Oracle rule").\n',
             'oracle-big': 'Single large Oracle Flex node packing the trial allowance into one machine.\\\n'
                           'Either this node or the small group may exist, never both (see "The Oracle rule").\n',
             'oracle-free': f"Always Free Arm allowance: {ora['free_allowance']['a1_ocpus']} OCPU and "
                            f"{ora['free_allowance']['a1_memory_gb']} GB of `A1` in total.\\\n"
                            + split_lines(ora['free_allowance']['source']) + '\n',
             'oracle-free-micro': f"Oracle allows up to {ora['free_allowance']['micro_count']} free x86 micro machines (~1/8 core, 1 GB each).\\\n"
                                  'Too small for search work; used for the always-on orchestrator or as a spare.\n',
             'local': 'The operator laptop running under WSL as a zero-cost local node for quick test runs.\n'}
    for title, grp in sections:
        out += [f'## {title}\n', intro[grp], table(g(grp), cols()),
                table(g(grp), [('Node', lambda n: f"`{n['name']}`"), ('Notes', node_note)])]
    out += disk_sections(fleet)
    out += ['## Templates\n', 'Example cluster files that are starting templates rather than fleet nodes.\n',
            table(list(fleet.get('templates', {}).items()),
                  [('Template', lambda r: f"`{r[0]}`"), ('Description', lambda r: r[1])])]
    out += ['## How this is kept right\n',
            'Update `docs/fleet.json` in the same pull request that deploys, resizes, or deletes any node or disk.\\\n'
            'Then run `python3 checks/check_fleet.py --write` and commit the regenerated `docs/FLEET.md`.\n',
            table([('Counts', '`plan` must match the number of listed nodes in every group.'),
                   ('Cluster files', 'Every `cluster/ops/clusters/*.env.example` must be a node or template with matching shape, place, disk, workers, and cost.'),
                   ('Dashboard', 'Every dashboard tag and status feed in `docs/dashboard.html` must match `docs/fleet.json` in both directions.'),
                   ('Exclusive groups', 'Oracle small and big groups cannot both have existing nodes.'),
                   ('Free allowances', 'Always Free `A1` and micro totals must stay within Oracle limits.'),
                   ('Disk sizes', 'Every node disk must sit between provider min and max; any per-node override needs a reason.'),
                   ('Frozen disks', 'Each entry needs alias, kind, size, date, source node, and keep-until; no raw cloud IDs allowed.'),
                   ('Private IDs', 'On the laptop (`docs/disk_ids.local.json`), every frozen disk needs an ID and extra IDs warn; skipped in CI.'),
                   ('Freshness', 'Never calls live clouds; `verified_on` older than 30 days warns.')],
                  [('Check', lambda r: r[0]), ('Enforced rule', lambda r: r[1])])]
    return '\n'.join(out).rstrip('\n') + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--write', action='store_true', help='rewrite docs/FLEET.md from docs/fleet.json')
    a = ap.parse_args(argv)
    fleet = load()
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
