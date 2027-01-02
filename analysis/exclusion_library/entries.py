"""Hand-written records of the exclusion library: what the repository's tables cannot say.

Cells and thresholds are read from files by build_library.py.  What lives here is the part a table
cannot hold: dates, authors, review states and plain-English descriptions, each taken from the
document named in `source`, `review` or `history`.  Nothing here is a new judgement.

Three kinds of entry:

  EVENTS    a block of the search is excluded (a proof, a claim or a proposal).  Squares on the map.
  PROGRESS  work aimed at excluding blocks that has not produced an exclusion yet.  Squares on the map.
  CUTS      prunes inside the search tree or on survivors.  They have no square of their own; the
            `footprint` says which squares they act on.

Every entry carries `review_items`: the items of docs/FABLE_REVIEW.md it stands for ('A.6', or 'B.' and the
row's name in section B).  LEFT_OUT lists what the review list or the audit records but the map leaves out on
purpose, so that the page can show that nothing was forgotten.  The test fails when an item of section A or a
row of section B is in neither.
"""

GH = 'https://github.com/d-day/pisot-search'
BLOB = GH + '/blob/main/'
PLAN = BLOB + 'docs/T14_T15_MULTINODE_PLAN.md'

# Strongest first.  A block that two exclusions cover shows the better-supported one.
STATUS = {
    'reviewed': {'rank': 4, 'color': '#38bdf8', 'label': 'Certified, reviewed once',
                 'text': 'Exact certificates, machine-checked, and one reviewer who is not the author found no gap. '
                         'The entry\'s Review line says whether a second reviewer is still wanted.'},
    'certified': {'rank': 3, 'color': '#fbbf24', 'label': 'Certified, not reviewed',
                  'text': 'Exact certificates, machine-checked. Nobody but the author has read the argument.'},
    'proposed': {'rank': 2, 'color': '#c084fc', 'label': 'Proposed',
                 'text': 'Certificates exist and a checker accepted them. No worker skips these blocks, '
                         'and no cap table lists them.'},
    'unproven': {'rank': 1, 'color': '#fb923c', 'label': 'Claimed, unproven',
                 'text': 'A claimed cap that no proof in this repository supports.'},
    'scope': {'rank': 0, 'color': '#64748b', 'label': 'Outside the search',
              'text': 'Not a theorem: the search is defined to stop here.'},
}

# Work in progress is drawn as stripes or dots over a square, never as a solid fill:
# nothing here excludes anything yet.
PROGRESS_STATUS = {
    'partial': {'color': '#f472b6', 'label': 'Partly closed',
                'text': 'Some first coefficients of the block are excluded by checked certificates; others are open.'},
    'ran': {'color': '#e2e8f0', 'label': 'Ran and checked, no claim yet',
            'text': 'A search ran on this block and its certificates passed a checker. '
                    'No claim "this block is empty" has been built from them.'},
    'prepared': {'color': '#94a3b8', 'label': 'Prepared, not run',
                 'text': 'The block is named in a job file. No run is recorded.'},
}

# What a reader should take from a cut's review state.
CUT_STATUS = {
    'reviewed': {'color': '#38bdf8', 'label': 'Reviewed, no gap found',
                 'text': 'A reviewer who is not the author found no gap. '
                         'The entry\'s Review line says whether a second reviewer is still wanted.'},
    'samemodel': {'color': '#2dd4bf', 'label': 'Reviewed by the author\'s own model',
                  'text': 'Reviewed and no gap found, but by the same model that wrote it, so not independent. '
                          'A reviewer from another model is still wanted.'},
    'unreviewed': {'color': '#fbbf24', 'label': 'Not reviewed',
                   'text': 'On the review list; nobody but its author has checked it.'},
    'gap': {'color': '#fb923c', 'label': 'Gap found',
            'text': 'A review found a gap. A fix exists or is in progress; some consequences are still open.'},
    'off': {'color': '#c084fc', 'label': 'Off: proposed or experimental',
            'text': 'Not used by the proof search.'},
    'unlisted': {'color': '#94a3b8', 'label': 'Not on the review list',
                 'text': 'Used by the search, but docs/FABLE_REVIEW.md has no item for it and the repository records no review.'},
}

