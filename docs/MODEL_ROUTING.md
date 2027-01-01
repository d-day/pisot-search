# Model routing

*Future home: `pisot-lab`*

> [!NOTE]
> **TL;DR:** Four-tier court mapped across Claude, ChatGPT, and Gemini. Auto-delegate routine work; never certify a proof step on a routine model.

This page maps CVA's four tiers to concrete models for `pisot-search`, and sets project-specific delegation and report rules.
Any vendor's model may delegate to any other vendor's model; every substitute inherits the tier's cost guard, approval limits, and review rules.

## Tier matrix

ChatGPT sets effort with `reasoningEffort`; Antigravity sets effort with `thought_level`.

| Tier | Claude | ChatGPT | Gemini |
|---|---|---|---|
| **Wizards** | `fable` (fb 5.5) | `gpt-6.3-astra` (`high`) | — |
| **Stewards** | `opus-5-5` | `gpt-6.2-sol` (`high`) | `gemini-4-neon` (`high`) |
| **Smiths** | `Sonnet 5.5` | `gpt-6.1-terra` (`medium`) | `gemini-helium` (`medium`) |
| **Squires** | `Haiku` (`low`) | `mini` (`low`) | `flash` (`low`) |

- **No Gemini math substitute:** `gemini-helium` does not substitute for `fable` or `ASTRA`, even at `high` or `xhigh`; ask `claude-fable-5-2` or `gpt-6.3-astra` at `high`.
- **Wizards (math research):** New cuts, proof steps, judging a prune, survivor characterisation, [`FABLE_REVIEW.md`](FABLE_REVIEW.md), and anything changing or judging exclusions.
- **Stewards (orchestrate):** Ambiguous debugging, design decisions, code review, and irreversible or fleet-affecting planning outside math.
- **Smiths & Squires (implement / mechanical):** Clear-spec implementation, dashboard, tests, docs, ops checks, PR prep, and mechanical edits.

> [!WARNING]
> **SAFETY-FALLBACK:** Claude 5.6 flags pisot math work. Pin Claude 5.5 (`opus-5-5`, Sonnet 5.5) and include the vocabulary note from `AGENTS.md` in every brief (never retry on a stronger or newer model: Opus 5.6 -> `opus-5-5`, Sonnet 5.6 -> Sonnet 5.5, Fable -> `opus-5-5`).

## Helper briefs

Any vendor's model can take these jobs: tell the helper to read the brief first.

| Brief | For | Claude helper |
|---|---|---|
| [`math.md`](helpers/math.md) | Wizards | `fable` |
| [`hard-work.md`](helpers/hard-work.md) | Stewards | `opus` |
| Either | Retry after a safety stop | `opus-5-5` |

Older records and code messages use the earlier names: `math-fable` is `fable`, `hard-opus` is `opus`, and `hard-opus-5-5` is `opus-5-5`.

## Delegation limits

These limits apply to every row and every subagent in [`.claude/agents/`](../.claude/agents/).

- **Cost guard:** Follows CVA `COST-GUARD` — on Wizard or Steward tier, auto-delegate routine lookup or mechanical work to a cheaper subagent and verify its claims against source (trivial edits excepted). Ask only when no cheaper subagent is available, the task needs your judgment, or delegation failed.
- **Approvals:** Subagents never execute anything on the `APPROVAL-GATE` list.
- **Independence:** Authors never review their own work, and a routine agent never certifies a proof step or prune. Fable wrote items 6, 9, and 10 in [`FABLE_REVIEW.md`](FABLE_REVIEW.md), so use `opus` or `ASTRA` to review them.
- **Launch & spot-check:** Give a full brief (files, claim/bug, what was tried, expected output) and keep follow-ups on the same subagent. Before relaying, verify at least one `verified` claim plus the highest-stakes claim against cited evidence; relay math verdicts and gaps unchanged.

## Subagent report format

Every subagent returns the requested **result** first, followed by a `## Reasoning` record so the caller can verify claims.
The shared helper briefs, [`math.md`](helpers/math.md) and [`hard-work.md`](helpers/hard-work.md), include this contract (checked by `checks/test_agents_links.py`); copy it into the brief for any other subagent.

1. **Claims:** One numbered line per conclusion.
2. **Evidence:** File and line, command and output, or measured number for each claim.
3. **Confidence:** `verified` (checked directly), `inferred` (state which verified claims), or `guess` — never upgrade; relay unchanged.
4. **Rejected:** Alternatives dropped and why (or "none considered").
5. **Not checked:** Assumptions or skipped checks, and what would settle them.

- **Brevity and math:** Keep non-math items to one line each. Math proofs and derivations stay connected prose inside Claims and Evidence and use the README claim levels (`proven`, `computer-assisted`, `measured`, `unchecked`).
