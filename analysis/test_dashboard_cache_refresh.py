"""Stale-HTML guard: in-app webviews must not keep old dashboard layout while feeds stay live."""
from pathlib import Path
root = Path(__file__).parents[1]
html = (root / "docs/dashboard.html").read_text()
html += (root / "docs/dashboard/bootloop.js").read_text()  # the stale-page check moved out; the page loads both
assert "checkPageFresh" in html
assert "cache:'no-store'" in html and "method:'HEAD'" in html
assert "newer > mine + 60000" in html
assert "sessionStorage.getItem(key)" in html  # reload at most once per publish
print("[ok] dashboard cache refresh: HEAD check, once-per-publish reload")
