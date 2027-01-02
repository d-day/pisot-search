#!/usr/bin/env python3
"""Turnstile classifier: which CI tiers a pull request's changed paths can break.

Reads changed paths on standard input, one per line, and prints one `name=value` line per
output of the `changes` job in `.github/workflows/tests.yml` (`full`, `docs_only`, `analysis`,
`fleet`, `cluster`, `rust`, `enum`).  The workflow pipes `git diff --name-only --no-renames
"$BASE...$HEAD"` into it, so a rename lists both the old and the new path.

    python3 checks/classify_paths.py --event pull_request < paths.txt

Any event other than a pull request runs every tier.
`--ledger` instead prints whether the two ledger checks apply (`touches_ledger`).  Standard library only.
"""
import argparse
import sys

TIERS = ('analysis', 'fleet', 'cluster', 'rust', 'enum')
OUTPUTS = ('full', 'docs_only', 'pages') + TIERS

# CI plumbing: a change here can break every tier.
PLUMBING_PREFIXES = ('.github/workflows/', '.github/actions/')
PLUMBING_FILES = ('Makefile', 'checks/run_parallel.py', 'checks/classify_paths.py')


def is_plumbing(path):
    name = path.rsplit('/', 1)[-1]
    return (path.startswith(PLUMBING_PREFIXES) or path in PLUMBING_FILES
            or (name.startswith('requirements') and name.endswith('.txt')))


# Documentation-like files that a test reads.  A change to one of these is not docs-only:
# the python tiers run.  `checks/test_classify_paths.py` scans the test sources and fails when
# a test names a documentation file that is neither here nor in MENTIONED_ONLY.
READ_BY_TESTS = frozenset((
    '.gitignore',                               # analysis/test_certsearch_engine.py asks git to ignore a path
    'AGENTS.md',                                # cluster/ops/test_wake.py, checks/test_agents_links.py
    'docs/CONTROL_SUMMARY.md',                  # cluster/ops/test_wake.py
    'docs/COST_ACCOUNTING.md',                  # analysis/test_dashboard_eta.py
    'docs/CUTS_AND_EXCLUSIONS.md',              # analysis/test_exclusion_library.py
    'docs/FABLE_REVIEW.md',                     # analysis/test_exclusion_library.py
    'docs/JOBS.md',                             # cluster/ops/test_wake.py
    'docs/NOTIFICATIONS.md',                    # cluster/node/test_notices.py
    'docs/ORACLE.md',                           # cluster/orchestrator/test_keepalive.py
    'docs/TEST_RUNS.md',                        # cluster/ops/test_wake.py
    'docs/helpers/hard-work.md',                # checks/test_agents_links.py
    'docs/helpers/math.md',                     # checks/test_agents_links.py
    'analysis/root_coordinate_cuts/ops/README.md',   # checks/test_recipes_use_jobs.py
    'analysis/root_coordinate_cuts/ops/jobs.md',     # checks/test_recipes_use_jobs.py, analysis/test_certsearch_engine.py
    'rust/certsearch/README.md',                # checks/test_recipes_use_jobs.py
    'rust/certcheck/README.md',                 # checks/test_recipes_use_jobs.py
))

