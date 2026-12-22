"""Checks for dashboard provider on/off switches.

A disabled provider (e.g. Oracle never set up, credits exhausted) loses
its card and status pill, is not fetched or merged into totals, and the
remaining provider boxes widen to fill the dashboard width. The off set
persists in localStorage; ?disable=ora,aws overrides for one visit.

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
    # One switch per provider, all defaulting on.
    for sw in ('swGcp', 'swAws', 'swOra', 'swLocal'):
        assert f'id="{sw}" checked' in HTML, sw
    # Grid width follows the enabled count (boxes widen, no empty track).
    assert 'repeat(var(--svc-cols, 4), minmax(0, 1fr))' in HTML
    assert "setProperty('--svc-cols', Math.max(1, on.length))" in HTML
    # Card + pill both hidden when off.
    assert "['card' + p.prefix, 'pill' + p.prefix]" in HTML
    # Disabled providers are neither fetched nor merged into totals.
    assert "providerOn('ora') ? await fetchOpt(item.url) : null" in HTML
    assert "providerOn('ora') ? mergeOraFeeds(oraRes) : null" in HTML
    assert "providerOn('gcp') ? gcp : null" in HTML
    # Persistence + URL override.
    assert 'pisotDisabledProviders' in HTML
    assert "params.get('disable')" in HTML
    print('[ok] provider switch wiring (cards, pills, grid, fetch, merge)')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
assert.deepStrictEqual([...parseDisabledProviders('ora')], ['ora']);
assert.deepStrictEqual([...parseDisabledProviders('oracle,aws')].sort(),
  ['aws', 'ora']);
assert.deepStrictEqual([...parseDisabledProviders('OCI, google, pc')].sort(),
  ['gcp', 'local', 'ora']);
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
