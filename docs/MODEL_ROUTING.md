# Model routing

*Future home: `pisot-lab`*

Use a routine model for everyday work to save credits.\
This page maps roles across Claude, ChatGPT, and Antigravity, and sets delegation and report rules.

Any vendor's model may delegate to any other vendor's model (for example, `gemini-helium` asking `hard-opus`, `math-fable`, or `gpt-6.3-astra`).\
Every substitute inherits the role's cost guard, approval limits, and review rules.

## Role map

ChatGPT sets effort with `reasoningEffort`:

| Role | Model | Effort |
|---|---|---|
| `Sonnet` | `gpt-6.1-terra` | `medium` |
| `hard-opus` | `gpt-6.2-sol` | `high` |
| `math-fable` | `gpt-6.3-astra` | `high` |

Antigravity sets effort with `thought_level`:

| Role | Model | Level |
|---|---|---|
| `Sonnet` | `gemini-helium` | `medium` |
| `hard-opus` | `gemini-4-neon` | `high` |
| `math-fable` | None | — |

- **No Gemini math substitute:** `gemini-helium` does not substitute for `math-fable` or `ASTRA`, even at `high` or `xhigh`.\
  Ask `claude-fable-5-2` or `gpt-6.3-astra` at `high`.
- **`Sonnet` (routine):** clear-spec implementation, dashboard, tests, docs, ops checks, PR prep, mechanical edits.
- **`hard-opus` (hard engineering):** ambiguous debugging, design decisions, code review, and irreversible or fleet-affecting planning outside math.
- **`math-fable` / `ASTRA` (math research):** new cuts, proof steps, judging a prune, survivor characterisation, [`FABLE_REVIEW.md`](FABLE_REVIEW.md), and anything changing or judging exclusions (caps, `enum_q.c` cuts, verifiers, certificates; full list in `AGENTS.md`).
- **Direct work:** if the main agent already matches the role and effort, work directly unless independent review is required; otherwise delegate without switching the main session's model.

## Limits and delegation rules

These limits apply to every row and every subagent in [`.claude/agents/`](../.claude/agents/).

- **Cost guard:** follows CVA `COST-GUARD` — on Wizard or Steward tier, auto-delegate routine lookup or mechanical work to a cheaper subagent and verify its claims against source (trivial edits excepted). Ask only when no cheaper subagent is available, the task needs your judgment, or delegation failed.
- **Approvals:** subagents never execute anything on the `APPROVAL-GATE` list.
- **Independence:** the author never reviews their own work, and a routine agent never certifies a proof step or prune.\
  Fable wrote items 6, 9, and 10 in [`FABLE_REVIEW.md`](FABLE_REVIEW.md), so use `hard-opus` or `ASTRA` to review them.
- **Launch:** announce agent, task, and reason in one line, then spawn in the foreground.\
  Give a full brief (subagents start cold: files, claim/bug, what was tried, expected output).\
  Keep follow-ups on the same subagent; keep mechanical edits, tests, and PR prep on the routine agent.
- **Spot-check:** before relaying, verify at least one `verified` claim and the highest-stakes claim against cited evidence; send failed claims back and tell Drew what was and was not spot-checked.\
  For math, spot-checking confirms cited evidence exists, not certification; relay verdict and gaps unchanged.
- **Safety fallback:** Claude 5.6 flags pisot math work; pin Claude 5.5 (`hard-opus-5-5`, Sonnet 5.5) and include the vocabulary note from `AGENTS.md` in briefs (never retry on a stronger or newer model):
  - Opus 5.6 -> Opus 5.5 (`hard-opus-5-5`).
  - Sonnet 5.6 -> Sonnet 5.5.
  - Fable -> Opus 5.5.

## Subagent report format

Every subagent returns the requested **result** first, followed by a `## Reasoning` record so the caller can verify claims.\
`hard-opus`, `hard-opus-5-5`, and `math-fable` in `.claude/agents/` include this contract (checked by `checks/test_agents_links.py`); copy it into the brief for any other subagent.

1. **Claims:** one numbered line per conclusion.
2. **Evidence:** file and line, command and output, or measured number for each claim.
3. **Confidence:** `verified` (checked directly), `inferred` (state which verified claims), or `guess` — never upgrade; relay unchanged.
4. **Rejected:** alternatives dropped and why (or "none considered").
5. **Not checked:** assumptions or skipped checks, and what would settle them.

- **Brevity and math:** keep non-math items to one line each.\
  Math proofs and derivations stay connected prose inside Claims and Evidence and use the README claim levels (`proven`, `computer-assisted`, `measured`, `unchecked`).
