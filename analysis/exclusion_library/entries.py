"""Hand-written records of the exclusion library: what the repository's tables cannot say.

Cells and thresholds are read from files by build_library.py.  What lives here is the part a table
cannot hold: dates, authors, review states and plain-English descriptions, each taken from the
document named in `source`, `review` or `history`.  Nothing here is a new judgement.

Three kinds of entry:

  EVENTS    a block of the search is excluded (a proof, a claim or a proposal).  Squares on the map.
  PROGRESS  work aimed at excluding blocks that has not produced an exclusion yet.  Squares on the map.
  CUTS      prunes inside the search tree or on survivors.  They have no square of their own; the
            `footprint` says which squares they act on.
"""

GH = 'https://github.com/d-day/pisot-search'
BLOB = GH + '/blob/main/'
PLAN = GH + '/blob/docs/t14-t15-multinode-plan/docs/T14_T15_MULTINODE_PLAN.md'

# Strongest first.  A block that two exclusions cover shows the better-supported one.
STATUS = {
    'reviewed': {'rank': 4, 'color': '#38bdf8', 'label': 'Certified, reviewed once',
                 'text': 'Exact certificates, machine-checked, and one reviewer found no gap. '
                         'A second reviewer from another model is still wanted.'},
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
                 'text': 'Fable reviewed it and found no gap. A second reviewer from another model is still wanted.'},
    'unreviewed': {'color': '#fbbf24', 'label': 'Not reviewed',
                   'text': 'On the review list; nobody but its author has checked it.'},
    'gap': {'color': '#fb923c', 'label': 'Gap found',
            'text': 'A review found a gap. A fix exists or is in progress; some consequences are still open.'},
    'off': {'color': '#c084fc', 'label': 'Off: proposed or experimental',
            'text': 'Not used by the proof search.'},
}

