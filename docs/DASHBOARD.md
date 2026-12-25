# Dashboard

The live dashboard (`docs/dashboard.html`) is the single view of fleet status, search progress, test runs, and spend.\
This guide explains its UI elements, provider visibility safeguards, unmanaged-CPU detection, and built-in simulator.

## Terms

These UI and system names appear throughout the sections below.

| Term | Meaning |
| :--- | :--- |
| Pill | Small rounded status badge for a cloud provider (in the header) or an individual node (inside a provider card). |
| Unmanaged activity | CPU work on a node started outside `pisot-node.service` (such as a manual build). |
| Orchestrator | Small always-on machine watching cloud nodes and restarting preempted ones ([`docs/ORCHESTRATOR.md`](ORCHESTRATOR.md)). |
| Heat map row | One row per half-degree `t` showing all 14 `L` columns and completion percentage. |

## Pills and provider cards

Two kinds of pills summarize fleet health at a glance, while each provider card breaks down work and cost into four cells.

| Element | Location & example | What it shows |
| :--- | :--- | :--- |
| Status pill | Top-right orchestrator bar: `G`, `A`, `OS` (`ORA-SMALL`), `OB` (`ORA-BIG`), `L` (`LOCAL`) | Corner dot shows live feed; hover shows full status (e.g. `AWS: live · feed 0s old · 1/3 up (32 vCPUs)`). `LOCAL` stays visible as offline when idle unless switched off. |
| Node pill | Inside each provider card: `E5 4c 100%` (name, vCPUs, CPU) | Reads `off` until publishing (`PC off` for `LOCAL`). |
| Card cell: `Throughput` | Top left | Nodes searched per second right now. |
| Card cell: `Session Cost` | Top right | Session spend, idle burn (`⚠ idle $0.34/h`) or `⚙ unmanaged activity`, and session hours. |
| Card cell: `Working on` | Bottom left | Active task count and first task name (not finished counts, since every cluster holds the full ledger). |
| Card cell: `Total Cost` | Bottom right | Cumulative spend, total hours, and cap progress bar. |

## Work the harness did not start

When someone runs a manual job (like a Lean build) on a node, the dashboard flags it as unmanaged activity instead of idle.

Because the feed is public, it omits program names, paths, and command lines.\
To track a manual job properly, attach a watch-only run ([`docs/TEST_RUNS.md`](TEST_RUNS.md), "Watch a program the harness did not start").

| Aspect | Behaviour |
| :--- | :--- |
| Page display | Amber `⚙ unmanaged activity · 15 cores` replaces the red idle warning; `Working on` and sparkline legend show `unmanaged`; node is excluded from idle burn and Bench & ETA vCPUs. |
| Measurement (`unmanaged_activity.py`) | Subtracts `pisot-node.service` CPU time from whole-machine CPU time (excluding steal time). |
| Fallback estimate | Idle requires `< 2%` whole-machine CPU; at `>= 2%` with no harness task and no cgroup measurement, displays `~N cores` (`~` marks CPU% × vCPUs; measured values always win). |
| Hysteresis | Turns on when 2-min average `>= max(1 core, 5% of machine)`; turns off when 5-min average falls below half that. |
| When `unknown` | Reported off cgroup v2 or for services not named `pisot*.service` (e.g. WSL without `systemd`); override via `PISOT_HARNESS_CGROUP` in `node.env`. |
| Unchanged behaviour | Does not alter idle poweroff timers, budget caps, or cost-ledger labels. |
| Tests | `analysis/test_unmanaged_activity.py` and `analysis/test_dashboard_unmanaged.py`. |

## Provider switches and visibility safety

Provider switches (`GCP`, `AWS`, `ORA`, `LOCAL`) let you hide unused clouds, while a safety check guarantees running compute is never hidden.\
Any new per-provider UI element must either ignore switches or be covered by `unhideRunningProviders` and `analysis/test_dashboard_hidden.py`.

| Rule | Behaviour |
| :--- | :--- |
| Persistence | Saved in browser `localStorage`; `?disable=ora,aws` hides clouds for one visit without saving. |
| Totals & map | Fleet totals, heat map, and work marks always include every provider; sparklines draw switched-on providers. |
| Oracle default | `ORA-SMALL` and `ORA-BIG` start off on page load, switch on quietly for the visit when a node runs (or when toggled manually), and never save that default. |
| Auto-unhide (`unhideRunningProviders`) | If a provider is live (fresh feed or fresh orchestrator `running` state), it switches back on automatically; hiding a running provider manually shows a red dismissible banner explaining why. |
| Re-hiding | Switching a provider off sticks once its machines stop (stale feeds do not force unhide). |

## Header and orchestrator bar

The header combines page title, view tabs, heartbeat, and the orchestrator bar across the top row.