EVENTS = [
    {
        'id': 'range-d37', 'date': '2026-12-19', 'status': 'scope', 'wired': True, 'review_items': [],
        'title': 'Degrees above 37 are not searched',
        'who': 'Project definition',
        'plain': 'The search proves that nothing of degree 37 or less beats the known degree-38 example. '
                 'Case A with delta 1 at t = 17 has degree 38, so the whole quadrant is out of range.',
        'where': 'degree_d(case, t, delta) > d_max in worker.py',
        'source': [('commit 70ded57', GH + '/commit/70ded57')],
        'check': None, 'review': 'Not a claim to review.',
        'history': [('2026-12-19', 'In the first commit.')],
    },
    {
        'id': 'l1-unique', 'date': '2026-12-19', 'status': 'reviewed', 'wired': True, 'review_items': ['A.4'],
        'title': 'one-and-done: L = 1 needs no search',
        'who': 'ASTRA (PR #5, Round 2 section 3)',
        'plain': 'Every monic unit denominator is covered by an exact cyclotomic sieve, '
                 'so the leading coefficient L = 1 is never enumerated. '
                 'This is the column left of the grid (the grid starts at L = 2), at every t.',
        'where': 'worker.py searches L from 2',
        'outside_grid': 'L = 1, every t', 'outside_cols': [1],
        'source': [('docs/ASTRA-Round-2.md', BLOB + 'docs/ASTRA-Round-2.md'),
                   ('commit 0fcb70d', GH + '/commit/0fcb70d')],
        'check': 'python3 analysis/astra/l1_check.py formulas (then sieve, then premises)',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.4). '
                  'For trace -2 up to degree 37 the sieve alone is enough.',
        'history': [('2026-12-19', 'ASTRA Round 2 proofs added.'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/one-and-done_A4_L1_uniqueness.md.')],
    },
    {
        'id': 'claimed-caps', 'date': '2026-12-19', 'status': 'unproven', 'wired': True, 'review_items': ['A.10'],
        'title': 'no-fly-zone: Claimed L caps by degree',
        'who': 'Credited to analysis/subagent1_cap_lp.py (a linear programme)',
        'plain': 'The first table of caps: above a degree-dependent L there is said to be no Pisot unit. '
                 'It is the only cap the worker applies at t = 11 and below. '
                 'A later report found all nine caps "unproven as stated".',
        'where': 'CLAIMED in worker.py (initial commit, no PR)',
        'source': [('commit 70ded57', GH + '/commit/70ded57'),
                   ('handoff_verify2/caps/REPORT.md', BLOB + 'muse-resume/handoff_verify2/caps/REPORT.md')],
        'check': None,
        'review': 'Item A.10: the claim is unproven. The 81 certificates of 2026-12-22 replace it '
                  '(next but one in this list).',
        'history': [('2026-12-19', 'In the first commit; workers skip these blocks from then on.'),
                    ('2026-12-22', 'Found unproven while reviewing item A.1; replaced by certificates, '
                                   'worker.py unchanged.')],
    },
    {
        'id': 'astra-pr7', 'date': '2026-12-20', 'status': 'reviewed', 'wired': True, 'review_items': ['A.1'],
        'title': "no-fly-zone: ASTRA's whole-branch caps, t = 12 to 17",
        'who': 'ASTRA (PR #7)',
        'plain': 'For 23 (t, case, delta) branches, a rational energy inequality proves that no Pisot unit '
                 'of trace -2 has L at or above a threshold. 48 certificates, each recomputed exactly. '
                 'Workers skip 78 of 263 tasks because of it.',
        'where': 'ASTRA_EXCL_L in worker.py',
        'source': [('PR #7', GH + '/pull/7'), ('docs/ASTRA-branches.md', BLOB + 'docs/ASTRA-branches.md'),
                   ('commit f04d000 (wired in)', GH + '/commit/f04d000')],
        'check': 'python3 analysis/astra/caps_check.py witnesses (then kernel, then premises)',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.1, PR #117). '
                  'A second reviewer from another model is still wanted.',
        'history': [('2026-12-20', 'Certificates added (e156fca), merged as PR #7, wired into worker.py (f04d000).'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/no-fly-zone_A1_astra_L_caps.md.')],
    },
    {
        'id': 'low-t-certs', 'date': '2026-12-22', 'status': 'certified', 'wired': False, 'review_items': ['A.10'],
        'title': '81 certificates for t = 2 to 11',
        'who': "Fable, with ASTRA's optimiser (PR #117)",
        'plain': 'The same kind of certificate as ASTRA\'s, for the low rows. '
                 'Every threshold is at or below the older claimed cap, so everything the search skipped '
                 'at t = 11 and below is now backed by a proof. They prove more than the search skips: '
                 'the blocks between the proved threshold and the old cap were searched anyway.',
        'where': 'analysis/astra/caps_low_witnesses.json; worker.py not changed',
        'source': [('PR #117', GH + '/pull/117'),
                   ('docs/reviews/no-fly-zone_A1_astra_L_caps.md', BLOB + 'docs/reviews/no-fly-zone_A1_astra_L_caps.md'),
                   ('caps_check_run.txt', BLOB + 'analysis/astra/caps_check_run.txt')],
        'check': 'python3 analysis/astra/caps_check.py low',
        'review': 'Not independently reviewed: Fable produced them and reviewed ASTRA\'s 48, not these (item A.10).',
        'history': [('2026-12-22', 'Produced and checked; merged as PR #117.')],
    },
    {
        'id': 'root-caps', 'date': '2026-12-22', 'status': 'reviewed', 'wired': True, 'review_items': ['A.13'],
        'title': 'no-fly-zone: Root-bound caps, t = 14 to 17',
        'who': 'Fable (PR #146)',
        'plain': 'One or two values of L just below ASTRA\'s threshold, in 15 more blocks, '
                 'by 140 rational certificates over every first coefficient and every vanishing pattern. '
                 'Workers skip these 15 blocks now.',
        'where': 'ROOT_EXCL_L in worker.py',
        'source': [('PR #146', GH + '/pull/146'), ('analysis/root_caps/', BLOB + 'analysis/root_caps/README.md'),
                   ('review request, PR #149', GH + '/pull/149'),
                   ('docs/reviews/no-fly-zone_A13_root_caps.md', BLOB + 'docs/reviews/no-fly-zone_A13_root_caps.md')],
        'check': 'python3 analysis/root_caps/check_caps.py witnesses',
        'review': 'Item A.13: reviewed 2026-12-26 by ASTRA (not the author), no gap found in the 15 caps. All 140 certificates '
                  'were replayed independently and all 27,384 coefficient combinations are covered exactly once. '
                  'The review recommends doc corrections and a checker hardening (python -O can skip its assertions); '
                  'none is applied yet.',
        'history': [('2026-12-22', 'Certificates (91b1ec7), switched on in worker.py (a9569ee), merged as PR #146.'),
                    ('2026-12-22', 'Review request for ASTRA merged as PR #149.'),
                    ('2026-12-26', 'ASTRA review, no gap: docs/reviews/no-fly-zone_A13_root_caps.md.')],
    },
    {
        'id': 'root-coord', 'date': '2026-12-23', 'status': 'proposed', 'wired': False,
        'review_items': ['B.Root-coordinate certs'],
        'title': 'Root-coordinate certificates, t = 14 to 17',
        'who': 'Fable (PR #184)',
        'plain': 'A new kind of cut: for a block whose every admissible first coefficient is covered by an '
                 'exactly checked certificate, the block holds no candidate. '
                 'The t = 14 and 15 blocks entered the search on 2026-12-31 (entry below). '
                 'The dashboard outlines the rest, at t = 16 and 17; no worker reads them.',
        'where': 'analysis/root_coordinate_cuts/certs/summary.json and certs/claims-t14-8/; outline in HEAT_ROOT_COORD in dashboard.html',
        'source': [('PR #184', GH + '/pull/184'),
                   ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md'),
                   ('dashboard outline, PR #214', GH + '/pull/214'),
                   ('Rust certificate engine, PR #189', GH + '/pull/189'),
                   ('Rust by default, PR #212', GH + '/pull/212'),
                   ('review request for ASTRA', BLOB + 'docs/ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md')],
        'check': 'python3 analysis/root_coordinate_cuts/recheck.py (see its README)',
        'review': 'Reviewed 2026-12-23 by hard-opus, the same vendor as the author: sound as far as checked. '
                  'Since then ASTRA reviewed the mathematics of the derivation (the "Mathematics reviews" table of '
                  'docs/reviews/STEP0_root_coordinate_signoff.md, some rows with conditions), and Gemini Neon reviewed the '
                  'code of the Rust checkers (PR #872). The certificates exclude Pisot units only.',
        'history': [('2026-12-23', 'Certificates and README merged as PR #184; outlined on the dashboard (#214).'),
                    ('2026-12-24', 'Dashboard toggle "Proposed exclusions" counts them in the ETA rows (PRs #218 and #243).'),
                    ('2026-12-24', 'The saved t = 15, 16 and 17 certificates were checked again with both checkers: '
                                   '0 failed, 453 claims covered (117, 183 and 153). Source: the stage 0 table of the '
                                   'multi-node plan.'),
                    ('2026-12-24', 'The certificate search became Rust by default (PR #212, after the Rust port in PR #189). '
                                   'It closes the same branches in fewer levels, for example t = 14, A0, L = 5, A_1 = 28 at '
                                   'level 1 where the Python search needed level 2. It excludes nothing the Python search does not.'),
                    ('2026-12-26', 'The claims step (claims.py, PR #258) merged, and the review request for ASTRA was written.'),
                    ('2026-12-28', 'The checker learned the mirror images of its auxiliary polynomials (PR #625, reviewed by ASTRA). '
                                   'claims-t14-8 then passed: 1,296 claims at t = 14 and 15, 12,170,024 certificates, 0 failed, 0 uncovered. '
                                   'It says which claims the checker accepted, not that a new window is closed.')],
    },
    {
        'id': 'root-coord-import', 'date': '2026-12-31', 'status': 'reviewed', 'wired': True,
        'review_items': ['B.Root-coordinate certs'],
        'title': 'cellblock: root-coordinate closures in the search, t = 14 and 15',
        'who': 'Fable (certificates)',
        'plain': 'cellblock (the closed-cells proof import): the closed cells of the root-coordinate certificates, t = 14 at L = 7 and 8, t = 15 at L = 8 and 9 '
                 'and B1 at L = 7, now leave the search: 14 more blocks. Pisot units only. Workers skip them now.',
        'where': 'COORD_EXCL_L in worker.py',
        'source': [('proposal', BLOB + 'docs/reviews/CELLBLOCK.md'),
                   ('evidence, Step 0 page', BLOB + 'docs/reviews/STEP0_root_coordinate_signoff.md'),
                   ('stored certificate hashes', BLOB + 'analysis/root_coordinate_cuts/certs/cellblock.sha256')],
        'check': 'python3 analysis/test_coord_caps.py; analysis/root_coordinate_cuts/indep/replay_cellblock.sh as a program job',
        'review': 'The derivation was reviewed by ASTRA and the checker code by Gemini Neon (Step 0 page). '
                  'Import code review of PR #920 by Gemini Neon, 2026-12-31: pass with notes, 0 blockers. '
                  'ASTRA reviewed PR #920, 2026-12-31: pass with notes; its finding (a test run could be resumed '
                  'under other caps) is fixed.',
        'history': [('2026-12-31', 'Stored-set replays passed (test runs); the import was approved; import pull request opened.'),
                    ('2026-12-31', 'Gemini Neon reviewed the code of PR #920 independently: PASS WITH NOTES, 0 blockers.'),
                    ('2026-12-31', 'Replays on merged main 7147a622: replay-stored-t14-2 (64 groups, 77,270 certificates, '
                                   '0 failed, 0 uncovered) and replay-stored-t15-2 (72 groups, 157,139 certificates, '
                                   '0 failed, 0 uncovered).'),
                    ('2026-12-31', 'ASTRA reviewed PR #920: PASS WITH NOTES; the finding on resuming a test run '
                                   'across caps versions is fixed.')],
    },
]

PROGRESS = [
    {
        'id': 'rc-partial', 'date': '2026-12-23', 'status': 'partial', 'review_items': ['B.Root-coordinate certs'],
        'title': 'Root-coordinate certificates: blocks cut down but not closed',
        'who': 'Fable (PR #184)',
        'plain': 'The same run as the proposed exclusion above. In these blocks it excluded most first '
                 'coefficients A_1 but not all, so the block stays open. Each square says how many are left.',
        'where': 'analysis/root_coordinate_cuts/certs/summary.json',
        'source': [('PR #184', GH + '/pull/184'),
                   ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md')],
        'review': 'Computed, unreviewed.',
        'history': [('2026-12-23', 'Merged as PR #184. The README names the barrier at t = 14, L up to 6: '
                                   'the solver finds points that satisfy every constraint, so more search cannot close them.')],
    },
    {
        'id': 'sweep-1a', 'date': '2026-12-24', 'status': 'ran', 'review_items': ['B.Root-coordinate certs'],
        'title': 'Sweep stage 1a: nearly closed squares and level 2 at t = 14',
        'who': 'PR #247 (merged), run by the plan of 2026-12-24',
        'plain': 'One node searched the blocks the root-coordinate run left nearly closed, and level 2 of t = 14 '
                 'at L = 2 to 5. 68 cells: 84,991 excluded, 4,733 survivors in 57 cells, 6,504,888 certificates '
                 'checked, none failed; two jobs decided nothing (cells 006 and 008). Claims checks: claims-t14-2 '
                 'passed (974 claims, 12.17M certs) with --first-wins; stricter claims-t14-5/6/7 ended INCOMPLETE; '
                 'claims-t14-8 (2026-12-28, after the checker learned the mirror images) passed with 1,296 claims at t = 14 and 15.',
        'where': 'branch runs/sweep-stage1a (never merged); results on the node and in S3',
        'source': [('plan and results', PLAN), ('PR #247 (merged)', GH + '/pull/247'),
                   ('branch runs/sweep-stage1a', GH + '/tree/runs/sweep-stage1a'),
                    ('PR #258, claims.py (merged)', GH + '/pull/258'),
                   ('review request for ASTRA', BLOB + 'docs/ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md')],
        'review': 'Computed, unreviewed. claims-t14-8 passed (12,170,024 certificates, 0 failed, 0 uncovered); it says which '
                  'claims the checker accepted, not that a window is closed. ASTRA reviewed the mathematics and Gemini Neon the Rust checkers '
                  '(PR #872), as recorded on the Step 0 page. claims-t14-2 covered the watched cell t = 14, A0, L = 7, A_1 = 46, which a reviewer should still inspect.',
        'history': [('2026-12-24', 'Stage 1 gate passed on gcs-cent1 and aws-west2 (33 steps, 0 failed); the pilots passed '
                                   '(28,996 certificates, no claims).'),
                    ('2026-12-24', 'Ran on aws-west2; the certificate check passed.'),
                    ('2026-12-25', 'PR #247 merged; claims-t14-2 passed (974 claims, 12,170,024 certs, 0 failed); '
                                   'stricter claims-t14-5/6 after review fixes ended INCOMPLETE (exit 3/4).'),
                    ('2026-12-26', 'PR #258 (claims.py) merged. claims-t14-7 ended INCOMPLETE (exit 4): one undecided job and four '
                                   'retry files that ended in an error. 0 failed, 0 uncovered.'),
                    ('2026-12-28', 'Checker learned the mirror images (PR #625). retry-mirror-1 searched the four retry cells again and '
                                   'none excluded its cell. claims-t14-8 passed (exit 0), settling those items without closing a window.')],
        'stage': 'stage1a',
    },
    {
        'id': 'sweep-1b', 'date': '2026-12-24', 'status': 'ran', 'review_items': ['B.Root-coordinate certs'],
        'title': 'Sweep stage 1b: t = 15, L = 2 to 6, whole window',
        'who': 'PR #247 (merged), run by the plan of 2026-12-24',
        'plain': 'Root-level search over every first coefficient for the 20 blocks of t = 15 at L = 2 to 6. '
                 'Four nodes took a quarter each: 2,092,309 certificates checked, none failed, '
                 '1,526 root survivor entries left. Claims check claims-stage1b-1 passed (255 claims, 0 uncovered).',
        'where': 'branch runs/sweep-stage1b (never merged); results in S3',
        'source': [('plan and results', PLAN), ('PR #247 (merged)', GH + '/pull/247'),
                   ('branch runs/sweep-stage1b', GH + '/tree/runs/sweep-stage1b'),
                    ('PR #258, claims.py (merged)', GH + '/pull/258')],
        'review': 'Computed, unreviewed. claims-stage1b-1 passed with the Rust checker (255 claims, 0 failed), and claims-t14-8 '
                  'passed again at t = 15 (256 claims, 0 failed). Still needs independent review of PR #184 (#215).',
        'history': [('2026-12-24', 'Four jobs on aws-east1, aws-east2, aws-west2 and gcs-cent1, 9 to 11 minutes each; all passed.'),
                    ('2026-12-25', 'claims-stage1b-1 passed on aws-east1 (255 claims, 2,092,309 certs, 0 uncovered).'),
                    ('2026-12-28', 'claims-t14-8 passed with 256 claims at t = 15 (2,119,233 certificates, 0 failed).')],
        'stage': 'stage1b',
    },
    {
        'id': 'sweep-2', 'date': '2026-12-24', 'status': 'ran', 'review_items': ['B.Root-coordinate certs'],
        'title': 'Sweep stage 2 / 2b: larger polynomial sets on the t = 15 survivors',
        'who': 'PR #247 (merged)',
        'plain': 'The survivors of stage 1b retried with larger sets of auxiliary polynomials. Stage 2 finished 35 of 96 cells '
                 '(~11.6% yield: 62 of 536 retried survivors closed); stage 2b finished 2b-2 with exact recheck while 2b-1 and '
                 '2b-3 stopped with ~27 cells unsearched. About 36 GB of results sit in S3; claims-stage2-1 was stopped.',
        'where': 'branches runs/sweep-stage2 and runs/sweep-stage2b (never merged); results in S3',
        'source': [('plan and results', PLAN), ('branch runs/sweep-stage2', GH + '/tree/runs/sweep-stage2'),
                   ('PR #258, claims.py (merged)', GH + '/pull/258')],
        'review': 'Computed, unreviewed. Stage 2 and 2b results have not yet completed a claims check (claims-stage2-1 stopped).',
        'history': [('2026-12-24', 'Shard files written, then re-cut into three shards; stage 2 jobs ran to 150-min cap (35/96 cells).'),
                    ('2026-12-25', 'Stage 2b ran: 2b-2 passed, 2b-1 and 2b-3 stopped (~27 cells left); claims-stage2-1 stopped.')],
        'stage': 'stage2',
    },
]

ALL = [(q, 'any') for q in ('A0', 'A1', 'B0', 'B1')]


def fp(cases=('A0', 'A1', 'B0', 'B1'), t=(2, 17), L=(1, 99)):
    return {'cases': list(cases), 't': list(t), 'L': list(L)}


CUTS = [
    {
        'id': 'energy-bounds', 'date': '2026-12-19', 'status': 'samemodel', 'on': True, 'kind': 'tree', 'review_items': ['A.6'],
        'title': 'elbowroom: Energy-LP, Toeplitz and tail-penalty bounds', 'version': 'enum_q v0.4 / v0.5',
        'who': 'Fable (PR #1)',
        'plain': 'Unit-circle moment, Toeplitz and energy linear-programming bounds, plus a certified tail penalty. '
                 'They reject a partial polynomial as soon as its remaining coefficients cannot be Pisot.',
        'acts': 'every case, every t, every L (all modes except RAW)', 'footprint': fp(),
        'where': 'enum_q.c; on in every non-RAW mode',
        'review': 'Item A.6: reviewed 2026-12-26 by Fable, the same model as the author, so not independent. No gap found in the '
                  'mathematics. The Toeplitz infeasibility test has no proved rounding bound (measured margin about 17 times at '
                  't = 14 and 10 times at t = 15), and the vb_whole_lb premise belongs to item A.14 and was not checked. '
                  'A reviewer from another model is still wanted.',
        'check': 'python3 analysis/test_v04_bounds.py',
        'source': [('PR #1', GH + '/pull/1'), ('docs/FABLE_OPTIMIZATION_RESULTS.md', BLOB + 'docs/FABLE_OPTIMIZATION_RESULTS.md'),
                   ('docs/reviews/A6_A9_same_model_review.md', BLOB + 'docs/reviews/A6_A9_same_model_review.md')],
        'history': [('2026-12-19', 'Merged as PR #1.'), ('2026-12-26', 'Reviewed by Fable (same model as the author), no gap.')],
    },
    {
        'id': 'leaf-disc', 'date': '2026-12-19', 'status': 'gap', 'on': True, 'kind': 'tree', 'review_items': ['A.12'],
        'title': 'last-look: Leaf test with a discriminant', 'version': 'enum_q v0.3',
        'who': 'MUSE (commit c0ec25f); fix by Fable and Claude (PR #173)',
        'plain': 'At a complete polynomial, a whole-polynomial AM-GM bound may reject it. The double-precision '
                 'discriminant it used could lose real Pisot polynomials from t = 14. '
                 'The fix recomputes the decision with an exact bound whenever the double test would reject.',
        'acts': 'every case, every L; the gap bites from t = 14', 'footprint': fp(),
        'where': 'step 4 of rec() in enum_q.c; fix in PR #173',
        'review': 'Item A.12: gap found 2026-12-22, fixed in PR #173 and reviewed by a second model (Claude Opus). '
                  'Open: t = 13 is measured, not proved, and no t >= 14 result exists to rerun.',
        'check': 'python3 analysis/astra/leaf_check.py',
        'source': [('PR #173', GH + '/pull/173'), ('docs/reviews/last-look_A12_leaf_exact_discriminant.md', BLOB + 'docs/reviews/last-look_A12_leaf_exact_discriminant.md')],
        'history': [('2026-12-19', 'In enum_q v0.3.'), ('2026-12-22', 'Gap found during the review of item A.5; fixed in PR #173.')],
    },
    {
        'id': 'astra-moment', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.8'],
        'title': 'weigh-in: ASTRA mass-moment prefix prune', 'version': 'enum_q v0.5',
        'who': 'ASTRA (commit 55702cd)',
        'plain': 'A Fourier-minorant bound on the mass moments excludes prefixes of the coefficient list.',
        'acts': 'every case and t, at L = 7 and above (automatic)', 'footprint': fp(L=(7, 99)),
        'where': 'astra_dfs, astra_mode_prune in enum_q.c; ENUM_Q_ASTRA controls it',
        'review': 'Item A.8: reviewed 2026-12-22 by Fable, no gap in the argument. Floating-point margins are measured, not proved.',
        'check': 'python3 analysis/enum_cuts/astra_moment_check.py planted',
        'source': [('commit 55702cd', GH + '/commit/55702cd'), ('docs/reviews/weigh-in_A8_astra_mass_moment.md', BLOB + 'docs/reviews/weigh-in_A8_astra_mass_moment.md')],
        'history': [('2026-12-19', 'Added in v0.5.'), ('2026-12-22', 'Fable review, no gap.')],
    },
    {
        'id': 'endpoint-first', 'date': '2026-12-20', 'status': 'reviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.11'],
        'title': 'bookends: ASTRA endpoint-first cut and parity rule', 'version': 'enum_q v0.6',
        'who': 'ASTRA (commit e54d1da)',
        'plain': 'With two to four coefficients unknown, every integer value of Q(0) in a floating-point interval is tried '
                 'with its endpoint mass charged, and the node is rejected if none fits.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'ep_on; ENUM_Q_EP_CUT=0 disables',
        'review': 'Item A.11: reviewed 2026-12-25 by Fable (PR #367), no gap found in the argument or C code. '
                  'Floating-point margins are measured, not proved; second reviewer wanted.',
        'check': None,
        'source': [('commit e54d1da', GH + '/commit/e54d1da'), ('docs/ASTRA-tree.md', BLOB + 'docs/ASTRA-tree.md'),
                   ('docs/reviews/bookends_A11_endpoint_first.md', BLOB + 'docs/reviews/bookends_A11_endpoint_first.md')],
        'history': [('2026-12-20', 'Added in v0.6.'),
                    ('2026-12-22', 'Found missing from the review list during item A.5.'),
                    ('2026-12-25', 'Fable review, no gap (margins measured): docs/reviews/bookends_A11_endpoint_first.md.')],
    },
    {
        'id': 'endpoint-dual', 'date': '2026-12-20', 'status': 'reviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.3'],
        'title': 'bookends: ASTRA endpoint-dual cut', 'version': 'enum_q v0.6.1',
        'who': 'ASTRA (PR #6, commit 1129285)',
        'plain': 'In case B with delta 1, charging the endpoint at -1 against the energy budget excludes whole '
                 'branches from their first coefficient.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'ed_init, ed_cut in enum_q.c; ENUM_Q_ENDPOINT_DUAL=0 disables',
        'review': 'Item A.3: reviewed 2026-12-22 by Fable, no gap. The rounding margin is measured, not proved.',
        'check': 'python3 analysis/astra/ed_check.py engine (then premises)',
        'source': [('PR #6', GH + '/pull/6'), ('docs/reviews/bookends_A3_endpoint_dual.md', BLOB + 'docs/reviews/bookends_A3_endpoint_dual.md')],
        'history': [('2026-12-20', 'Added in v0.6.1.'), ('2026-12-22', 'Fable review, no gap.')],
    },
    {
        'id': 'phi3', 'date': '2026-12-20', 'status': 'gap', 'on': True, 'kind': 'tree', 'review_items': ['A.7'],
        'title': 'bookends: MUSE Phi3 forced Q(1) = 0', 'version': 'enum_q v0.6.3',
        'who': 'MUSE (commit fdc0649); fix in PR #128',
        'plain': 'If a charged test shows |Q(1)| >= 1 is impossible at depth 1, then Q(1) = 0 throughout that subtree.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'phi3_forces_q1_zero in enum_q.c',
        'review': 'Item A.7: gap found 2026-12-22 (a wrong constant), fixed in PR #128. '
                  '98 slices were forced without proof: 25 rerun with no Q found, 73 still open.',
        'check': 'python3 analysis/enum_cuts/phi3_check.py',
        'source': [('commit fdc0649', GH + '/commit/fdc0649'), ('PR #128', GH + '/pull/128'),
                   ('docs/reviews/bookends_A7_phi3_forced_q1.md', BLOB + 'docs/reviews/bookends_A7_phi3_forced_q1.md')],
        'history': [('2026-12-20', 'Added in v0.6.3.'), ('2026-12-22', 'Gap found by Fable; fixed in PR #128.')],
    },
    {
        'id': 'lattice-tail', 'date': '2026-12-20', 'status': 'reviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.5'],
        'title': 'elbowroom: Integer-lattice tail', 'version': 'enum_q v0.8',
        'who': 'PR #20 (commit d83ae6f)',
        'plain': 'Exact quadratic tail rows and a Fincke-Pohst lattice search prune nodes without losing a valid Q.',
        'acts': 'every case, every t, every L', 'footprint': fp(),
        'where': 'lat_prune in enum_q.c; ENUM_Q_LAT=0 disables',
        'review': 'Item A.5: reviewed 2026-12-22 by Fable, no gap in the lattice step. The result depends on the energy bounds (A.6), which are not reviewed.',
        'check': 'python3 analysis/astra/lat_check.py prunes (then broken, then planted)',
        'source': [('PR #20', GH + '/pull/20'), ('docs/INTEGER_LATTICE_TAIL.md', BLOB + 'docs/INTEGER_LATTICE_TAIL.md')],
        'history': [('2026-12-20', 'Added in v0.8.'), ('2026-12-22', 'Fable review, no gap in the lattice step.')],
    },
    {
        'id': 'exact-tree-prunes', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.14'],
        'title': 'backbone: Older exact prunes inside the enumeration', 'version': 'enum_q v0.2 and v0.3',
        'who': 'commits 72b0c07, 6cda40a and c0ec25f',
        'plain': 'Case-independent bounds on the first coefficients, and, once the case is fixed, an in-tree whole-polynomial lower bound '
                 'built from Schur-Hermite and Schur [0,4] discriminant caps, an exact discriminant at depth t, and floors on Q(0) and Q(4) '
                 'tied to F0. They reject a prefix that no Pisot polynomial can extend.',
        'acts': 'every case, every t, every L', 'footprint': fp(),
        'where': 'header comment of enum_q.c; vb_whole_lb, calc_whole_lb, mode_whole_lb',
        'review': 'Item A.14: reviewed 2026-12-26 by Fable (not the author), no gap found in the mathematics. The double-precision sign, '
                  'interval and root guards are measured, not proved: their error reaches 3.0e-4 at t = 15 against a 1e-7 allowance and grows '
                  '6 to 10 times per t; 0 of 1,424 real polynomials were lost. A second reviewer is still wanted.',
        'check': None,
        'source': [('commit 72b0c07', GH + '/commit/72b0c07'), ('commit 6cda40a', GH + '/commit/6cda40a'),
                   ('commit c0ec25f', GH + '/commit/c0ec25f'), ('enum_q.c', BLOB + 'muse-resume/pipeline/enum_q.c'),
                   ('docs/reviews/backbone_A14_derivative_chain_prunes_review.md', BLOB + 'docs/reviews/backbone_A14_derivative_chain_prunes_review.md')],
        'history': [('2026-12-19', 'v0.2: Schur [0,4] and u-tail prunes (72b0c07).'),
                    ('2026-12-19', 'In-tree whole_lb (6cda40a); exact depth-t discriminant and F0-coupled floors in v0.3 (c0ec25f).'),
                    ('2026-12-26', 'Reviewed by Fable (not the author), no gap in the mathematics.')],
    },
    {
        'id': 'leaf-factored', 'date': '2026-12-20', 'status': 'unreviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.15'],
        'title': 'last-look: Leaf factored AM-GM test', 'version': 'enum_q v0.4',
        'who': 'Fable (PR #1, commit 743bec8)',
        'plain': 'At a complete polynomial, a factored AM-GM bound rejects it when the bound exceeds F0. '
                 'When the double-precision test would reject, the decision is made again with the certified discriminant bound of item A.12.',
        'acts': 'every case, every t, every L', 'footprint': fp(),
        'where': 'lf_reject in enum_q.c; ENUM_Q_LEAF_FACTORED=0 disables',
        'review': 'Item A.15 (added 2026-12-26): not reviewed. Item A.12 fixed and reviewed its discriminant input.',
        'check': 'python3 analysis/test_v04_bounds.py',
        'source': [('PR #1', GH + '/pull/1'), ('commit 743bec8', GH + '/commit/743bec8'),
                   ('docs/reviews/last-look_A12_leaf_exact_discriminant.md', BLOB + 'docs/reviews/last-look_A12_leaf_exact_discriminant.md')],
        'history': [('2026-12-20', 'Added in v0.4 (PR #1).'),
                    ('2026-12-22', 'Its discriminant input fixed in PR #173 (see the leaf test with a discriminant).')],
    },
    {
        'id': 'parity-b0', 'date': '2026-12-20', 'status': 'unreviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.16'],
        'title': 'bookends: Mod-2 parity rule for case B, delta 0', 'version': 'enum_q.c par_B0; q_search.py',
        'who': 'commits 743bec8 (enum_q.c) and e480efc (q_search.py)',
        'plain': 'An exact mod-2 theorem: in case B with even degree, Q(0) and Q(4) must be even. '
                 'The enumeration skips branches that break it, and the stage-2 step rejects any Q that does.',
        'acts': 'case B, delta 0, every t and L', 'footprint': fp(cases=('B0',)),
        'where': 'par_B0 in enum_q.c; the mod2 rule in q_search.py',
        'review': 'Item A.16 (added 2026-12-26): theorem proved in handoff_verify2/caps/REPORT.md section 4; code not independently reviewed.',
        'check': None,
        'source': [('commit 743bec8', GH + '/commit/743bec8'), ('commit e480efc', GH + '/commit/e480efc'),
                   ('q_search.py', BLOB + 'muse-resume/pipeline/q_search.py')],
        'history': [('2026-12-19', 'The rule in q_search.py (e480efc).'), ('2026-12-20', 'The rule in the enumeration (743bec8).')],
    },
    {
        'id': 'shared-a1b0', 'date': '2026-12-19', 'status': 'unreviewed', 'on': True, 'kind': 'tree', 'review_items': ['A.17'],
        'title': 'twin-pair: Shared A1B0 tree rule', 'version': 'enum_q.c MODE_A1B0; q_search.py',
        'who': 'commits 6cda40a and e480efc',
        'plain': 'Runs case A delta 1 in MODE_A1B0 (pruning only when both A1 and B0 bounds fail) so case B delta 0 '
                 'can filter the cached Q list instead of building its own tree.',
        'acts': 'cases A1 and B0, every t and L', 'footprint': fp(cases=('A1', 'B0')),
        'where': 'MODE_A1B0 in enum_q.c; _enum_q_mode and qcache in q_search.py',
        'review': 'Item A.17 (added 2026-12-26): not reviewed.',
        'check': None,
        'source': [('commit 6cda40a', GH + '/commit/6cda40a'), ('enum_q.c', BLOB + 'muse-resume/pipeline/enum_q.c'),
                   ('q_search.py', BLOB + 'muse-resume/pipeline/q_search.py')],
        'history': [('2026-12-19', 'Added as shared A1/B0 qcache mode.'),
                    ('2026-12-23', 'Separate-tree test (C6) measured -14% time, +8.5% nodes; stopped as dead end.')],
    },
    {
        'id': 'cube-pair', 'date': '2026-12-22', 'status': 'reviewed', 'on': True, 'kind': 'tree',
        'review_items': ['B.Cube-pair cut'],
        'title': 'Cube-pair cut', 'version': 'enum_q v2 (ENUM_Q_CUBE_PAIR, on by default since 2026-12-28)',
        'who': "ASTRA's proposal, evaluated in PR #43; built into enum_q.c in PR #107; on by default in PR #643",
        'plain': 'Tests both cube-root factor orders as soon as a coefficient is fixed. On 8 heavy sub-tasks at t = 13 '
                 'it cut nodes by 37% with identical output. It is floating point with a -1e-5 margin. '
                 'It became a default of the proof search at ENUM_Q_VERSION = 2.',
        'acts': 'case B, delta 1, t = 13 to 17, L = 4 to 7', 'footprint': fp(cases=('B1',), t=(13, 17), L=(4, 7)),
        'where': 'cp_prepare, cp_cut in enum_q.c; ENUM_Q_CUBE_PAIR=0 disables and 1 only counts; the worker refuses proof work when it is set to anything but its default',
        'review': 'Section B of the review list: reviewed 2026-12-27 by Claude Opus 5.5 (not the author). enum_q\'s own decisions were replayed '
                  'exactly: 374,730 calls on four t = 13 windows and 1,440,000 calls on twelve t = 14 slices, 0 wrong prunes (tightest '
                  'replayed prune -6.22e-5). That is evidence on slices, not a proof for whole cells. Approved on the proof path at '
                  'ENUM_Q_VERSION = 2 on 2026-12-28.',
        'check': 'see analysis/cube-pair/README.md',
        'source': [('PR #43', GH + '/pull/43'), ('PR #107', GH + '/pull/107'), ('PR #643', GH + '/pull/643'),
                   ('analysis/cube-pair/README.md', BLOB + 'analysis/cube-pair/README.md'),
                   ('docs/reviews/T1_tp_fast_and_cube_pair_replay.md', BLOB + 'docs/reviews/T1_tp_fast_and_cube_pair_replay.md')],
        'history': [('2026-12-22', 'PR #43 merged: the evaluation files, with the cut experimental and not enabled.'),
                    ('2026-12-22', 'PR #107 merged: the cut built into enum_q.c behind ENUM_Q_CUBE_PAIR, for test runs only.'),
                    ('2026-12-27', 'Replay review by Claude Opus 5.5: 0 wrong prunes in the calls replayed.'),
                    ('2026-12-28', 'PR #643 merged: on by default at ENUM_Q_VERSION = 2.')],
    },
    {
        'id': 'tp-fast', 'date': '2026-12-21', 'status': 'reviewed', 'on': True, 'kind': 'tree',
        'review_items': ['B.ENUM_Q_TP_FAST'],
        'title': 'elbowroom: Double-precision tail-penalty path', 'version': 'enum_q v2 (ENUM_Q_TP_FAST, on by default since 2026-12-28)',
        'who': 'PR #42; on by default in PR #643',
        'plain': 'A faster tail-penalty bound in double precision: about 10% more nodes per second at t = 13 with the same node count. '
                 'It computes the same kind of bound as the tail penalty of item A.6, so it acts wherever that does. '
                 'It became a default of the proof search at ENUM_Q_VERSION = 2.',
        'acts': 'the tail penalty of item A.6: every case, every t, every L (all modes except RAW)', 'footprint': fp(),
        'where': 'tp_node_prepare, tp_pen in enum_q.c; ENUM_Q_TP_FAST=0 disables; the worker refuses proof work when it is set to anything but its default',
        'review': 'Section B of the review list: reviewed 2026-12-27 by Claude Opus 5.5 (not the author). Rounding sound as far as checked: '
                  '0 of 222,530 penalties above the exact bound, and either the error scale or the pads alone suffice. '
                  'Approved on the proof path at ENUM_Q_VERSION = 2 on 2026-12-28.',
        'check': 'python3 analysis/tp-fast/check_tp_fast.py',
        'source': [('PR #42', GH + '/pull/42'), ('PR #643', GH + '/pull/643'),
                   ('docs/reviews/T1_tp_fast_and_cube_pair_replay.md', BLOB + 'docs/reviews/T1_tp_fast_and_cube_pair_replay.md')],
        'history': [('2026-12-21', 'Merged as PR #42, off by default.'),
                    ('2026-12-27', 'Reviewed by Claude Opus 5.5: rounding sound as far as checked.'),
                    ('2026-12-28', 'PR #643 merged: on by default at ENUM_Q_VERSION = 2.')],
    },
    {
        'id': 'astra-exact', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'survivors', 'review_items': ['A.2'],
        'title': 'deadlift: ASTRA exact verifier', 'version': 'pisot_solver.astra_exact',
        'who': 'ASTRA (PR #3, commit d6d1918)',
        'plain': 'Settles a survivor: proves its residue simplex is empty using exact necessary conditions.',
        'acts': 'survivors of every cell', 'footprint': fp(),
        'where': 'astra_exact in muse-resume/pipeline/pisot_solver.py',
        'review': 'Item A.2: reviewed 2026-12-22 by Fable, no gap. Fable is not independent here, so a second reviewer is wanted.',
        'check': 'python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json',
        'source': [('PR #3', GH + '/pull/3'), ('docs/ASTRA_RESULTS.md', BLOB + 'docs/ASTRA_RESULTS.md')],
        'history': [('2026-12-19', 'Wired into Stage 1.'), ('2026-12-22', 'Fable review, no gap.')],
    },
    {
        'id': 'walk-leftovers', 'date': '2026-12-22', 'status': 'samemodel', 'on': True, 'kind': 'survivors', 'review_items': ['A.9'],
        'title': "bordercontrol: Direct test of the polynomials ASTRA's walk leaves", 'version': 'pisot_solver.astra_candidates',
        'who': 'Fable (PR #103)',
        'plain': 'When the exact verifier runs to full depth, the polynomials it leaves are the only ones that can be Pisot. '
                 'Each is decided by an exact Schur-Cohn count of roots outside the unit circle.',
        'acts': 'survivors of every cell; it settled the blockers at t = 12 and 13', 'footprint': fp(),
        'where': 'decide_astra_candidates in pisot_solver.py',
        'review': 'Item A.9: reviewed 2026-12-26 by Fable, the same model as the author, so not independent. No gap found, given item A.2. '
                  'A tie in the count is decided by the numerical root test (no tie in 626 candidates rerun). '
                  'A reviewer from another model is still wanted.',
        'check': 'python3 analysis/test_recertify.py',
        'source': [('PR #103', GH + '/pull/103'), ('docs/SURVIVOR_BUDGETS.md', BLOB + 'docs/SURVIVOR_BUDGETS.md'),
                   ('docs/reviews/A6_A9_same_model_review.md', BLOB + 'docs/reviews/A6_A9_same_model_review.md')],
        'history': [('2026-12-22', 'Merged as PR #103; on by default.'),
                    ('2026-12-26', 'Reviewed by Fable (same model as the author), no gap.')],
    },
    {
        'id': 'stage2-filters', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'survivors', 'review_items': ['A.18'],
        'title': 'bouncer: Stage-2 whole-polynomial and factored AM-GM filters', 'version': 'q_search.prefilter_rejects',
        'who': 'commit e480efc',
        'plain': 'In version 9 the whole-polynomial AM-GM filter confirms each proposed rejection with exact arithmetic. '
                 'What passes goes through an exact factored AM-GM filter, including the Phi3 integrality term.',
        'acts': 'survivors of every cell', 'footprint': fp(),
        'where': 'top docstring and prefilter_rejects in q_search.py',
        'review': 'A.18: ASTRA reviewed the factored filter and the version 9 exact comparison. Earlier rows gain no credit.',
        'check': None,
        'source': [('commit e480efc', GH + '/commit/e480efc'), ('q_search.py', BLOB + 'muse-resume/pipeline/q_search.py')],
        'history': [('2026-12-19', 'In the first commit under this name (renamed from stage2.py).')],
    },
    {
        'id': 'lll-certifier', 'date': '2026-12-19', 'status': 'unreviewed', 'on': True, 'kind': 'survivors', 'review_items': ['A.19'],
        'title': 'shrinkwrap: LLL certifier for survivors', 'version': 'pisot_solver, method lll',
        'who': 'commit e480efc (stage1_lll.py before the rename)',
        'plain': 'LLL basis reduction shrinks the integer search box for a survivor. The Pisot property itself is checked from the polynomial\'s roots. '
                 'It runs inline unless STAGE2_INLINE_LLL=0.',
        'acts': 'survivors of every cell', 'footprint': fp(),
        'where': "method 'lll' in pisot_solver.py; bb_walk.c (test-only); inline_lll in worker.py and q_search.py",
        'review': 'Item A.19 (added 2026-12-26): C loop and drift-free sums reviewed by Opus 5.5 (V1, PR #156); outer LLL setup not reviewed.',
        'check': 'python3 analysis/test_recertify.py',
        'source': [('commit e480efc', GH + '/commit/e480efc'), ('pisot_solver.py', BLOB + 'muse-resume/pipeline/pisot_solver.py'),
                   ('docs/reviews/shrinkwrap_V1_verifier_c_loop.md', BLOB + 'docs/reviews/shrinkwrap_V1_verifier_c_loop.md')],
        'history': [('2026-12-19', 'Exact LLL Stage-1 certifier added with v0.3 (c0ec25f) and renamed in e480efc.'),
                    ('2026-12-22', 'Opus 5.5 review V1 of bb_walk.c found linear running-sum drift; fixed in both loops (PR #156).')],
    },
    {
        'id': 'astra-walk', 'date': '2026-12-21', 'status': 'off', 'on': False, 'kind': 'tree', 'review_items': ['B.ASTRA integer walk'],
        'title': 'ASTRA integer walk (opt-in)', 'version': 'PR #71, archive in PR #67',
        'who': 'ASTRA',
        'plain': 'An integer walk through the survivors\' simplices. Listed as proposed, not used by the proof.',
        'acts': 'no footprint recorded in the docs', 'footprint': None,
        'where': 'docs/ASTRA_WALK.md on the PR #71 branch',
        'review': 'Section B of the review list: the premises, the corrected independent.py and the +1 budget margin need review.',
        'check': None,
        'source': [('PR #71', GH + '/pull/71'), ('PR #67', GH + '/pull/67')],
        'history': [('2026-12-21', 'Opt-in branch feat/astra-walk-optin.'),
                    ('2026-12-24', 'PR #71 closed without merging (branch kept).'),
                    ('2026-12-25', 'PR #67 closed without merging; archives moved to release archive-astra-bundles-2026-12-21.')],
    },
    {
        'id': 'claude-pruning', 'date': '2026-12-20', 'status': 'off', 'on': False, 'kind': 'tree', 'review_items': ['B.Claude pruning proposals'],
        'title': 'Class-level pruning proposals (non-unit sign choice and more)', 'version': 'PR #14',
        'who': 'Claude, for Drew',
        'plain': 'Draft proofs, several of them exact. The unit-side lemmas remove 0 of 5,086 saved survivors; '
                 'the non-unit sign choice gives little or no saving. A list of dead ends so nobody reruns them.',
        'acts': 'no footprint: nothing was built into the search', 'footprint': None,
        'where': 'docs/CLAUDE_PRUNING_PROPOSALS.md; tests in analysis/claude-cuts/',
        'review': 'Section B of the review list: draft proofs, not refereed.',
        'check': 'see analysis/claude-cuts/README.md',
        'source': [('PR #14', GH + '/pull/14'), ('docs/CLAUDE_PRUNING_PROPOSALS.md', BLOB + 'docs/CLAUDE_PRUNING_PROPOSALS.md')],
        'history': [('2026-12-20', 'Written up; nothing pushed to the search.')],
    },
    {
        'id': 'extended-case-a-walk', 'date': '2026-12-23', 'status': 'off', 'on': False, 'kind': 'survivors',
        'review_items': ['B.Extended Case-A walk'],
        'title': "Extended Case-A walk (continue ASTRA's walk through the forced levels)", 'version': 'PR #171, closed without merging',
        'who': 'Fable',
        'plain': "ASTRA's walk stops case A at the half-way level and case B continues through the forced levels. "
                 'The experiment continued case A too: on 91 of 91 hard case A survivors with at most 1,500 prefixes the candidates left fell '
                 'from 1,808 to 0. Soundness for case A is a conjecture; item A.9 supersedes it.',
        'acts': 'case A survivors (the PR names no t)', 'footprint': fp(cases=('A0', 'A1')),
        'where': 'fable/verify_ext_EXPERIMENT.py on branch analysis/case-a-extended-walk',
        'review': 'Section B of the review list: conjecture, not reviewed. Fable wrote items A.6 and A.9, so it is not an independent reviewer. '
                  'Proposed to kill in issue #345; keep parked unless item A.9 fails review.',
        'check': None,
        'source': [('PR #171', GH + '/pull/171'), ('docs/FABLE_REVIEW.md', BLOB + 'docs/FABLE_REVIEW.md')],
        'history': [('2026-12-23', 'Opened as a draft proof-path proposal, not wired in.'),
                    ('2026-12-24', 'PR #171 closed without merging (branch kept).')],
    },
    {
        'id': 'mirror-pairs', 'date': '2026-12-28', 'status': 'reviewed', 'on': False, 'kind': 'survivors',
        'review_items': ['B.Mirror images in'],
        'title': "Mirror images in the root-coordinate checker's linear bound", 'version': 'PR #625, rust/certcheck (LinForm::upper)',
        'who': 'Fable (derivation), reviewed by ASTRA',
        'plain': 'Some auxiliary polynomials are mirror images of each other under y -> 4 - y, for example c7(4 - y) = -c14(y). '
                 'The exact checker now takes the least of the old bound and a bound that writes one polynomial of a pair in the roots of the other. '
                 'The old bound is always among the candidates, so nothing accepted before is refused. '
                 'It changes what the checker accepts for the root-coordinate claims; it adds no exclusion by itself.',
        'acts': 'the root-coordinate claims at t = 14 and 15', 'footprint': fp(t=(14, 15)),
        'where': 'Table::refl and LinForm::upper in rust/certcheck/src/table.rs (the same code in rust/certcheck-fast)',
        'review': 'Section B of the review list: reviewed 2026-12-28 by ASTRA (gpt-6.3-astra, high effort; not the author), approve with conditions, '
                  'met before the merge. The identity was first derived by Fable, so a second reviewer is still wanted. '
                  'It is part of the root-coordinate certificates, which are not used by the search.',
        'check': 'see analysis/root_coordinate_cuts/DERIVATION2.md section 9',
        'source': [('PR #625', GH + '/pull/625'), ('docs/reviews/B_mirror_pairs_astra.md', BLOB + 'docs/reviews/B_mirror_pairs_astra.md'),
                   ('analysis/root_coordinate_cuts/DERIVATION2.md', BLOB + 'analysis/root_coordinate_cuts/DERIVATION2.md')],
        'history': [('2026-12-26', 'claims-t14-7 stopped at four retry cells whose float certificates the exact checker refused.'),
                    ('2026-12-28', 'PR #625 merged after ASTRA\'s review; claims-t14-8 then passed.')],
    },
    {
        'id': 'fast-walk', 'date': '2026-12-27', 'status': 'off', 'on': False, 'kind': 'survivors',
        'review_items': ['B.Fast Astra walk'],
        'title': 'deadlift: Fast Astra walk', 'version': 'analysis/astra/verify_fast.py (PISOT_ASTRA_WALK=fast)',
        'who': 'Not recorded in the docs (first commit 2026-12-27)',
        'plain': 'The same exact walk as the ASTRA exact verifier, done with whole numbers instead of fractions and reusing each parent determinant. '
                 'On every survivor of the certified lines (510,855 up to t = 13) it gave identical answers, with 5.5 times the walk speed on the hard ones. '
                 'The proof path can select it, and nothing does.',
        'acts': 'survivors of every cell, if it were selected (the evidence stops at t = 13 and L = 8)', 'footprint': fp(),
        'where': 'verify_fast.py, selected by walk_selection.py; analysis/astra/walk_reviewed.json names the reviewed versions',
        'review': 'Reviewed by ASTRA and math-fable, both approve with conditions. Any change to verify.py or verify_fast.py needs a new review, '
                  'and the fast walk refuses to start on changed bytes. The last open gate is the project owner\'s PROOF-PATH approval.',
        'check': 'python3 analysis/test_astra_walk_fast.py',
        'source': [('docs/ASTRA_WALK_FAST.md', BLOB + 'docs/ASTRA_WALK_FAST.md'),
                   ('verify_fast.py', BLOB + 'analysis/astra/verify_fast.py')],
        'history': [('2026-12-27', 'Added with its reference page, comparison tooling and the full survivor comparison; both reviewers approve with conditions.')],
    },
    {
        'id': 'exact-leaf-rc', 'date': '2026-12-23', 'status': 'off', 'on': False, 'kind': 'survivors', 'review_items': ['B.Root-coordinate certs'],
        'title': 'Exact leaf test from the root-coordinate certificates', 'version': 'PR #184',
        'who': 'Fable',
        'plain': 'On the 200,956 stored survivors of t = 9 to 13, the exact certificates leave 2,065 '
                 '(97 times fewer; the earlier floating-point test left 67,661). '
                 'The 110 hardest survivors are almost untouched: 106 remain (a float search result, not rechecked exactly).',
        'acts': 'survivors of t = 9 to 13', 'footprint': fp(t=(9, 13)),
        'where': 'analysis/root_coordinate_cuts/ (leaf results)',
        'review': 'Computed, unreviewed. Nothing in the production search was changed.',
        'check': 'see analysis/root_coordinate_cuts/README.md',
        'source': [('PR #184', GH + '/pull/184'), ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md')],
        'history': [('2026-12-23', 'Merged as PR #184.')],
    },
]