EVENTS = [
    {
        'id': 'range-d37', 'date': '2026-12-19', 'status': 'scope', 'wired': True,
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
        'id': 'l1-unique', 'date': '2026-12-19', 'status': 'reviewed', 'wired': True,
        'title': 'L = 1 needs no search',
        'who': 'ASTRA (PR #5, Round 2 section 3)',
        'plain': 'Every monic unit denominator is covered by an exact cyclotomic sieve, '
                 'so the leading coefficient L = 1 is never enumerated. '
                 'This is the column left of the grid (the grid starts at L = 2), at every t.',
        'where': 'worker.py searches L from 2',
        'outside_grid': 'L = 1, every t',
        'source': [('docs/ASTRA-Round-2.md', BLOB + 'docs/ASTRA-Round-2.md'),
                   ('commit 0fcb70d', GH + '/commit/0fcb70d')],
        'check': 'python3 analysis/astra/l1_check.py formulas sieve premises',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.4). '
                  'For trace -2 up to degree 37 the sieve alone is enough.',
        'history': [('2026-12-19', 'ASTRA Round 2 proofs added.'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/A4_L1_uniqueness.md.')],
    },
    {
        'id': 'claimed-caps', 'date': '2026-12-19', 'status': 'unproven', 'wired': True,
        'title': 'Claimed L caps by degree',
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
        'id': 'astra-pr7', 'date': '2026-12-20', 'status': 'reviewed', 'wired': True,
        'title': "ASTRA's whole-branch caps, t = 12 to 17",
        'who': 'ASTRA (PR #7)',
        'plain': 'For 23 (t, case, delta) branches, a rational energy inequality proves that no Pisot unit '
                 'of trace -2 has L at or above a threshold. 48 certificates, each recomputed exactly. '
                 'Workers skip 78 of 263 tasks because of it.',
        'where': 'ASTRA_EXCL_L in worker.py',
        'source': [('PR #7', GH + '/pull/7'), ('docs/ASTRA-branches.md', BLOB + 'docs/ASTRA-branches.md'),
                   ('commit f04d000 (wired in)', GH + '/commit/f04d000')],
        'check': 'python3 analysis/astra/caps_check.py witnesses kernel premises',
        'review': 'Reviewed 2026-12-22 by Fable, no gap found (item A.1, PR #117). '
                  'A second reviewer from another model is still wanted.',
        'history': [('2026-12-20', 'Certificates added (e156fca), merged as PR #7, wired into worker.py (f04d000).'),
                    ('2026-12-22', 'Fable review, no gap: docs/reviews/A1_astra_L_caps.md.')],
    },
    {
        'id': 'low-t-certs', 'date': '2026-12-22', 'status': 'certified', 'wired': False,
        'title': '81 certificates for t = 2 to 11',
        'who': "Fable, with ASTRA's optimiser (PR #117)",
        'plain': 'The same kind of certificate as ASTRA\'s, for the low rows. '
                 'Every threshold is at or below the older claimed cap, so everything the search skipped '
                 'at t = 11 and below is now backed by a proof. They prove more than the search skips: '
                 'the blocks between the proved threshold and the old cap were searched anyway.',
        'where': 'analysis/astra/caps_low_witnesses.json; worker.py not changed',
        'source': [('PR #117', GH + '/pull/117'),
                   ('docs/reviews/A1_astra_L_caps.md', BLOB + 'docs/reviews/A1_astra_L_caps.md'),
                   ('caps_check_run.txt', BLOB + 'analysis/astra/caps_check_run.txt')],
        'check': 'python3 analysis/astra/caps_check.py low',
        'review': 'Not independently reviewed: Fable produced them and reviewed ASTRA\'s 48, not these (item A.10).',
        'history': [('2026-12-22', 'Produced and checked; merged as PR #117.')],
    },
    {
        'id': 'root-caps', 'date': '2026-12-22', 'status': 'certified', 'wired': True,
        'title': 'Root-bound caps, t = 14 to 17',
        'who': 'Fable (PR #146)',
        'plain': 'One or two values of L just below ASTRA\'s threshold, in 15 more blocks, '
                 'by 140 rational certificates over every first coefficient and every vanishing pattern. '
                 'Workers skip these 15 blocks now.',
        'where': 'ROOT_EXCL_L in worker.py',
        'source': [('PR #146', GH + '/pull/146'), ('analysis/root_caps/', BLOB + 'analysis/root_caps/README.md'),
                   ('review request, PR #149', GH + '/pull/149')],
        'check': 'python3 analysis/root_caps/check_caps.py witnesses',
        'review': 'Not reviewed (item A.13). A review is requested from ASTRA: docs/ASTRA_REVIEW_ROOT_CAPS.md.',
        'history': [('2026-12-22', 'Certificates (91b1ec7), switched on in worker.py (a9569ee), merged as PR #146.'),
                    ('2026-12-22', 'Review request for ASTRA merged as PR #149.')],
    },
    {
        'id': 'root-coord', 'date': '2026-12-23', 'status': 'proposed', 'wired': False,
        'title': 'Root-coordinate certificates, t = 14 to 17',
        'who': 'Fable (PR #184)',
        'plain': 'A new kind of cut: for a block whose every admissible first coefficient is covered by an '
                 'exactly checked certificate, the block holds no candidate. '
                 'The dashboard outlines the blocks this closes beyond today\'s caps; no worker reads them.',
        'where': 'analysis/root_coordinate_cuts/certs/summary.json; outline in HEAT_ROOT_COORD in dashboard.html',
        'source': [('PR #184', GH + '/pull/184'),
                   ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md'),
                   ('dashboard outline, PR #214', GH + '/pull/214')],
        'check': 'python3 analysis/root_coordinate_cuts/recheck.py (see its README)',
        'review': 'Computed, unreviewed. The README asks for an independent model or person.',
        'history': [('2026-12-23', 'Certificates and README merged as PR #184; outlined on the dashboard (#214).'),
                    ('2026-12-24', 'Dashboard toggle "Proposed exclusions" counts them in the ETA rows.'),
                    ('2026-12-24', 'The saved t = 15, 16 and 17 certificates were checked again with both checkers: '
                                   '0 failed, 453 claims covered (117, 183 and 153).')],
    },
]

PROGRESS = [
    {
        'id': 'rc-partial', 'date': '2026-12-23', 'status': 'partial',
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
        'id': 'rust-extra', 'date': '2026-12-23', 'status': 'ran',
        'title': 'Rust certificate search closes more than the Python search',
        'who': 'Fable (PR #189); independent code review by an Opus subagent, 2026-12-24',
        'plain': 'The Rust port of the certificate search excluded a first coefficient that the Python search '
                 'leaves open: t = 14, A0, L = 5, A_1 = 28. Both checkers accept it. '
                 'It is one branch, not the block, and it is in no table.',
        'where': 'rust/certsearch/ (README, open point 1)',
        'source': [('PR #189', GH + '/pull/189'),
                   ('rust/certsearch/README.md', BLOB + 'rust/certsearch/README.md')],
        'review': 'Computed, unreviewed. The README says new exclusions of this kind need the same review as the rest.',
        'history': [('2026-12-23', 'Merged as PR #189; made the default certificate engine.'),
                    ('2026-12-24', 'Independent code review: no route found by which the search makes an exclusion '
                                   'count without the exact checker. Several things to fix before it is the default generator.')],
        'cells': ['14|A0|5'],
        'left': {'14|A0|5': 'A_1 = 28 closed by Rust only; the rest of the block is open'},
    },
    {
        'id': 'sweep-1a', 'date': '2026-12-24', 'status': 'ran',
        'title': 'Sweep stage 1a: nearly closed squares and level 2 at t = 14',
        'who': 'PR #247, run by the plan of 2026-12-24',
        'plain': 'One node searched the blocks the root-coordinate run left nearly closed, and level 2 of t = 14 '
                 'at L = 2 to 5. 68 cells: 84,991 first coefficients excluded, 4,733 survivors in 57 cells, '
                 '6,504,888 certificates checked, none failed. No claim is built, so no block is closed.',
        'where': 'branch runs/sweep-stage1a (never merged); results on the node',
        'source': [('plan and results', PLAN), ('branch runs/sweep-stage1a', GH + '/tree/runs/sweep-stage1a')],
        'review': 'Computed, unreviewed. Open: the claims, and a review of PR #247 by someone other than its author.',
        'history': [('2026-12-24', 'Ran on aws-west2; the certificate check passed.')],
        'stage': 'stage1a',
    },
    {
        'id': 'sweep-1b', 'date': '2026-12-24', 'status': 'ran',
        'title': 'Sweep stage 1b: t = 15, L = 2 to 6, whole window',
        'who': 'PR #247, run by the plan of 2026-12-24',
        'plain': 'Root-level search over every first coefficient for the 20 blocks of t = 15 at L = 2 to 6. '
                 'Four nodes took a quarter each: 2,092,309 certificates checked, none failed, '
                 '1,526 root survivor entries left. Nothing is closed until claims are built.',
        'where': 'branch runs/sweep-stage1b (never merged); results on the nodes',
        'source': [('plan and results', PLAN), ('branch runs/sweep-stage1b', GH + '/tree/runs/sweep-stage1b')],
        'review': 'Computed, unreviewed.',
        'history': [('2026-12-24', 'Four jobs on aws-east1, aws-east2, aws-west2 and gcs-cent1, 9 to 11 minutes each; all passed.')],
        'stage': 'stage1b',
    },
    {
        'id': 'sweep-2', 'date': '2026-12-24', 'status': 'prepared',
        'title': 'Sweep stage 2: larger polynomial sets on the t = 15 survivors',
        'who': 'PR #247',
        'plain': 'The survivors of stage 1b, retried with larger sets of auxiliary polynomials. '
                 'The shard files exist. No run of stage 2 is recorded in the repository or on the plan.',
        'where': 'branch runs/sweep-stage2 (never merged)',
        'source': [('plan', PLAN), ('branch runs/sweep-stage2', GH + '/tree/runs/sweep-stage2')],
        'review': 'Nothing to review yet.',
        'history': [('2026-12-24', 'Shard files written. The plan still calls stage 2 a proposal.')],
        'stage': 'stage2',
    },
]

ALL = [(q, 'any') for q in ('A0', 'A1', 'B0', 'B1')]


def fp(cases=('A0', 'A1', 'B0', 'B1'), t=(2, 17), L=(1, 99)):
    return {'cases': list(cases), 't': list(t), 'L': list(L)}


CUTS = [
    {
        'id': 'energy-bounds', 'date': '2026-12-19', 'status': 'unreviewed', 'on': True, 'kind': 'tree',
        'title': 'Energy-LP, Toeplitz and tail-penalty bounds', 'version': 'enum_q v0.4 / v0.5',
        'who': 'Fable (PR #1)',
        'plain': 'Unit-circle moment, Toeplitz and energy linear-programming bounds, plus a certified tail penalty. '
                 'They reject a partial polynomial as soon as its remaining coefficients cannot be Pisot.',
        'acts': 'every case, every t, every L (all modes except RAW)', 'footprint': fp(),
        'where': 'enum_q.c; on in every non-RAW mode',
        'review': 'Item A.6: not reviewed. Written by Fable, so a reviewer from another model adds independence.',
        'check': 'python3 analysis/test_v04_bounds.py',
        'source': [('PR #1', GH + '/pull/1'), ('docs/FABLE_OPTIMIZATION_RESULTS.md', BLOB + 'docs/FABLE_OPTIMIZATION_RESULTS.md')],
        'history': [('2026-12-19', 'Merged as PR #1.')],
    },
    {
        'id': 'leaf-disc', 'date': '2026-12-19', 'status': 'gap', 'on': True, 'kind': 'tree',
        'title': 'Leaf test with a discriminant', 'version': 'enum_q v0.3',
        'who': 'MUSE (commit c0ec25f); fix by Fable and Claude (PR #173)',
        'plain': 'At a complete polynomial, a whole-polynomial AM-GM bound may reject it. The double-precision '
                 'discriminant it used could lose real Pisot polynomials from t = 14. '
                 'The fix recomputes the decision with an exact bound whenever the double test would reject.',
        'acts': 'every case, every L; the gap bites from t = 14', 'footprint': fp(),
        'where': 'step 4 of rec() in enum_q.c; fix in PR #173',
        'review': 'Item A.12: gap found 2026-12-22, fixed in PR #173 and reviewed by a second model (Claude Opus). '
                  'Open: t = 13 is measured, not proved, and no t >= 14 result exists to rerun.',
        'check': 'python3 analysis/astra/leaf_check.py',
        'source': [('PR #173', GH + '/pull/173'), ('docs/reviews/A12_leaf_exact_discriminant.md', BLOB + 'docs/reviews/A12_leaf_exact_discriminant.md')],
        'history': [('2026-12-19', 'In enum_q v0.3.'), ('2026-12-22', 'Gap found during the review of item A.5; fixed in PR #173.')],
    },
    {
        'id': 'astra-moment', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'tree',
        'title': 'ASTRA mass-moment prefix prune', 'version': 'enum_q v0.5',
        'who': 'ASTRA (commit 55702cd)',
        'plain': 'A Fourier-minorant bound on the mass moments excludes prefixes of the coefficient list.',
        'acts': 'every case and t, at L = 7 and above (automatic)', 'footprint': fp(L=(7, 99)),
        'where': 'astra_dfs, astra_mode_prune in enum_q.c; ENUM_Q_ASTRA controls it',
        'review': 'Item A.8: reviewed 2026-12-22 by Fable, no gap in the argument. Floating-point margins are measured, not proved.',
        'check': 'python3 analysis/enum_cuts/astra_moment_check.py planted',
        'source': [('commit 55702cd', GH + '/commit/55702cd'), ('docs/reviews/A8_astra_mass_moment.md', BLOB + 'docs/reviews/A8_astra_mass_moment.md')],
        'history': [('2026-12-19', 'Added in v0.5.'), ('2026-12-22', 'Fable review, no gap.')],
    },
    {
        'id': 'endpoint-first', 'date': '2026-12-20', 'status': 'unreviewed', 'on': True, 'kind': 'tree',
        'title': 'ASTRA endpoint-first cut and parity rule', 'version': 'enum_q v0.6',
        'who': 'ASTRA (commit e54d1da)',
        'plain': 'With two to four coefficients unknown, every integer value of Q(0) in a certified interval is tried '
                 'with its endpoint mass charged, and the node is rejected if none fits.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'ep_on; ENUM_Q_EP_CUT=0 disables',
        'review': 'Item A.11: not reviewed. The C version is floating point with fixed margins.',
        'check': None,
        'source': [('commit e54d1da', GH + '/commit/e54d1da'), ('docs/ASTRA-tree.md', BLOB + 'docs/ASTRA-tree.md')],
        'history': [('2026-12-20', 'Added in v0.6.'), ('2026-12-22', 'Found missing from the review list during item A.5.')],
    },
    {
        'id': 'endpoint-dual', 'date': '2026-12-20', 'status': 'reviewed', 'on': True, 'kind': 'tree',
        'title': 'ASTRA endpoint-dual cut', 'version': 'enum_q v0.6.1',
        'who': 'ASTRA (PR #6, commit 1129285)',
        'plain': 'In case B with delta 1, charging the endpoint at -1 against the energy budget excludes whole '
                 'branches from their first coefficient.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'ed_init, ed_cut in enum_q.c; ENUM_Q_ENDPOINT_DUAL=0 disables',
        'review': 'Item A.3: reviewed 2026-12-22 by Fable, no gap. The rounding margin is measured, not proved.',
        'check': 'python3 analysis/astra/ed_check.py engine premises',
        'source': [('PR #6', GH + '/pull/6'), ('docs/reviews/A3_endpoint_dual.md', BLOB + 'docs/reviews/A3_endpoint_dual.md')],
        'history': [('2026-12-20', 'Added in v0.6.1.'), ('2026-12-22', 'Fable review, no gap.')],
    },
    {
        'id': 'phi3', 'date': '2026-12-20', 'status': 'gap', 'on': True, 'kind': 'tree',
        'title': 'MUSE Phi3 forced Q(1) = 0', 'version': 'enum_q v0.6.3',
        'who': 'MUSE (commit fdc0649); fix in PR #128',
        'plain': 'If a charged test shows |Q(1)| >= 1 is impossible at depth 1, then Q(1) = 0 throughout that subtree.',
        'acts': 'case B, delta 1, every t and L', 'footprint': fp(cases=('B1',)),
        'where': 'phi3_forces_q1_zero in enum_q.c',
        'review': 'Item A.7: gap found 2026-12-22 (a wrong constant), fixed in PR #128. '
                  '98 slices were forced without proof: 25 rerun with no Q found, 73 still open.',
        'check': 'python3 analysis/enum_cuts/phi3_check.py',
        'source': [('commit fdc0649', GH + '/commit/fdc0649'), ('PR #128', GH + '/pull/128'),
                   ('docs/reviews/A7_phi3_forced_q1.md', BLOB + 'docs/reviews/A7_phi3_forced_q1.md')],
        'history': [('2026-12-20', 'Added in v0.6.3.'), ('2026-12-22', 'Gap found by Fable; fixed in PR #128.')],
    },
    {
        'id': 'lattice-tail', 'date': '2026-12-20', 'status': 'reviewed', 'on': True, 'kind': 'tree',
        'title': 'Integer-lattice tail', 'version': 'enum_q v0.8',
        'who': 'PR #20 (commit d83ae6f)',
        'plain': 'Exact quadratic tail rows and a Fincke-Pohst lattice search prune nodes without losing a valid Q.',
        'acts': 'every case, every t, every L', 'footprint': fp(),
        'where': 'lat_prune in enum_q.c; ENUM_Q_LAT=0 disables',
        'review': 'Item A.5: reviewed 2026-12-22 by Fable, no gap in the lattice step. The result depends on the energy bounds (A.6), which are not reviewed.',
        'check': 'python3 analysis/astra/lat_check.py prunes broken planted',
        'source': [('PR #20', GH + '/pull/20'), ('docs/INTEGER_LATTICE_TAIL.md', BLOB + 'docs/INTEGER_LATTICE_TAIL.md')],
        'history': [('2026-12-20', 'Added in v0.8.'), ('2026-12-22', 'Fable review, no gap in the lattice step.')],
    },
    {
        'id': 'astra-exact', 'date': '2026-12-19', 'status': 'reviewed', 'on': True, 'kind': 'survivors',
        'title': 'ASTRA exact verifier', 'version': 'pisot_solver.astra_exact',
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
        'id': 'walk-leftovers', 'date': '2026-12-22', 'status': 'unreviewed', 'on': True, 'kind': 'survivors',
        'title': "Direct test of the polynomials ASTRA's walk leaves", 'version': 'pisot_solver.astra_candidates',
        'who': 'Fable (PR #103)',
        'plain': 'When the exact verifier runs to full depth, the polynomials it leaves are the only ones that can be Pisot. '
                 'Each is decided by an exact Schur-Cohn count of roots outside the unit circle.',
        'acts': 'survivors of every cell; it settled the blockers at t = 12 and 13', 'footprint': fp(),
        'where': 'decide_astra_candidates in pisot_solver.py',
        'review': 'Item A.9: not reviewed. Written by Fable, so it needs a reviewer from another model.',
        'check': 'python3 analysis/test_recertify.py',
        'source': [('PR #103', GH + '/pull/103'), ('docs/SURVIVOR_BUDGETS.md', BLOB + 'docs/SURVIVOR_BUDGETS.md')],
        'history': [('2026-12-22', 'Merged as PR #103; on by default.')],
    },
    {
        'id': 'cube-pair', 'date': '2026-12-22', 'status': 'off', 'on': False, 'kind': 'tree',
        'title': 'Cube-pair cut', 'version': 'ENUM_Q_CUBE_PAIR (test runs only)',
        'who': "ASTRA's proposal, evaluated in PR #43",
        'plain': 'Tests both cube-root factor orders as soon as a coefficient is fixed. On 8 heavy sub-tasks at t = 13 '
                 'it cut nodes by 37% with identical output. It is floating point with a -1e-5 margin.',
        'acts': 'case B, delta 1, t = 13 to 17, L = 4 to 7', 'footprint': fp(cases=('B1',), t=(13, 17), L=(4, 7)),
        'where': 'cp_prepare, cp_cut in enum_q.c; the worker refuses proof work while the variable is set',
        'review': 'Section B of the review list: proposed, not used. Needs a way to make it exact.',
        'check': 'see analysis/cube-pair/README.md',
        'source': [('PR #43', GH + '/pull/43'), ('analysis/cube-pair/README.md', BLOB + 'analysis/cube-pair/README.md')],
        'history': [('2026-12-22', 'Built into enum_q.c behind ENUM_Q_CUBE_PAIR; merged as PR #43.')],
    },
    {
        'id': 'tp-fast', 'date': '2026-12-21', 'status': 'off', 'on': False, 'kind': 'tree',
        'title': 'Double-precision tail-penalty path', 'version': 'ENUM_Q_TP_FAST',
        'who': 'PR #42',
        'plain': 'A faster tail-penalty bound in double precision: about 10% more nodes per second at t = 13 with the same node count.',
        'acts': 'no footprint recorded in the docs', 'footprint': None,
        'where': 'enum_q.c',
        'review': 'Section B of the review list: proposed, not used. The claim to check is that the looser rounding keeps the bound valid.',
        'check': None,
        'source': [('PR #42', GH + '/pull/42')],
        'history': [('2026-12-21', 'Merged as PR #42, off by default.')],
    },
    {
        'id': 'astra-walk', 'date': '2026-12-21', 'status': 'off', 'on': False, 'kind': 'tree',
        'title': 'ASTRA integer walk (opt-in)', 'version': 'PR #71, archive in PR #67',
        'who': 'ASTRA',
        'plain': 'An integer walk through the survivors\' simplices. Listed as proposed, not used by the proof.',
        'acts': 'no footprint recorded in the docs', 'footprint': None,
        'where': 'docs/ASTRA_WALK.md on the PR #71 branch',
        'review': 'Section B of the review list: the premises, the corrected independent.py and the +1 budget margin need review.',
        'check': None,
        'source': [('PR #71', GH + '/pull/71'), ('PR #67', GH + '/pull/67')],
        'history': [('2026-12-21', 'Opt-in branch feat/astra-walk-optin.')],
    },
    {
        'id': 'claude-pruning', 'date': '2026-12-20', 'status': 'off', 'on': False, 'kind': 'tree',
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
        'id': 'exact-leaf-rc', 'date': '2026-12-23', 'status': 'off', 'on': False, 'kind': 'survivors',
        'title': 'Exact leaf test from the root-coordinate certificates', 'version': 'PR #184',
        'who': 'Fable',
        'plain': 'On the 200,956 stored survivors of t = 9 to 13, the exact certificates leave 2,065 '
                 '(97 times fewer; the earlier floating-point test left 67,661). '
                 'The 110 hardest survivors are almost untouched: 106 remain.',
        'acts': 'survivors of t = 9 to 13', 'footprint': fp(t=(9, 13)),
        'where': 'analysis/root_coordinate_cuts/ (leaf results)',
        'review': 'Computed, unreviewed. Nothing in the production search was changed.',
        'check': 'see analysis/root_coordinate_cuts/README.md',
        'source': [('PR #184', GH + '/pull/184'), ('analysis/root_coordinate_cuts/', BLOB + 'analysis/root_coordinate_cuts/README.md')],
        'history': [('2026-12-23', 'Merged as PR #184.')],
    },
]
