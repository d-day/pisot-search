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
  * docs/FLEET.md is exactly what the JSON renders to
An out-of-date verified_on date only warns: the file records what a person last looked at.
"""
import argparse, datetime, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLEET_JSON = os.path.join(ROOT, 'docs', 'fleet.json')
FLEET_MD = os.path.join(ROOT, 'docs', 'FLEET.md')
DASHBOARD = os.path.join(ROOT, 'docs', 'dashboard.html')
CLUSTERS = os.path.join(ROOT, 'cluster', 'ops', 'clusters')
STALE_DAYS = 30

STATES = {'running', 'stopped', 'held', 'terminated', 'absent', 'planned'}
EXISTS = {'running', 'stopped', 'held'}          # the machine, or its share of the allowance, is in use
GROUPS = {'gcp', 'aws', 'oracle-small', 'oracle-big', 'oracle-free', 'oracle-free-micro', 'local'}
PLAN_KEY = {'gcp': 'gcp', 'aws': 'aws', 'oracle-small': 'oracle_small', 'oracle-big': 'oracle_big',
            'oracle-free': 'oracle_free_a1', 'oracle-free-micro': 'oracle_free_micro', 'local': 'local'}
REQUIRED = ('name', 'group', 'provider', 'status_feed', 'place', 'shape', 'state', 'state_note',
            'hourly_usd', 'hourly_basis')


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


def problems(fleet, clusters_dir=CLUSTERS, html=None, today=None):
    """Return (errors, warnings), two lists of plain-English lines."""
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

    # 7. Freshness (a warning only).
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


def render(fleet):
    nodes, plan, ora = fleet['nodes'], fleet['plan'], fleet['oracle']
    g = lambda grp: [n for n in nodes if n['group'] == grp]
    out = ['<!-- Generated from docs/fleet.json by `python3 checks/check_fleet.py --write`. Do not edit by hand. -->\n',
           '# Fleet\n',
           'This page lists every machine the search can use, and which ones can exist together.\n'
           'It is the one place that says how many nodes each cloud has.\n',
           f"Last looked at the clouds: `{fleet['verified_on']}`.\n"
           'The state column is what a person saw on that day, not a live feed.\n',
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
           f"Active Oracle group: `{ora['active_group']}`.\n"]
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
            '* **Not checked:** the live clouds. This file is only as new as `verified_on`; it warns after 30 days.',
            '']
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
