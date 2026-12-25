"""Checks for dashboard provider on/off switches.

A switched-off provider (e.g. Oracle never set up, credits exhausted) loses
its card and status pill and the remaining boxes widen to fill the width.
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


def test_static_wiring():
    # One switch per provider: GCP, AWS and LOCAL default on, the two Oracle boxes off.
    for sw in ('swGcp', 'swAws', 'swLocal'):
        assert f'id="{sw}" checked' in HTML, sw
    for sw in ('swOra', 'swOrb'):
        assert f'id="{sw}">' in HTML, sw
    assert "const DEFAULT_OFF = ['ora', 'orb'];" in HTML
    # Grid width follows the enabled count (boxes widen, no empty track).
    assert 'repeat(var(--svc-cols, 4), minmax(0, 1fr))' in HTML
    assert "setProperty('--svc-cols', Math.max(1, on.length))" in HTML
    # Card + pill both hidden when off.
    assert "['card' + p.prefix, 'pill' + p.prefix]" in HTML
    # A switch hides, it does not subtract: no feed is skipped or dropped.
    assert not re.search(r"providerOn\('\w+'\)\s*\?\s*(await\s+)?(fetchOpt|merge|gcp\b|local\b)", HTML)
    for merged in ('renderAll(gcp,', 'mergeAwsFeeds(awsRes),', 'mergeOraFeeds(oraRes),'):
        assert merged in HTML, merged
    # Persistence + URL override.
    assert 'pisotDisabledProviders' in HTML
    assert "params.get('disable')" in HTML
    print('[ok] provider switch wiring (cards, pills, grid; totals keep every provider)')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
assert.deepStrictEqual([...parseDisabledProviders('ora')], ['ora']);
assert.deepStrictEqual([...parseDisabledProviders('oracle,aws')].sort(),
  ['aws', 'ora']);
assert.deepStrictEqual([...parseDisabledProviders('OCI, google, pc')].sort(),
  ['gcp', 'local', 'ora']);
// ORA-BIG has its own switch; 'oracle' and 'oci' still mean the ORA-SMALL group only.
assert.deepStrictEqual([...parseDisabledProviders('ora-big')], ['orb']);
assert.deepStrictEqual([...parseDisabledProviders('big,ora-small')].sort(), ['ora', 'orb']);
assert.deepStrictEqual([...parseDisabledProviders('')], []);
assert.deepStrictEqual([...parseDisabledProviders('bogus,,')], []);
assert.deepStrictEqual([...parseDisabledProviders(null)], []);
console.log('[ok] parseDisabledProviders');
"""


def test_parse_disabled():
    if not shutil.which('node'):
        print('[skip] node unavailable')
        return
    m = re.search(r'const PROVIDERS = \[.*?\n\}\n(?=let disabledProviders)',
                  HTML, re.S)
    assert m, 'provider config / parser not found in dashboard.html'
    js = JS_TEST.replace('__FUNCS__', m.group(0))
    r = subprocess.run(['node', '-e', js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    print(r.stdout.strip())


if __name__ == '__main__':
    test_static_wiring()
    test_parse_disabled()
    print('all provider-switch checks passed')