| Control | Function |
| :--- | :--- |
| Bar summary | Shows only actionable state: nodes up (`1/6 up`), parked nodes, alerts, stopped watchdog, or stale feed; tooltip shows orchestrator host/shape/check time (spend stays on the cost card). |
| Provider dots | Status pills for every enabled provider. |
| `Nodes` drawer | Expands one row per orchestrator node with state, CPU, `$/h`, task, park reason, copyable `start.sh` button (for parked nodes with cluster files), and `→ card` jump button that scrolls and flashes the node pill. |
| `Refresh` | Immediately refetches `status_orchestrator.json`. |

## Node activity sparkline

The sparkline plots the last 60 samples per enabled node from each feed's `history` (`ts`, `nps`, `cpu` written by `watch_status.py`).

| Feature | Detail |
| :--- | :--- |
| Metric toggle | Defaults to CPU%; `Throughput` switches to nodes/sec (choice saved in `localStorage`). |
| Legend labels | Shows each node's value (e.g. `aws-east1 96%`), or `off`, `idle`, or `unmanaged`. |

## One row for every `t`

`heatRowHtml` in `docs/dashboard.html` renders both proof and test-run rows from a shared view (label, 14 cells, percentage) so styling stays identical.

Node marks appear in fixed order, lit only for nodes working on that view, with a saved `only working nodes' marks` toggle ([`docs/TEST_RUNS.md`](TEST_RUNS.md)); add new row types via a view, not copied markup.

## Simulator

The built-in simulator plays all nine test-run types from synthetic feeds through `render()` without starting nodes or touching network/storage.

Its control bar sits beneath the heat map (`Simulator`, run menu, speed `×0.5..×4`, `failure`, `Play`/`Replay`, `Pause`, `Reset`; `?simulate` enables it).\
A yellow `SIMULATED` banner stays visible whenever active so screenshots cannot be mistaken for live runs.

![The simulator panel with its switch off: the controls are greyed out](assets/dashboard-simulator-off.png)

*Screenshots were captured before the simulator bar switched to a dropdown menu under the heat map.*

![A simulated search of the t=11 row on three machines](assets/dashboard-simulator-search.png)

![A simulated power-on self-test that fails](assets/dashboard-simulator-self-test-failed.png)

### Simulated run types

| Mode | Scenario simulated | Failure mode (`failure` switch on) |
| :--- | :--- | :--- |
| `Search` | Whole `t=11` row across 3 nodes sharing a queue, 2 s split timer (`Test` box). | — |
| `Smoke` | Whole `t=9` row on 1 worker (~1 min). | — |
| `Benchmark` | 4 largest cells on 8 workers. | — |
| `Verification` | Whole `t=10` row on 8 workers. | — |
| `Recheck` | Saved certificates for `t=9..10` checked group by group. | Failed certificate group. |
| `Survivors` | Checker run on 220 `t=10` survivors (short walk, LLL, long walk, final). | Undecided candidate. |
| `Program` | 5-step gate (build, search `t=8`, parity cell, checksums, sanitizers). | Failed step. |
| `Watched` | Hand-started program watched from outside (time, CPU, RAM, progress; no cells). | Exits with code `3`. |
| `Self-test` | Power-on self-test over `t=8..9` in slow motion. | Disagreeing cell parks node (`powered itself off: self-test failed`). |

### Data sources and architecture

| Aspect | Detail |
| :--- | :--- |
| Numbers | Exact enumerated cells and sizes from [`docs/SMOKE_TESTS.md`](SMOKE_TESTS.md) (~150k nodes/s/worker, 9.41M at `t=9`, ~105M at `t=10`); certificate sizes, watched memory/disk, and `t=11` survivors are guessed. |
| Cost & proof state | Cost stays `$0.00` (no fake prices); `t=8..11` proof rows show done from ledger; no lease steals simulated; orchestrator bar tracks run state. |
| Code | `docs/dashboard_sim.js` generates feeds and bar UI; ~40 lines in `docs/dashboard.html` hook `simTick` into `render()` with zero network or storage calls. |

## Automated checks

Run these unit tests after editing `docs/dashboard.html` or `docs/dashboard_sim.js`.

| Check | Command | Scope |
| :--- | :--- | :--- |
| Simulator | `python3 analysis/test_dashboard_sim.py` (`make test-scripts`) | Verifies cells, feed keys, all 9 modes pass/fail, and default-off isolation. |
| Visibility safety | `python3 analysis/test_dashboard_hidden.py` (`make test-scripts`) | Verifies `unhideRunningProviders` never hides running nodes. |
| Row marks | `python3 analysis/test_dashboard_markers.py` | Verifies per-row working node markers. |
| Provider switches | `python3 analysis/test_dashboard_providers.py` | Verifies switch wiring. |
| Oracle default | `python3 analysis/test_dashboard_oradefault.py` | Verifies Oracle boxes default off and auto-enable on live nodes. |
| Orchestrator bar | `python3 analysis/test_dashboard_orchbar.py` | Verifies header bar and `Nodes` list rendering. |
