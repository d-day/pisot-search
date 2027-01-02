"""The dashboard's script modules stay in step between page and harness.

docs/dashboard.html loads docs/dashboard/*.js before its main block, and
analysis/dashboard_page.js runs the same files in the same order. This test fails
when a module is added to one list and not the other, or the orders differ.

Run: python3 analysis/test_dashboard_modules.py
"""
import os
import re

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))


def test_page_and_harness_load_the_same_modules_in_order():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    with open(os.path.join(REPO, 'analysis', 'dashboard_page.js'), encoding='utf-8') as f:
        harness = f.read()
    tags = re.findall(r'<script src="(docs/dashboard/[^"]+\.js)"></script>', page)
    tags += ['docs/' + t for t in re.findall(r'<script src="(dashboard/[^"]+\.js)"></script>', page)]
    m = re.search(r'const PAGE_MODULES = \[(.*?)\];', harness, re.S)
    assert m, 'PAGE_MODULES not found in dashboard_page.js'
    modules = re.findall(r"'([^']+)'", m.group(1))
    assert tags == modules, (tags, modules)
    print('[ok] page script tags match the harness module list: %s' % ', '.join(modules))


if __name__ == '__main__':
    test_page_and_harness_load_the_same_modules_in_order()
    print('all dashboard module checks passed')