# Documentation files that tests name only in a docstring, a comment or an expected message,
# never open.  Each one was read by hand.
MENTIONED_ONLY = frozenset((
    'docs/ASTRA_WALK_FAST.md',        # docstrings in analysis/test_walk_*.py
    'docs/CODENAMES.md',              # docstring in analysis/test_switch_names.py
    'README.md',                      # cluster/node/test_update.py writes its own README.md in a temporary repository
    'docs/BILLED_COST.md',            # cluster/test_cost.py expects its name in an error message
    'docs/DASHBOARD_SPEED_PLAN.md',   # docstring in analysis/test_watch_speed.py
    'docs/DEV_ENVIRONMENT.md',        # docstring in checks/test_agents_links.py
    'docs/LIVE_SETTINGS.md',          # docstring in cluster/test_live_settings.py
    'docs/MODEL_ROUTING.md',          # docstring in checks/test_agents_links.py
    'docs/SHARED_WORK_LIST.md',       # docstring in cluster/test_work_list.py
    'docs/SNAPSHOT_INSPECT.md',       # docstring in cluster/node/test_snapshot_mount.py
    'docs/WORK_LIST_JOBS.md',         # docstring in cluster/node/test_jobs.py
    'docs/reviews/bookends_A7_phi3_forced_q1.md',   # docstring in analysis/test_phi3_weight.py
    'docs/reviews/elbowroom_A6_tz_exact_design.md',   # docstring in analysis/test_tz_exact.py
    'docs/reviews/elbowroom_A6_astra_review.md',   # docstring in analysis/test_enum_q_vb_prepare.py
    'docs/reviews/last-look_A15_lf_exact_design.md',   # docstring in analysis/test_lf_exact.py
    'docs/reviews/STEP0_root_coordinate_signoff.md',   # docstring in analysis/test_coord_caps.py
    'cluster/node/README.md',         # docstring in cluster/node/test_grace_commitment.py
    'docs/t14-readiness/certification-problems.md',   # comment in analysis/test_fast_drain.py
    'analysis/cube-pair/astra_a/kernel_a.md',   # docstrings in analysis/test_cube_pair_probe_a.py, test_cube_pair_real_units_a.py
    'docs/t14-readiness/certification-problems.md',   # comment in analysis/test_fast_drain.py
    'analysis/cube-pair/ERROR_BUDGET_A.md',     # docstrings in analysis/test_cube_pair_consts_a.py, checks/test_enum_q_build_flags.py
))

NON_TEXT_DOCS = ('.svg', '.png', '.jpg', '.jpeg', '.gif', '.zip')


def is_docs_only(path):
    """True for a file no test reads: prose, pictures and archives under docs/, and `LICENSE`."""
    if path in READ_BY_TESTS:
        return False
    if path == 'LICENSE':
        return True
    if path.endswith('.md'):
        return True
    if path.startswith('docs/'):
        # A page, script or data file under docs/ (`.html`, `.js`, `.json`) is read by tests.
        return path.endswith(NON_TEXT_DOCS)
    return False


