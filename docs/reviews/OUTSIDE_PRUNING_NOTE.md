# Triage of an outside pruning note (2026-12-31)

> [!NOTE]
> **TL;DR:** An outside note suggested cuts for degrees `d ≥ 30`.
> Every technique in it is already used in a stronger form, or acts only where almost no work is.
> It offers nothing for closing `t = 15–17` and no speedup.

*Written by Claude (Fable), 2026-12-31.*\
*Claim level: triage only; nothing was run.*\
*Not independent: Fable wrote several of the cuts compared here.*

## What the note proposed

The note came from a chat with another assistant and was pasted in by Drew.\
It assumes a branch-and-bound on the coefficients of `P`, bounded by power sums of the roots.\
Our search enumerates the folded polynomial `Q` instead, so most of its ideas map to something we already do.

- **Lower bound on θ:** use "no example with θ < 2" to raise even power sums.
- **Constant-term cap:** `|a_0| ≤ ⌊θ⌋`, plus an AM-GM bound tied to `|a_0|`.
- **Trigonometric positivity:** auxiliary functions in place of single power-sum bounds.
- **Unit split and meet-in-the-middle:** bound `P` and its reversal from both ends at once.
- **Cheap filters:** mod-`p` irreducibility, Sturm counts, and the sign of `P(1)` and `P(−1)`.

## What it gets wrong about our state

The note credits us with more than we claim, and places our bottleneck in the wrong spot.\
These corrections matter if anyone quotes it.

- **"Closed to d = 29":** that is trace −2 units only, with open caveats (`A.6`, `A.9`, two `B13` reruns).
- **"Rules out degrees 14, 15":** that is the separate trace −1 result for `d ≤ 15`.
- **"The θ bound widens":** we already have `β < 12` for `d ≤ 37` (`ASTRA_RESULTS.md` §3, proof draft).
- **Our real wall (measured):** tree width grows like `(L/2)^j`; `L = 5..8` hold 99% of the sampled `t = 17` nodes.

## Already used, in a stronger form

Each row names the note's idea and where our version lives.\
Details of each cut are in [CUTS_AUDIT.md](../CUTS_AUDIT.md) §3.

| Note's idea | Our version | Item |
|---|---|---|
| Cap on `\|a_0\|` | `\|c_0\| ≤ 11` | `ASTRA_RESULTS` §3 |
| Trig positivity | Energy-LP, certificates | `A.6`, `A.8` |
| Unit / non-unit split | Yes | `branch_b.py` |
| `P` with reversal | Built into `Q` | fold `P* − P` |
| Rolle on derivatives | Derivative chain | `A.14` |
| Sturm, Schur–Cohn | Verifiers | `A.9`, checkers |
| Signs of `P(±1)` | Endpoint cuts, parity | `A.3`, `A.11`, `A.16` |
| AM-GM on conjugates | Discriminant, resultant | `A.12`, `A.15` |

## Not used, and why not

Four ideas are not in the search.\
None is worth building for the unit rows.

| Idea | Reason | Worth |
|---|---|---|
| Lower bound on θ | Implied above `L = 2` | Under 1% |
| Meet-in-the-middle | Reversal has no bound | None |
| Irreducibility filter | Cannot change results | None |
| `a_0` power-sum bound | No `P` tree here | Non-units only |

- **Lower bound on θ:** the exterior-root identity ([CLAUDE_PRUNING_PROPOSALS.md](../CLAUDE_PRUNING_PROPOSALS.md) §4c, proof draft) gives `β − 1/β > L/2`.
  So `β > 2` already holds for `L ≥ 3`; a "no θ < 2" theorem could touch only `L = 2`, which holds under 1% of each row.
- **Meet-in-the-middle:** the reversal's roots are `1/θ_i`, almost all outside the unit circle, so its power sums have no useful bound.
  The nearest tested ideas lost: bottom-up `Q(1+v)` and dual-basis clipping ([CUTS_AUDIT.md](../CUTS_AUDIT.md) §5.1).
- **Irreducibility:** a monic integer polynomial with `P(0) ≠ 0`, one root outside the circle and the rest strictly inside, is irreducible.
  A factor with all roots inside would have a nonzero integer constant term of size below 1.
  So the check, and the worry about powers of smaller Pisot numbers, can never change a result.
- **`a_0` power-sum bound:** it could be one constraint in a future non-unit enumerator.
  The raw non-unit tree is `10^28` to `10^37` per cell (PR `#876`), so it would be a tail item there too.

## Literature claims not checked

The note cites results that this repository does not record.\
They are kept here unverified, so nobody quotes them as checked.

- **A McKee–Smyth search to `d = 48`** for the case θ < 2.
- **"No negative-trace example with θ < 2 below `d = 22`."**
- **Status:** not found in the repository's McKee–Smyth citations; read the sources before any use.

## What was checked

This page rests on reading, not on runs.\
The comparison used the audit's description of `enum_q.c`, not the code.

- **Read:** `README.md`, `CUTS_AND_EXCLUSIONS.md`, `CUTS_AUDIT.md`, `T16_T17_CUT_PROPOSALS.md`, `CLAUDE_PRUNING_PROPOSALS.md`, `CUTBOARD.md`, `branch_b.py`.
- **Not run:** nothing on the laptop or the nodes.
- **Inferred:** the `L = 2` limit on a θ bound rests on the §4c identity, which is a proof draft.