# What the review list or the audit records but the map leaves out on purpose.  Each has the reason, and the
# place that says it.  `review_items` names the row of section B of docs/FABLE_REVIEW.md it stands for.
LEFT_OUT = [
    {
        'id': 'nonunit', 'title': 'sidequest: Non-unit branch (|c0| of 2 or more)',
        'why': 'A different search, not yet run (issue #295). Its c1 windows and the c0 <= -10 kill are marked not verified.',
        'where': 'muse-resume/handoff_verify2/nonunit/REPORT.md', 'review_items': ['B.Non-unit branch'],
    },
    {
        'id': 'trace3', 'title': 'Trace -3 piggyback',
        'why': 'A proposal about a different trace (closed PR #60, issue #296); not proof-grade as written.',
        'where': 'docs/CUTS_AUDIT.md, section 5.1', 'review_items': ['B.Trace −3 piggyback'],
    },
    {
        'id': 'negative-trace-15', 'title': 'No negative-trace Pisot number of degree 15 or less',
        'why': 'A result about degrees, not a block of this search. It overlaps the optional rows t = 2 to 7.',
        'where': 'README.md', 'review_items': [],
    },
    {
        'id': 'unused-tables', 'title': 'Cap tables that nothing uses for proof',
        'why': 'WEAKER and the large mode in worker.py, and the PISOT_EXCLUSIONS override used for only-cells test runs.',
        'where': 'muse-resume/pipeline/worker.py', 'review_items': [],
    },
    {
        'id': 'rust-engine', 'title': 'The Rust certificate search',
        'why': 'An engine, not an exclusion: it closes the same branches as the Python search in fewer levels.',
        'where': 'rust/certsearch/ (PRs #189, #212, #247)', 'review_items': [],
    },
    {
        'id': 'sweep-certificates', 'title': 'Certificates kept on nodes and in S3',
        'why': 'Not in the repository, so only the branch shard files and the plan\'s figures are used.',
        'where': 'docs/T14_T15_MULTINODE_PLAN.md', 'review_items': [],
    },
    {
        'id': 'dead-ends', 'title': 'Dead ends and disproved ideas',
        'why': 'Ideas that were tested and failed, slowed the search or hit a barrier. They cut nothing and have no footprint.',
        'where': 'docs/CUTS_AUDIT.md, section 5', 'review_items': [],
    },
    {
        'id': 'unbuilt-proposals', 'title': 'Proposals nobody has built',
        'why': 'Ideas with no code yet: a level-3 root-coordinate cut, the congruence lattice, soft cyclotomic charges, a joint Q(0)Q(4) cap, '
               'a tighter bound for A with delta 1 at L = 4 to 6, a basis-change tree and verifier routing.',
        'where': 'docs/CUTS_AUDIT.md, section 4', 'review_items': [],
    },
]


