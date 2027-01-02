"""Checks for dashboard provider on/off switches.

A switched-off provider (e.g. Oracle never set up, credits exhausted) loses
its status pill.
Its work still counts in the totals. The off set persists in localStorage;
?disable=ora,aws overrides for one visit.

Run: python3 analysis/test_dashboard_providers.py
"""
import os
import re
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html')).read()
PILLS = open(os.path.join(REPO, 'docs', 'dashboard', 'pills.js')).read()


def test_static_wiring():
    # One switch per provider: GCP, AWS and LOCAL default on, Oracle (one switch) off until status_fleet.json has an Oracle machine.
    for sw in ('swGcp', 'swAws', 'swLocal'):
        assert f'id="{sw}" checked' in HTML, sw
    assert 'id="swOra">' in HTML
    assert 'swOrb' not in HTML and 'pillOrb' not in HTML, 'there is no second Oracle switch or pill'
    assert "const DEFAULT_OFF = ['ora'];" in HTML
    # No provider cards: the switches hide only the status pill.
    assert 'svc-card' not in HTML and 'svcGrid' not in HTML
    assert "['pill' + p.prefix]" in HTML + PILLS
    # A switch hides, it does not subtract: no feed is skipped or dropped.
    assert not re.search(r"providerOn\('\w+'\)\s*\?\s*(await\s+)?(fetchOpt|merge|gcp\b|local\b)", HTML)
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js')).read()  # render moved out; the page loads both
    for merged in ('renderAll(gcp,', 'mergeAwsFeeds(awsRes),', 'mergeOraFeeds(oraRes),'):
        assert merged in shipped, merged
    # Persistence + URL override.
    assert 'pisotDisabledProviders' in HTML
    assert "params.get('disable')" in HTML
    print('[ok] provider switch wiring (pills only; totals keep every provider)')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
assert.deepStrictEqual([...parseDisabledProviders('ora')], ['ora']);
assert.deepStrictEqual([...parseDisabledProviders('oracle,aws')].sort(),
  ['aws', 'ora']);
assert.deepStrictEqual([...parseDisabledProviders('OCI, google, pc')].sort(),
  ['gcp', 'local', 'ora']);
// Oracle has one switch. Every name it ever had (a saved setting or an old link) means it.
for (const old of ['oracle', 'oci', 'ora-small', 'ora-big', 'big', 'orb', 'ORB', ' Ora-Big '])
  assert.deepStrictEqual([...parseDisabledProviders(old)], ['ora'], old);
assert.deepStrictEqual([...parseDisabledProviders('big,ora-small,orb')], ['ora']);
assert.deepStrictEqual([...parseDisabledProviders('orb,aws')].sort(), ['aws', 'ora']);
// What an earlier visit saved: the old two-key list, as the page joins and parses it.
assert.deepStrictEqual([...parseDisabledProviders(['ora', 'orb'].join(','))], ['ora']);
assert.deepStrictEqual([...parseDisabledProviders('')], []);
assert.deepStrictEqual([...parseDisabledProviders('bogus,,')], []);
assert.deepStrictEqual([...parseDisabledProviders(null)], []);
console.log('[ok] parseDisabledProviders');
"""


def test_parse_disabled():
    if not shutil.which('node'):
        print('[skip] node unavailable')
        return
    cfg = re.search(r'^const PROVIDERS = \[.*?\n\];\n', HTML, re.S | re.M)
    assert cfg, 'PROVIDERS not found in dashboard.html'
    als = re.search(r'^const PROVIDER_ALIASES = \{.*?\};\n', HTML, re.S | re.M)
    assert als, 'PROVIDER_ALIASES not found in dashboard.html'
    fn = re.search(r'function parseDisabledProviders\(raw\) \{.*?\n\}\n', PILLS, re.S)
    assert fn, 'parseDisabledProviders not found in dashboard/pills.js'
    js = JS_TEST.replace('__FUNCS__', cfg.group(0) + als.group(0) + fn.group(0))
    r = subprocess.run(['node', '-e', js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    print(r.stdout.strip())


if __name__ == '__main__':
    test_static_wiring()
    test_parse_disabled()
    print('all provider-switch checks passed')