# Pages tier: a change to nothing but these files, and prose no test reads, runs `make test-pages`
# instead of the analysis, fleet and cluster tiers. Each page file is read only by the tests that
# `make test-pages` runs: `checks/test_classify_paths.py` scans the test sources to prove it.
#   docs/dashboard.html, analysis/dashboard_page.js: analysis/test_dashboard_*.py, test_exclusion_library.py,
#     test_watch_speed.py, the page-drawing tests of test_test_runs.py (PAGES_RUN_TESTS in the Makefile),
#     and checks/test_nodes.py (the node check compares the page's node tags with their feeds).
#   docs/dashboard_sim.js: its own analysis/test_dashboard_sim.py.
#   docs/dashboard/eta.js: analysis/test_dashboard_eta_unit.py (node unit tests) plus every
#     analysis/test_dashboard_*.py render test, which runs it through the page harness.
#   docs/dashboard/jobs_timeline.js: analysis/test_dashboard_jobs_unit.py, same shape.
#   docs/dashboard/spark.js: analysis/test_dashboard_spark_unit.py, same shape.
#   docs/dashboard/billing.js: analysis/test_dashboard_billing_unit.py, same shape.
#   docs/dashboard/ddb_cap.js: analysis/test_dashboard_ddb_unit.py, same shape.
#   docs/dashboard/heartbeat.js: the heartbeat/watch-speed/ticks/steady-beats render tests.
#   docs/dashboard/format.js: analysis/test_dashboard_format_unit.py, same shape as the eta one.
#   docs/dashboard/found.js: analysis/test_dashboard_found_unit.py, same shape.
#   docs/dashboard/checkpoint.js: analysis/test_dashboard_checkpoint_unit.py, same shape.
#   docs/dashboard/flex.js: analysis/test_dashboard_flex_unit.py, same shape.
#   docs/dashboard/pills.js: analysis/test_dashboard_pills_unit.py, same shape.
#   docs/dashboard/testruns.js: analysis/test_dashboard_testruns_unit.py, same shape.
#   docs/dashboard/certactions.js: analysis/test_dashboard_certactions_unit.py, same shape.
#   docs/dashboard/playback.js: analysis/test_dashboard_playback_unit.py, same shape.
#   docs/dashboard/feeds.js: analysis/test_dashboard_feeds_unit.py, same shape.
#   docs/dashboard/heatmap.js: analysis/test_dashboard_heatmap_unit.py, same shape.
#   docs/dashboard/orchbar.js: analysis/test_dashboard_orchbar_unit.py, same shape.
#   docs/dashboard/renderall.js: analysis/test_dashboard_renderall_unit.py, same shape.
#   docs/dashboard/heatprefix.js: analysis/test_dashboard_heatprefix_unit.py, same shape.
#   docs/dashboard/testabout.js: analysis/test_dashboard_testabout_unit.py, same shape.
#   docs/dashboard/capmath.js: analysis/test_dashboard_capmath_unit.py, same shape.
#   docs/dashboard/tour.js: analysis/test_dashboard_tour_unit.py, same shape.
#   docs/dashboard/bootloop.js: analysis/test_dashboard_bootloop_unit.py, same shape.
#   docs/exclusion_library.html, docs/intro.html: test_exclusion_library.py and test_dashboard_tour.py.
#   docs/tollbooth.html: test_dashboard_tollbooth.py (it is also opened by the dashboard's 🚧 button).
# Not eligible: docs/disks.json, docs/certified_rows.json and docs/exclusion_library.json, which cluster
# tests and frontier tests read too.
PAGES_FILES = frozenset((
    'docs/dashboard.html', 'docs/dashboard_sim.js', 'docs/dashboard/eta.js', 'docs/dashboard/jobs_timeline.js', 'docs/dashboard/spark.js', 'docs/dashboard/billing.js', 'docs/dashboard/ddb_cap.js', 'docs/dashboard/heartbeat.js', 'docs/dashboard/format.js', 'docs/dashboard/found.js', 'docs/dashboard/checkpoint.js', 'docs/dashboard/flex.js', 'docs/dashboard/pills.js', 'docs/dashboard/testruns.js', 'docs/dashboard/certactions.js', 'docs/dashboard/playback.js', 'docs/dashboard/feeds.js', 'docs/dashboard/heatmap.js', 'docs/dashboard/orchbar.js', 'docs/dashboard/renderall.js', 'docs/dashboard/heatprefix.js', 'docs/dashboard/testabout.js', 'docs/dashboard/capmath.js', 'docs/dashboard/tour.js', 'docs/dashboard/bootloop.js',
    'docs/exclusion_library.html', 'docs/intro.html', 'docs/tollbooth.html', 'analysis/dashboard_page.js',
))
PAGES_TESTS = ('analysis/test_dashboard_', 'analysis/test_exclusion_library.py', 'analysis/test_watch_speed.py')


def is_pages_path(path):
    # A dashboard module's unit test (docs/dashboard/x.test.js) is run by the pages tier's test_dashboard_*_unit.py.
    if path.startswith('docs/dashboard/') and path.endswith('.test.js'):
        return True
    return path in PAGES_FILES or (path.startswith(PAGES_TESTS) and path.endswith('.py'))


