# Model routing

Use a routine model for everyday work to save credits.\
This page maps each role to its models across Claude, ChatGPT and Antigravity.

Any vendor's model may ask any other vendor's model as a subagent.\
For example, `gemini-helium` can ask `hard-opus`, `math-fable` or `gpt-6.3-astra`.\
Use whichever model fits the role and is available.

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

`gemini-helium` does not substitute for `math-fable` or `ASTRA`, even at `high` or `xhigh`.\
For Antigravity math research, ask `claude-fable-5-2` or `gpt-6.3-astra` at `high`.

Each row covers more than its short name suggests.

- **`Sonnet` row, routine work:** implementation from a clear spec, dashboard, tests, documentation, operations checks, pull request preparation and mechanical edits.
- **`hard-opus` row, difficult engineering, review and irreversible planning:** ambiguous debugging, design decisions, code review, and planning anything irreversible or fleet-affecting, outside mathematical research.
- **`math-fable` row, research and exclusions:** new cuts, proof steps, judging a prune, survivor characterisation and the items in [`FABLE_REVIEW.md`](FABLE_REVIEW.md).
  - **Anything that changes or judges what the search excludes** goes here, even when the file is code: caps and exclusions, cuts in `enum_q.c`, verifiers and certificates.
  - **The full list** is under "Mathematical research and review" in `AGENTS.md`.

Every substitute inherits the original role's cost guard, approval limits and review requirements.\
If the main agent already matches the role and effort, it may work directly unless independent review is required.\
Otherwise ask a matching subagent without switching the main session's model.

`ASTRA` is a qualified research agent for every `math-fable` assignment.\
It can take the assignment as a subagent or do the work directly when it is the main agent.\
Neither agent may independently review its own work.

## Limits on every row

The table says which model does which work.\
These limits apply to every row and the table cannot show them.

- **Cost guard:** a simple task that would use the `hard-opus` or `math-fable` row gets an `AskUserQuestion` box first.
  - **Skipped when** Drew names the model.
  - **Not asked** for tasks on the `hard-opus` or `math-fable` lists.
- **Independent review:** the author never reviews their own work.
  - **The routine agent** never certifies a proof step or prune.
- **Approvals:** subagents never do anything on the `APPROVAL-GATE` list, whatever their row.
- **Safety stops:** retry once on the previous revision, as set out under "Rules for delegated work" below.

`AGENTS.md` holds the short rules that apply to every session: who does what, the cost guard and the `math-fable` triggers.\
This page holds the longer rules for delegating and for what a subagent must return.\
The subagents are in [`.claude/agents/`](../.claude/agents/).

## Rules for delegated work

- **Say it in one line first:** name the chosen agent, task and reason.\
  Then spawn it in the foreground.
- **Give a full brief:** the subagent starts cold. Name the files, the claim or bug, what was already tried, and what to return.
- **One subagent per question.** Send follow-ups to the same one instead of starting a fresh one.
- **Mechanical work stays with the routine agent**, which edits, tests and opens the pull request.
- **The routine agent never certifies** a proof step or prune on its own and relays the research agent's verdict and gaps unchanged.
- **Spot-check before relaying.** Re-check at least one `verified` claim and the highest-stakes claim against the files yourself, using the evidence the subagent cited. A claim that fails goes back to the subagent. Tell Drew which claims were spot-checked and which were not.
  - **Mathematics:** the spot-check confirms that the cited evidence exists and says what the claim says. It is not a certification.
- **Independence:** Fable wrote items 6, 9 and 10 in [`FABLE_REVIEW.md`](FABLE_REVIEW.md), so `math-fable` cannot be their independent reviewer. Use `hard-opus` or ASTRA.
- **Safety stops:** retry the same task once on the previous revision of the model, with the vocabulary note at the top of `AGENTS.md` in the brief. Never retry on a stronger model or a newer revision.
  - **Opus 5.6:** retry on Opus 5.5 (subagent `hard-opus-5-5`).
  - **Sonnet 5.6:** retry on Sonnet 5.5. The main session cannot switch itself, so it asks Drew to switch.
  - **Fable:** no earlier revision; retry on Opus 5.5.

## Subagent reports: result plus structured reasoning

A subagent returns two things: the **result** that was asked for, and a **reasoning record** that lets the main session check it. A bare answer is not enough, because Sonnet relays the verdict and cannot tell a verified claim from a guess.

- **Built into the agents.** `hard-opus`, `hard-opus-5-5` and `math-fable` carry this rule in their own files (`.claude/agents/`), so the brief need not repeat it. For any other agent type, copy this section into the brief: a subagent starts cold and does not read `AGENTS.md`.
- **Result first.** The output asked for, in the shape asked for, before any reasoning.
- **Then a `## Reasoning` section with these five parts, in this order:**
  1. **Claims.** Each conclusion as one numbered line.
  2. **Evidence.** For each claim, the file and line, command and output, or measured number behind it.
  3. **Confidence.** For each claim, one of `verified` (checked directly, evidence shown), `inferred` (follows from verified claims, say which) or `guess`.
  4. **Rejected.** Alternatives considered and why each was dropped. Write "none considered" if so.
  5. **Not checked.** What was assumed or skipped, and what would settle it.
- **No upgrading.** A claim is not `verified` because it sounds right. The main session passes the confidence levels on to Drew unchanged.
- **Keep it short.** One line per item. This is a record to check, not a narrative of the work.
- **Mathematics:** a proof or derivation keeps its connected prose inside the claims and evidence parts. See the exception under "Writing" in `AGENTS.md`.
  - **Confidence scale:** for mathematical claims use the README's claim levels (`proven`, `computer-assisted`, `measured`, or `unchecked`) instead of `verified`, `inferred` and `guess`.
