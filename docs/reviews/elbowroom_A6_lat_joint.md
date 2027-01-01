# A.6 follow-up: the joint bound in the lattice tail

*Fable (`math-fable` role), 2026-12-31. Research only: no production code changed, nothing run on a node.\
Code read at `a3a5f465` (`muse-resume/pipeline/enum_q.c`; same lines as ASTRA's `35aa98f7`).*

> [!IMPORTANT]
> **TL;DR — ASTRA is right, and the gap is real but narrow.**\
> `lat_prune` subtracts the tail penalty and then charges the lattice coordinates. That needs one joint inequality which no existing proof supplies.\
> The inequality holds with a factor `Λ` that the code can compute; the code assumes `Λ = 1`.\
> No sampled node shows a wrong rejection. A proof for every node needs a small code change (design below, fail open).

Claim levels used here: **proven** (a mathematical implication), **computer-assisted** (finite exact check), **measured** (floating-point run or sample), **inferred** (my estimate, not checked).

## Answers in short

| Question | Answer | Level |
|---|---|---|
| 1. Is ASTRA's claim correct? | Yes. Example reproduced exactly | Proven, computer-assisted |
| 2. Does it contradict PR #695? | No. Different steps | Read from the records |
| 3. Provable as the code stands? | No. Needs a certified factor | Proven lemma, model counterexample |
| 4. Can it trigger on real nodes? | Not seen; not excluded | Measured, inferred |

## Setting

At a level-`n` node, with `X` fixed, write the weighted linear tail rows as

$$r(x)=a+Cx\in\mathbb R^{nr},\qquad a=\sqrt W(b+Xg),\quad C=\sqrt W G,\quad x\in\mathbb Z^u,\ |x_i|\le B_i .$$

Every valid completion satisfies $\|r(x)\|^2\le M$, where $M$ = `bnd_no_tp - tp_req[v]` (`enum_q.c:2149`, `2165`). This is the item-6 condition and is taken as given.

The code holds two kinds of certified numbers:

- **Penalty.** `pen = tp_p[0][v]` with $pen\le(\rho\cdot r(x))^2/\mathrm{den}$ for every $x$ **in the box**, where $\rho=r_b+Xr_g$ is the stored dual vector and $\mathrm{den}\ge\|\rho\|^2$ (`enum_q.c:1765-1809`, `1982-2006`).
- **Coordinates.** For each stored direction $q_z$ (`Qd`), $cost_z(x)\le(q_z\cdot r(x))^2$ for every $x$ in the box, using `err[z]` (`enum_q.c:1821-1839`, `2086-2119`).

`lat_prune` rejects when no integer point has $\sum_z cost_z(x)\le S$, with $S=M-pen+\text{allowance}$ (`enum_q.c:2150-2151`, `2169`). The allowance is $10^{-4}+10^{-5}(1+|bnd|)$.

## Question 1: ASTRA's claim is correct

### The inequality that is needed

The rejection is sound when every valid $x$ has $\sum_z cost_z(x)+pen\le M+\text{allowance}$. From the two certified facts, the left side is at most $\sum_{j=0}^{u}(v_j\cdot r)^2$ with $v_0=\rho/\sqrt{\mathrm{den}}$ and $v_z=q_z$.

**Lemma A (proven).** For any vectors $v_0,\dots,v_u$ and any $r$,

$$\sum_j (v_j\cdot r)^2\ \le\ \Lambda\,\|r\|^2,\qquad \Lambda=\lambda_{\max}(VV^T)\ \le\ \max_j\sum_k|v_j\cdot v_k| .$$

*Proof.* Stack the $v_j$ as rows of $V$. Then $\sum_j(v_j\cdot r)^2=\|Vr\|^2\le\lambda_{\max}(V^TV)\|r\|^2$, and $V^TV$ and $VV^T$ have the same nonzero eigenvalues. The row-sum bound is Gershgorin's theorem applied to the Gram matrix $VV^T$. The bound $\Lambda$ is attained by some $r$, so it cannot be improved for given directions. ∎

**Consequence (proven).** A valid $x$ satisfies $\sum_z cost_z(x)\le\Lambda M-pen$. The code uses $M-pen+\text{allowance}$. So the code is sound on a call exactly when $(\Lambda-1)M$ fits in the allowance (together with the other rounding it must absorb).

The stand-alone proofs give no bound on $\Lambda$:

- **The penalty proof** holds for *any* vector $\rho$ (ASTRA's "isolated exact inequality"). It says nothing about $\rho\cdot q_z$.
- **The capture block** bounds $Q^TC-R$ (`enum_q.c:1832-1838`). It does not bound $Q^TQ-I$ or $Q^T\rho$.
- **A5's table** names the premise ("the penalty must not exceed that least value") and says "Item 6 certifies it". Item 6 certifies the boxed bound only. That sentence is wrong; the measurement beside it stands.

### The two-column example, reconstructed

Unit weights, $C=(e_1,e_2)$ in $\mathbb R^3$, $a=(2,0,1)$, box $|x_j|\le1$, $\lambda=(1,0,1)$, budget $2.1$.

| Quantity | Value |
|---|---|
| Boxed dual value $(3-1)^2/2$ | 2 |
| Unrestricted minimum | 1 |
| Best box point $(-1,0)$: full cost | 2 (meets 2.1) |
| Its projected cost | 1 |
| Radius left after deducting 2 | 0.1 |
| Combined rule | rejects every box point |

**Computer-assisted:** `analysis/astra/lat_joint_check.py` part 1 reproduces every number in exact fractions. Here $\lambda/|\lambda|$ is 45° from $e_1$, so $\Lambda=1+1/\sqrt2\approx1.707$. With that factor the point is kept ($1\le1.707\cdot2.1-2$).

ASTRA's wording "need not be below the unrestricted minimum" is one face of the same fact. The sharper statement is Lemma A: the overcharge is first order in the inner products $v_0\cdot q_z$ and $q_z\cdot q_w$ (part 2 of the script shows $1+\varepsilon$ for inner product $\varepsilon$).

### When the boxed value can exceed the unrestricted minimum

**Lemma B (proven).** Let $x^*$ be the real least-squares minimiser ($Cx^*=-P_Ca$) and $c_0=\|P_\perp a\|^2$ the unrestricted minimum. If $x^*$ lies in the box, then for **every** nonzero $\rho$ the boxed dual value is at most $c_0$.

*Proof.* The boxed value is at most $(\hat\rho\cdot r(x'))^2$ for each real $x'$ in the box, by the triangle inequality on $|\rho\cdot Cx'|\le\sum_i|\rho\cdot C_i|B_i$. Take $x'=x^*$. Then $r(x^*)=P_\perp a$, and $(\hat\rho\cdot P_\perp a)^2\le\|P_\perp a\|^2=c_0$ by Cauchy–Schwarz. ∎

So ASTRA's overcharge needs the real minimiser to lie **outside** the coefficient box. In the example, $x^*=(-2,0)$ and the box is $|x_j|\le1$.

**Computer-assisted (part 3):** 4,000 exact random trials with the minimiser inside the box, 0 violations; 4,000 with it outside, 552 violations.

## Question 2: no contradiction with PR #695

The two reviews cover different steps.

- **PR #695** (`5085e5e2`) changed three guards: the exact seed moment `vb_c_[n]`, fail-open on non-finite values, and safe integer conversion in `lat_dfs`. It also updated the replay patterns. Its description (read with `gh pr view 695`) does not mention the penalty, orthogonality or the joint use.
- **The approval** in `docs/FABLE_REVIEW.md` item 5 and its log row (line 420) is "lattice step given item 6" plus replay counts. A5 (`docs/reviews/elbowroom_A5_integer_lattice_tail.md:44-45`) lists the joint premise and supports it by measurement, not proof.
- **ASTRA's new finding** is that this premise has no proof. That refutes one sentence of A5 ("Item 6 certifies it"), not the #695 fixes and not the replay results.

So: the #695 approval stays valid for what it covered. The status "no gap found" for item 5 should read "no gap found on the nodes replayed; joint premise measured, not proven".

## Question 3: not provable as the code stands; minimal sound fix

### Why no proof exists for the current code

A proof would have to bound $\Lambda-1$ from the code's arithmetic alone. Two obstacles:

- **`Qd`** comes from modified Gram–Schmidt in double with one conditional second pass (`enum_q.c:1708-1734`). It is measured orthonormal to $1.05\cdot10^{-15}$ (`lat_check_run.txt`), but no bound is derived or checked.
- **`ρ`** can be pure rounding noise when the true residual is tiny. Its direction is then arbitrary, and nothing forces $\rho\cdot q_z$ to be small relative to $\|\rho\|$.

**Computer-assisted, on a model (part 4).** I transcribed the projection, `tp_pen`, the capture block and the radius into Python. Double steps are Python floats; long-double steps are exact. Inputs are synthetic: three rows, two columns, a zero third row (so the true residual is 0), minimiser outside a box of 1.

| Mode | Scale | Wrong rejections |
|---|---|---|
| Slow (`ENUM_Q_TP_FAST=0`) | 1 | 63 of 400 |
| Fast (default) | 1 | 0 of 400 |
| Fast (default) | $10^{27}$ | 140 of 400 |

In the first slow-mode failure $\|\rho\|=1.6\cdot10^{-48}$ and $(\hat\rho\cdot q_z)^2=0.73$: the dual vector is noise inside the column span. In fast mode the fixed $10^{-12}$ term in the denominator (`enum_q.c:1996`) removes such a penalty until the data are about $10^{26}$ in size.

> [!WARNING]
> This is a model of the arithmetic, not the compiled C program, and the inputs are not search nodes. It shows that the code's own projection gives no general guarantee. It does not show a wrong rejection in the search.

### Minimal sound fix (design only)

Certify $\Lambda$ at run time and widen the radius by it. Fail open when the certificate is weak.

1. **At capture** (`enum_q.c:1812-1843`, long double, each dot product padded by its absolute term sum times the unit roundoff): store $\delta_Q=\max_z\sum_w|q_z\cdot q_w-\delta_{zw}|$, and per direction $h0_z\ge|q_z\cdot r_b|$, $h1_z\ge|q_z\cdot r_g|$.
2. **In `tp_pen`**: also return the denominator it divided by (`den`).
3. **In `lat_prune`**: if `pen > 0`, set $g_z=(h0_z+|X|h1_z)/\sqrt{\mathrm{den}}$ rounded up, else $g_z=0$. Put $\Lambda_{up}=1+\delta_Q+\sum_z g_z$. This bounds every Gram row sum, because $\|v_0\|^2=\|\rho\|^2/\mathrm{den}\le1$.
4. **Radius**: $S=\Lambda_{up}\max(M,0)-pen+\text{allowance}$.
5. **Fail open**: if $\Lambda_{up}$ is not finite or $\Lambda_{up}-1>10^{-6}$, keep the variant (`dead = 0`).
6. **Diagnostics**: count calls, fail-opens, and the largest $(\Lambda_{up}-1)M/\text{allowance}$.

The leaf test (`enum_q.c:2022-2080`) compares the full sum with $M$ and needs no change. By Lemma A the widened radius is sound for any `Qd` and any `ρ`, with no rank or span assumption.

**Expected effect (inferred):** $\Lambda_{up}-1\approx10^{-15}$ on ordinary nodes, so the radius moves by about $10^{-14}$ and the output should be identical. That must be shown against `main` (`PROVE-IT`). Cost: about $u^2+2u$ extra dot products per prepared node.

> [!CAUTION]
> This changes what the search excludes. It is a `PROOF-PATH` change: it needs Drew's approval, an independent review, and a decision on `ENUM_Q_VERSION`. It should land off by default.

An alternative is to use the penalty in the radius only when the real minimiser $x^*=-R^{-1}y$ is certified inside the box (Lemma B). It still needs a bound on `Qd`, so the Gram factor is simpler.

## Question 4: can it trigger on real search nodes?

### What is known

- **Proven.** A wrong rejection through this gap needs $(\Lambda-1)M>$ allowance. With an exact basis, it needs the real minimiser outside the box $|A_j|\le L\binom{2t}{j}$ (Lemma B).
- **Measured, slow mode, `u ≤ 3`** (`lat_check_run.txt`, 2026-12-22): 31,849 rejected nodes decided again exactly, 0 wrong; smallest (unrestricted minimum − penalty used) is 0.000, never negative; basis orthonormal to $1.05\cdot10^{-15}$.
- **Measured, `u = 4`** (`FABLE_REVIEW.md:98`): 2,491 exact replays, 0 unsound. `lat_check.py` counts a penalty above the unrestricted minimum as a failure (`lat_check.py:462-463`, `608-611`).
- **Measured, older note** (`INTEGER_LATTICE_TAIL.md:104-106`): the unconstrained minimiser was already in the box (median).
- **Inferred.** The `u = 4` replay ran with fast mode on: the fast default (`99328fe7`) is an ancestor of the #695 merge and `lat_check.py` sets no `ENUM_Q_TP_FAST`. I did not see that run's log.
- **Inferred.** In fast mode $|v_0\cdot q_z|\lesssim 2\cdot10^{-16}+5\cdot10^{-26}\|a\|$, so the allowance covers it unless $\|a\|\gtrsim10^{19}$. The model agrees (0 of 400 at scale 1, failures at $10^{27}$). Real rows are far smaller (the box itself is at most about $10^{10}$ at `t = 17`).

### What is not known

- **`ρ·q_z` was never measured** on search nodes. The replay measures `Qd` against itself only.
- **Production rejections are not logged**, so the cells already run cannot be replayed node by node. The evidence is the samples above.
- **Slow-mode rows.** Slow mode was the default until 2026-12-28. It has no fixed denominator term. Its safety on real nodes rests on the measured `gap ≥ 0` and on Lemma B.

My judgement: a wrong rejection on a real node is very unlikely (many orders of magnitude of room, by the inferred estimate), and none appears in about 34,000 exact replays. It is not proven impossible.

## Proposal: replay with the Gram factor recorded (not run)

**What is happening.** Extend the patched build in `analysis/astra/lat_check.py` so that every `lat_prune` call also records the joint factor. No change to `enum_q.c`.

**What we learn.** Whether $(\Lambda_{up}-1)M$ ever comes near the allowance on real nodes, and whether the real minimiser ever leaves the box. It belongs to the item-5 replay set (`prunes`, `broken`, `planted`).

- **New fields on the `LATR` line**: largest $\Lambda_{up}-1$; largest $(\Lambda_{up}-1)M/\text{allowance}$; calls with `pen > 0` and $x^*$ outside the box; calls where the fix would fail open.
- **New `broken` control**: a copy whose `ρ` is tilted toward `q_0` by $10^{-3}$; the checker must catch it.
- **Runs**: `prunes` and `planted` with `--lat-u 4`, once with `ENUM_Q_TP_FAST=1` and once with `=0`.
- **Expected output**: 0 unsound, 0 penalties above the unrestricted minimum, share of allowance below $10^{-6}$, 0 fail-opens.
- **Abandon rule**: stop at the first unsound rejection or missing record; unfinished coverage stays undecided.
- **Harness**: the route used for `lat-check-u4-1` and `planted-1`. I did not find it written down in `docs/TEST_RUNS.md` or `docs/JOBS.md`; if `job.py` cannot run it, that is `MISSING-HARNESS`.
- **Size for scale**: the 2026-12-22 `planted` run took 747 s on one machine. Placement, time and cost need a fresh `--pick-only` proposal from the main session.

This replay gives measured evidence only. The proof needs the fix in Question 3.

## Reproduce

```bash
python analysis/astra/lat_joint_check.py   # about 4 s, pure Python, no grid
```

Output is saved in `analysis/astra/lat_joint_check_run.txt`. Last line:

```text
summary: parts 1-3 passed their assertions; part 4 wrong rejections slow=63, fast=0, fast at 1e27=140
```

## Limits of this note

- **Same model family as the A5 reviewer.** A5 was reviewed by Fable. An independent check of Lemmas A and B by ASTRA is still wanted.
- **Not checked:** the compiled C program; any real node; the `lat-check-u4-1` job logs; the endpoint-first consumer at `enum_q.c:2823-2853`, where the same lemma applies to `ρ` and `qend` but an extra term `epen` is added; the hand-chosen allowances themselves; item 6.
- **Not run:** `lat_check.py`, `make check`, CI, any node job.
- **The model in part 4** replaces long double by exact arithmetic. A real 64-bit significand rounds differently.
- **The fix is a design.** Its rounding pads need their own derivation and review before use.