def tiers_for(path):
    """The tiers a non-docs path can break, as a set of names (`full` included)."""
    t = set()
    name = path.rsplit('/', 1)[-1]
    if path in READ_BY_TESTS or path.startswith('docs/') or path.endswith('.md'):
        # A page, script, data file or prose file that tests read: the python tiers, whatever tree it sits in.
        return {'analysis', 'fleet', 'cluster'}
    if is_plumbing(path):
        t.add('full')
    if path.startswith(('analysis/', 'checks/')):
        t.add('analysis')
    if path.startswith('checks/'):
        t.add('cluster')                 # checks/test_*.py run in cluster-rest-2
    if path.startswith('cluster/'):
        t.update(('cluster', 'fleet', 'analysis'))   # about 30 analysis tests mention cluster
    if path in ('analysis/test_test_runs.py', 'analysis/dashboard_page.js'):
        t.add('fleet')                   # the fleet tier runs test_test_runs.py, which reads the page script
    if path.startswith(('rust/', 'certificates/')) or path == 'checks/check_rust_certs.py':
        t.add('rust')
    if path.startswith('rust/'):
        t.add('analysis')                # analysis/test_certsearch_suite.py imports rust/certsearch/suite.py
    if path.startswith('muse-resume/') or name.endswith(('.c', '.h')):
        t.update(('enum', 'analysis', 'fleet', 'cluster'))   # fleet tests run the real worker.py
    if name.endswith('.py'):
        t.add('analysis')                # a Python file outside the named trees still gets a tier
    return t


# Everything the two ledger checks (`make check-results`, `make check-survivors`) read.
LEDGER_PREFIXES = ('muse-resume/pipeline/ledger/',)
LEDGER_FILES = ('muse-resume/pipeline/q_search_results.jsonl', 'muse-resume/pipeline/evidence.py',
                'checks/check_results.py', 'checks/check_survivors.py', 'checks/gitdiff.py',
                'checks/ledger_pin.py', 'checks/survivor_pin.json', 'checks/compact_pin.json',
                'Makefile', '.github/workflows/tests.yml')


def touches_ledger(paths, event='pull_request'):
    """True when the ledger checks have something new to look at.

    Always true outside a pull request. For a pull request: the ledger file, the archived cells,
    `evidence.py` (the one rule for survivors), the two check scripts, `gitdiff.py`, or the `Makefile` and
    workflow that run them.
    """
    if event != 'pull_request':
        return True
    return any(p.strip() in LEDGER_FILES or p.strip().startswith(LEDGER_PREFIXES) for p in paths)


def classify(paths, event='pull_request'):
    """Return the workflow outputs, as a dict of name -> bool."""
    out = dict.fromkeys(OUTPUTS, False)
    if event != 'pull_request':
        out['full'] = True               # push to main, nightly, manual: everything runs
    else:
        out['docs_only'] = True
        pages, other = False, False
        for p in (p.strip() for p in paths):
            if not p:
                continue
            if is_docs_only(p):
                continue
            out['docs_only'] = False
            if is_pages_path(p):
                pages = True
            else:
                other = True
            t = tiers_for(p)
            if 'full' in t:
                out['full'] = True
            for tier in TIERS:
                if tier in t:
                    out[tier] = True
        if pages and not other and not out['full']:
            # Only page files and their tests: `make test-pages` stands in for the python tiers.
            out.update(pages=True, analysis=False, fleet=False, cluster=False)
    if out['full']:
        out.update(docs_only=False, pages=False, **dict.fromkeys(TIERS, True))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--event', default='pull_request', help='GitHub event name; only pull_request is tiered')
    ap.add_argument('--ledger', action='store_true', help='print only `ledger=true|false`: do the ledger checks apply')
    args = ap.parse_args(argv)
    paths = sys.stdin.read().splitlines()
    if args.ledger:
        print('ledger=%s' % ('true' if touches_ledger(paths, args.event) else 'false'))
        return
    print('Changed files:', file=sys.stderr)
    for p in paths:
        print('  ' + p, file=sys.stderr)
    out = classify(paths, args.event)
    for k, v in out.items():
        print('%s=%s' % (k, 'true' if v else 'false'))
    print('Tiers: ' + ' '.join('%s=%s' % (k, 'true' if v else 'false') for k, v in out.items()), file=sys.stderr)


if __name__ == '__main__':
    main()