# Certified searched rows: a search result, not an exclusion, so it is an optional layer of the map and not a
# timeline entry.  The rows and their counts are read from docs/certified_rows.json; only the colour, the words
# and the two open caveats (quoted from that file's `scope`) are written here.
CERTIFIED = {
    'id': 'certified-rows', 'title': 'Certified searched rows',
    'color': '#4ade80',
    'plain': 'A row is certified when every cell of it has a ledger record, every survivor was settled as empty and no Pisot polynomial was found. '
             'It is a search result, not an exclusion: the squares no exclusion covers were searched, and the rest were skipped by the caps '
             'the row was run with. The dashboard shows these rows already; here they are an optional layer.',
    'where': 'docs/certified_rows.json, written by cluster/certify_rows.py',
    'caveats': [
        {'t': 13, 'q': 'B1', 'L': 7, 'text': 'searched before the PR #128 Phi3 fix (slice 125) and not yet run again'},
        {'t': 13, 'q': 'B1', 'L': 8, 'text': 'searched before the PR #128 Phi3 fix (slices 141-143) and not yet run again'},
    ],
    'caveat_quote': ['B13 delta=1 L=7', 'B13 delta=1 L=8'],      # the test checks these still stand in the file's scope
    'review': 'Computed, with the caps of the row (item A.10 and the old caps at t up to 11, ASTRA and root-bound caps from t = 12; '
              'some of them are not reviewed yet) and double-precision enum_q. The scope line of the file says so.',
    'source': [('docs/certified_rows.json', BLOB + 'docs/certified_rows.json'),
               ('cluster/certify_rows.py', BLOB + 'cluster/certify_rows.py'),
               ('docs/reviews/bookends_A7_rerun_cells.md', BLOB + 'docs/reviews/bookends_A7_rerun_cells.md')],
}
