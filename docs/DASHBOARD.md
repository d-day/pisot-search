# Dashboard

The dashboard (`docs/dashboard.html`) is the one page that shows what the fleet is doing and what it costs.\
This page explains the parts that decide what is shown for each cloud provider, and the safety rule that keeps running machines in view.

## Pills

A pill is a small rounded label.\

* **Status pill:** one per provider, drawn as a small ringed initial in the orchestrator bar at the top right: `G`, `A`, `O` (ORA, every Oracle node) and `L` (LOCAL).\
  Its corner dot shows whether the provider's feed is live.\
  Its ring is a CPU gauge: a dim track in the provider's colour, with a bright arc from 12 o'clock clockwise that is that provider's `cpu_pct` (a full circle is 100%).\
  A stale or offline feed shows a bare track.\
  Hovering it shows the full status, such as `AWS: live · feed 0s old · CPU 35% · 1/3 up (32 vCPUs)`.\
  LOCAL always stands and reads offline while the PC is idle; only its switch hides it.
There are no provider cards.\
Per-provider totals (session/total cost, hours, cap bar, throughput, working-on, idle warning, node chips) were removed; the Nodes list and the cost KPI carry what remains.

## Work the harness did not start

A node can be busy with a program somebody started by hand, such as a Lean build.\
The harness has no task for it, so the page used to call the node idle.\
Now it says the node is working on something it does not know about.

* **What the page shows:** `unmanaged · 15 cores` in the Nodes list. The sparkline legend shows no such word; it keeps the CPU figure.\
  The cost figure does not call that node idle.\
  The Bench & ETA projection leaves those cores out of its vCPUs.
* **Where the number comes from:** `unmanaged_activity.py` compares the whole machine's CPU time with the CPU time of the node's own service (`pisot-node.service`).\
  The difference, per second, is the number of cores used by anything else.\
  Steal time is left out, so a busy neighbour on a shared cloud host does not count.
* **Idle needs a still CPU:** the page says "idle" only when the node's CPU is under 2% of the whole machine.\
  At 2% or more, with no task of the harness and no measured unmanaged number, the Nodes list says `unmanaged · ~N cores`.\
  The `~` marks a guess: the CPU share times the vCPUs.\
  A measured number from the node always wins over the guess.
* **When it turns on and off:** on after the last 2 minutes average at least 1 core, or 5% of the machine if that is more.\
  Off after the last 5 minutes average under half of that.\
  A short program does not flicker the page.
* **When it says nothing:** the feed reports `unknown` when the node's own service cannot be told from other work.\
  That happens off cgroup v2, and for any service not named `pisot*.service` (for example the local PC under WSL without systemd).\
  Setting `PISOT_HARNESS_CGROUP` in `node.env` names the cgroup by hand.
* **What it does not tell you:** what the program is, how far it has got, what it costs, or whether it counts toward anything.\
  It carries no program names, paths or command lines, because the feed is public.\
  Watch-only runs were removed (`#818`); start work inside the harness with `job.py start <id> --program ... --code ...` (`docs/JOBS.md`, "Program jobs").
* **What it does not change:** when a node powers off, the budget cap, and the cost ledger's labels.\
  A node running unmanaged work can still power itself off at the end of its grace period.
* **Tests:** `analysis/test_unmanaged_activity.py` (the measurement, with fake kernel files) and `analysis/test_dashboard_unmanaged.py` (what the page says).

## Provider switches

The Providers switches (GCP, AWS, ORA, LOCAL) let you hide a provider you are not using, for example Oracle before it is set up.\
A switch hides the provider's status pill.

* **Saved on this device:** the choice is kept in the browser's `localStorage`.
* **One visit only:** `?disable=ora,aws` hides those providers for that visit and saves nothing.
* **Totals still count:** the totals, the heat map and its work marks include every provider, switched on or not.\
  The sparkline draws the nodes of the providers switched on.
* **Oracle starts on when an Oracle machine exists:** there is one Oracle switch, ORA, for every Oracle node.\
  The page reads the live node list, `status_fleet.json`, and switches ORA on if an Oracle node there has a machine, running or stopped.
  * **Flex nodes:** one with no machine has state `none` and does not count; with a machine it counts like any other.
  * **No file:** if it cannot be read, or lists no such node, ORA starts off.
  * **Old names:** `oracle`, `oci`, `ora-small`, `ora-big`, `big` and a saved `orb` all mean ORA, in a `?disable=` link and in a saved setting.
  * **Running:** ORA also switches itself on, with no banner, once any Oracle node runs, and stays on for the visit.\
    Switching one on by hand also keeps it on.
  * **Never saved:** this default is not written down; only your own switch changes are.

## Running compute is never hidden

A machine that is up costs money whether or not anyone is looking at it.\
So the page does not let a running provider stay hidden.

* **What happens:** if a provider is switched off while it is running, the page switches it back on.\
  If you switched it off by hand during this visit, a red banner names the provider and says why, and stays until you press Dismiss.\
  A provider that was off from the start (ORA with no Oracle machine in `status_fleet.json`, or a choice saved earlier) comes back on quietly.
* **What counts as running:** a live feed, or a node that a fresh orchestrator file lists as `running` ([ORCHESTRATOR.md](ORCHESTRATOR.md)).\
  A stale feed or an old orchestrator file does not count.
* **When a switch works again:** once the provider has stopped, switching it off sticks.
* **Where it lives:** `unhideRunningProviders` in `docs/dashboard.html`, called on every render.

If you add anything per provider (a pill, marker or list), either leave it out of the switches or cover it in `unhideRunningProviders` and in `analysis/test_dashboard_hidden.py`.

## Job queue timeline

On desktop the neutral **Jobs** button sits in the right-hand control cluster, left of the piece-queue pills.\
On a phone the queue pills sit right of **GRID** and **Jobs** spans the full width below, with queued, running and done counts.
It opens a floating timeline over the grid; the grid itself never moves.

* **Next:** queued jobs in feed order (`state: "on"` with no active node), with position, priority, proof/test kind, scope, eligible nodes, budget, waiting age and purpose.
* **Running:** jobs with an active node, when any.
* **Recent:** the six newest ended jobs (`done` or `stopped`), each expandable to the `what`, `learn` and `series` it was started with.
* **Parked is not queued:** stopped jobs are counted in the footer and the empty-queue note, never listed as next.
* **How far back:** only what `status_jobs.json` still holds (its `done_limit` newest `done` jobs, and the `stopped` ones).\
  The file has no finish time, so a recent row shows the start time. Feed age and staleness are shown in the panel.
* **Refresh and absence:** read every 60 s; without the file the button stays and the panel says the feed is unavailable.
* **Where it lives:** `jobsTimelineState` and `renderJobsTimeline` in `docs/dashboard.html`.

## The header and the orchestrator bar

The header holds the page title, the view tabs, the heartbeat and, filling the rest of the row, the orchestrator bar.\
The orchestrator is the small always-on machine whose watchdog restarts preempted nodes ([ORCHESTRATOR.md](ORCHESTRATOR.md)).

* **The bar's line:** only what needs a look: nodes up (`1/6 up`), parked nodes, alerts, a watchdog that is not running, and a feed that has gone old.\
  The orchestrator's own name, shape and last check are in the bar's tooltip and at the top of the Nodes list.\
  Spend is not repeated there: the cost KPI has it.
* **Heartbeat:** the ring beats whenever a source that drives the system publishes something newer than it has shown.\
  The sources are every node feed and the orchestrator's file, which counts as live for 5 of its own check intervals.\
  The number beside it is the time since the last beat.
* **Steady beats:** a live pulse's beat plays 1.2 s after the pulse was sent (`TICK_BEHIND_MS`), so a slow link that delivers pulses in bunches still gives one beat a second.\
  The figures are not held back. A pulse later than 1.2 s beats when it arrives, so a real stall still shows.\
  `pisotBeats` in the browser console counts beats `played`, `late` and `skipped` (less than 0.9 s after the last).\
  Check: `python3 analysis/test_dashboard_steady_beats.py`.
* **Provider dots:** the status pills, one per provider switched on (see Pills above).
* **Pulsing dots:** a live dot pulses like the ring, once for each publish of its own feed.\
  That covers the corner dot on each provider pill and the orchestrator bar's dot.\
  A stale or offline dot stays still. `analysis/test_dashboard_beats.py` checks it.
* **Nodes:** opens a list under the header with one row per node the orchestrator lists.
  * **Cells:** provider, state, spend, why it is parked and its frozen disks.
  * **Spend:** the best figure there is, in this order.\
    A cloud's own per-node figure (Google's one machine, AWS by the node tag) is shown as `$x` with no mark.\
    Days the cloud does not name are shared out by each day's modelled machine time, so a figure with any such day says `$x (est.)`; the tooltip says how much of it is the cloud's own.
  * **Spend, last resort:** the node's own modelled total (hours on x its hourly rate), frozen at its feed's last publish, also `$x (est.)`.\
    The first two come from `billed_by_node` in `status_cost.json`; the tooltip says which days they cover and how much fell outside them.
  * **With a feed:** a node that has its own feed also shows its CPU, cost per hour and current task.
  * **Parked reason:** short (`stop.sh`, `self: budget cap`); hover it for the marker's full text.
  * **Frozen disks:** the last cell, described in "Frozen disks in the Nodes list" below.
  * **Layout:** the rows share one grid, so each column is only as wide as its widest entry.
  * **Narrow card:** the cells wrap instead of lining up in columns.
  * **Buttons:** there are none in the rows.
  * **ORCH:** the orchestrator's own machine (the always-free micro) is a list of its own below the compute rows, with the tag `ORCH`.\
    It has no provider switch and is not a compute row, and it says `free` where the others show spend.\
    It reads its own feed (`status_oci_free_micro.json`); while the orchestrator's file is fresh the row says `running`, because that file comes from the same machine.
  * **Disk:** a live row ends in `disk used/total GB`, read by the node itself (`watch_status.py`, field `disk`, GB of 2^30 bytes) once a minute.\
    It is a measurement, so a stopped node shows none, and it turns amber at 85% full.\
    The smallest and largest size per cloud are in `docs/disks.json`; set `PISOT_DISK_PATH` to measure a disk other than the one holding the watcher.
* **No refresh button:** the bar redraws with the rest of the page each time it polls. `Nodes` is its only button; `analysis/test_dashboard_orchbar.py` checks that.

## Frozen disks in the Nodes list

A frozen disk is a snapshot, or a similar copy, that keeps billing while nothing runs.\
The last cell of each node's row shows the ones made from that node, so what it costs to keep them sits beside the node.

* **What it shows:** `🧊 3`, `28.65/160 GB` and `≤$1.43/mo`.\
  That is how many there are, the data they hold out of the size they were made at, and the monthly cost of holding that data.
* **Where it comes from:** `docs/disks.json` (`disks.frozen` and `disks.rates`), which the page reads every few minutes.\
  A disk counts under its `source_node`, wherever it is stored.
* **`≤` before a cost:** the figure is at most the bill.\
  AWS bills only the blocks a snapshot adds to its chain, and the size AWS reports is the whole snapshot.
* **Not read yet:** a disk with no `stored_gb` shows `≤30 GB` and `held not read`, and no cost.
* **No rate:** the data held still shows, and the cost does not.
* **Hover:** one line per disk, with its data, its cost and a note when its keep-until is `undecided`.
* **Size:** the cell is a fixed `15.5em`, the last column of the shared grid, so no other cell loses its place.
* **Gigabytes:** the clouds' own, where 1 GB is `2^30` bytes. Disk sizes and prices use the same unit.

### Keeping the figures current

The sizes and rates are written into `docs/disks.json`.\
They are only as new as the day they were read, which the hover shows.

* **Read them:** `python3 cluster/ops/disk_sizes.py`, in WSL where the cloud tools and the private id file are.\
  It lists and describes snapshots, which is free, and matches each one to its alias by the id file.\
  It prints no id and writes nothing.
* **Record them:** add `--write`, then run `make check-fleet`.
* **Rates:** `disks.rates` in `docs/disks.json`, each with its source and the day it was read.\
  Change them by hand when a cloud changes its price.
* **Checked:** `make check-fleet` fails on a missing rate, a stored size above the disk's size, or a stored size with no date.\
  It only warns about a disk whose data has not been read.
* **Tests:** `analysis/test_dashboard_frozen.py` (what the page draws), `cluster/ops/test_disk_sizes.py` (the reader, against a fake cloud) and `checks/test_nodes.py` (the checks).

## Flex node colours

Each Oracle flex node has one colour, picked from `FLEX_PALETTE` by its name, so it stays the same across reloads.

* **Where it shows:** the heat-map squares, the marks under a row, the job rows of a test, the activity chart and the Nodes list tags.
* **Legend:** a square with the node's number, such as `1` for `O-FLEX-1`, dimmed while the node is not live. Entries appear as `status_fleet.json` names the nodes.
* **More than seven flex nodes:** the palette has seven colours, so some would repeat; the number still tells them apart.
* **Tests:** `analysis/test_dashboard_flex.py`.

## Node activity sparkline

The sparkline draws one line per node over its last 60 samples.\
It shows CPU use by default; the `Throughput` button switches it to nodes searched per second.

* **Legend:** every node of each provider switched on, by machine name, such as `aws-east1 96%`.\
  A node that is not live reads `off`; one that is live but neither searching nor busy reads `idle`.\
  The legend never says `unmanaged`; a node busy outside the harness shows its CPU figure like any other.
  All providers sit on one line (wrapping only on a phone).
* **Drawing:** at the real pixel width and height of the chart box, redrawn when either changes, so nothing is scaled.\
  The chart runs edge to edge of its card and has no title; the `CPU %` / `Throughput` buttons float at its top left.\
  Axes read `0`, half and full; the left edge says how long ago the oldest sample is.
* **Quiet:** when nothing is running anywhere, the whole card (buttons, chart and legend) is hidden.\
  A node counts as running when it is live and either has harness work or CPU at or above the 2% idle line.\
  The card comes back, with its line, as soon as one node runs. It follows the live state, not the last 60 samples, so it goes the moment the cluster stops.
* **Idle lines:** a node that never leaves the idle floor is drawn thin and faint, and is named in the legend only.
* **Busy lines:** two pixels wide, with a dot at the newest sample.\
  Up to five are named at their right end; more are left to the legend and hover.
* **Hover:** a crosshair and a tooltip list every busy node's value at that sample.\
  Under a mouse the drawing is held still; leaving it catches up at once.
* **Saved on this device:** the choice of CPU or throughput is kept in `localStorage`.
* **Where the samples come from:** each feed's `history`, which `watch_status.py` writes with `ts`, `nps` and `cpu` every 30 s.
* **Live end:** the right end of a live node's line follows the newest pulse, so it moves every second between samples.\
  The CPU figure is the node's average over the last 10 s, so the end moves smoothly rather than jumping.

## One row for every t

The heat map draws a row for each t (half-degree).\
The proof's rows and each test run's rows are drawn by the same function, so a change to a row shows up in both.

* **Where it lives:** `heatRowHtml` in `docs/dashboard.html` puts a row together: label, 14 cells, percentage.
* **A view:** each kind of row has a view that says which cells it shows, which nodes are working for it, and its own marks.\
  The proof is one view and each test run is another.
* **Node marks:** one per node that is online and whose box is on, in a fixed order, lit only for nodes working for that row's view.\
  The rule for test runs is in [TEST_RUNS.md](TEST_RUNS.md), "The shared visuals".
* **A new kind of row:** add a view and call `heatRowHtml`; do not copy the row markup.
* **Sampled cells:** a run whose `stages.json` says `sampled: true` (`analysis/sampler_feed.py`) draws its cells as dots, active or done, never solid.\\
  The page reads the flag in `isSampledRun`; a sampled cell is evidence about tree size, not coverage, and `analysis/test_dashboard_sampled.py` checks it.

## Simulator

The simulator plays each kind of test run on the dashboard from made-up data.\
You can watch the page do its work without starting a machine.

Its bar sits under the coverage heat map: the `Simulator` switch, a menu of the nine kinds of run, a speed menu, a `failure` switch, then `Play`, `Pause` and `Reset`.\
The switch starts off; while it is off the controls are greyed out and the page shows the real fleet.

![The simulator panel with its switch off: the controls are greyed out](assets/dashboard-simulator-off.png)

Turning the switch on stops the page reading any feed.\
A yellow `SIMULATED` banner shows the whole time, so a screenshot cannot be taken for a real run.

Turning it off puts the real feeds back and reads them again at once.\
An address ending in `?simulate` starts with the switch on.

![A simulated search of the t=11 row on three machines](assets/dashboard-simulator-search.png)

A simulated self-test that fails: one cell turns red, and the machine is parked.

![A simulated power-on self-test that fails](assets/dashboard-simulator-self-test-failed.png)

* **Switch:** `Simulator`, off until you turn it on.\
  Nothing below works while it is off.
* **Menu and Play:** the menu lists the nine kinds of test run; `Play` plays the one picked, from start to end, and draws it with the page's own code.\
  While a run plays, `Play` reads `Replay` and starts it again.
* **Search:** a plain test of the whole t=11 row on three machines that share one list of cells, with a 2 s split timer (the box is labelled `Test`).
* **Smoke:** the whole t=9 row on one worker, about a minute of work.
* **Benchmark:** four of the largest cells on eight workers.
* **Verification:** the whole t=10 row on eight workers.
* **Recheck:** saved certificates for t=9 and t=10 checked again, one group at a time.
* **Survivors:** the checker run on the 220 candidates left in t=10: short walk, LLL, long walk, final check.
* **Program:** a five-step gate program: build, search t=8, one parity cell, checksums, sanitizers.
* **Watched:** a long program started by hand, watched from outside: time, CPU, memory and progress, with no cells.
* **Self-test:** the power-on self-test of a machine, over t=8 and t=9, shown in slow motion.
* **Failure:** a switch.\
  With it on, each run ends badly in its own way: a failed certificate group, an undecided candidate, a failed step, a program that exits with code 3, or a self-test cell that disagrees.
* **Speed, Pause, Reset:** speed is ×0.5 to ×4 on top of each run's own pace; Pause freezes the run; Reset empties the page.

### Where the numbers come from

The cells are the ones the watcher really enumerates for the run.\
The page draws them exactly as it draws a real run.

Sizes come from `docs/SMOKE_TESTS.md` where it has them: about 150,000 nodes a second for each worker, 9.41M nodes for t=9, about 105M for t=10, and the four benchmark cells.

* **Guessed:** certificate sizes in a recheck, how a watched program's memory and disk move, and the t=11 survivor count.
* **No money:** cost stays at `$0.00`, because the repository has no price to use and a made-up one would look real.
* **Proof rows:** rows t=8 to t=11 are drawn as done, as the committed ledger has them.\
  Nothing else of the proof is simulated.
* **No steals:** a steal is a machine taking over another's lapsed lease, which needs a dead machine, so no run shows one.
* **The orchestrator bar:** it follows the run.\
  Machines the run does not use read as parked, and a machine that fails its self-test reads `powered itself off: self-test failed`.

### How it is built

* **`docs/dashboard_sim.js`:** builds the feeds and the bar: the switch, the menu and the buttons.\
  The page loads it on every visit, but it does nothing until the switch is on.
* **`docs/dashboard.html`:** about 40 lines, mostly styles: the switch, a place for the buttons, and a `simTick` that sets the feeds in place of the network poll while the switch is on.
* **Reads and sends nothing:** it does no `fetch`, opens no socket and touches no browser storage.
* **Same code as a real run:** the feeds go through `render()` like any other, so a change to a box shows up in the simulator too.

## When the page redraws

The page redraws about once a second, as node pulses arrive, and polls the feeds less often.
A redraw that ran while a poll was still on its way drew what the page had, and the layout jumped.

* **First visit:** the page holds its redraws until the first poll has landed.\
  Before, three redraws filled the page in steps (`1180`, `1660`, `1957`, `2324` px) and the content moved each time.
* **Back from the background:** the page holds its redraws until a fresh poll has landed.\
  Before, it drew the minutes-old feeds first (every feed reads as dead, so the test box and banners vanished and the page shrank by about a screen) and drew them back when the poll landed.
* **The rest of the time:** a poll in flight changes nothing.\
  Ages and pulses keep moving as before.
* **A hung network:** the hold ends after `HOLD_MAX_MS` (8 s), so the page never freezes on a poll that does not return.
* **Code:** `holdRender()` in `docs/dashboard.html`, read by `uiTick` and `scheduleRender`.

The page is blank until the first poll lands, so the first poll must be short. On a slow link each round trip counts.

* **Asked for together:** `pollFull()` asks for every file at once; no request waits for another's answer.
* **Started early:** the `earlyFeeds` script at the top of the page sends the first poll's requests while the rest of the page is still downloading.\
  `fetchOpt()` uses each of those answers once, and only within `EARLY_MAX_MS` (10 s).
* **Adding a feed:** add it to the `earlyFeeds` list too. `analysis/test_dashboard_parallel.py` fails if the two differ.

### One reply from the relay

When the relay has snapshots switched on, one request (`GET /snapshot`) brings all the status files, the job list included, compressed.

* **When:** the first poll, a return from the background, and each read of the job list. Other polls stay with the bucket, where an unchanged file costs nothing.
* **Switched on by the relay:** it says `{"snapshot": true}` on its WebSocket, and the page keeps its address for the next load. A first visit still asks the bucket.
* **Fallback:** a relay that fails, or takes more than `SNAP_MS` (2.5 s), is skipped and every file comes from the bucket. A file it leaves out is asked for directly.
* **Counters:** `__earlyFeeds.relayed` and `__earlyFeeds.direct` in the browser console; `snapshots` in the relay's `GET /stats`.
* **Check:** `python3 analysis/test_dashboard_snapshot.py`.

## Ticking actions

Each node sends a pulse every 1 s (`PISOT_STATUS_INTERVAL`). Every action in it carries the exact time the worker logged it (`ts`, to the millisecond).

* **Playback:** the page shows an action `TICK_BEHIND_MS` (1.2 s) after it happened, so actions that arrived together still tick one by one, and nodes working in parallel tick in parallel.
* **What ticks:** the action's emoji hops in the event line, and appears in the node's slot beside its `t` row. The slot's tooltip gives the exact time.
* **Clocks:** times are read on each node's own clock. The page corrects for the difference with the quickest of the last 30 pulses.
* **Bursts:** a pulse carries the last 8 actions, or up to 24 when they all happened in the last 2 s (`PULSE_BURST` in `watch_status.py`). Above about 24 actions a second per node, some do not tick; the counts stay right.
* **Piece-queue work:** `pieces.json` holds counts only, so those actions raise the counts but do not tick.
* **Check:** `python3 analysis/test_dashboard_ticks.py`.

## Intro page

The intro (`docs/intro.html`) is a seven-step visual tour for someone new to the project.\
It explains the question, the grid, why a plain sweep is too expensive, the exclusions that cut it down, and where the search stands.

The `▶ Tutorial` button in the header opens it.\
The explorer has no header tab; the heat-map box links to it.

* **Header button:** it pulses until the tutorial has been taken, then goes quiet (outlined, no pulse).\
  It pulses again when the tutorial was revised (`TOUR_REV`) or more rows are certified than at the last visit.\
  There is no pop-up; the button is the only prompt.
* **Taken:** a click on the button, or the last step's `Open the dashboard` link (`dashboard.html?toured`).\
  The note is kept in the browser (`pisotTourSeenV1`); the intro page keeps nothing itself.\
  `?tour` forces the pulsing look and `?notour` the quiet one.
* **Short label:** the button is kept small so the orchestrator bar stays on one line.
* **Steps:** `Why Pisot?`, `The question`, `The grid`, `The sweep`, `AI at work`, `The detail` and `Where we are`.\
  A step can be linked, such as `intro.html#4`.
* **Grid:** drawn the way the exclusion explorer draws it, from the same data (`docs/exclusion_library.json`).\
  It has no hover or click detail for a cell.\
  Step 5 replays its timeline as a quick montage.\
  Step 6 gives one tile per find (who, how big, saving, status).\
  Step 7 adds the certified rows (`docs/certified_rows.json`).
* **Step 1:** explains Pisot numbers through the golden ratio, with a power slider.\
  The numbers are computed in the page; the build test checks the three other examples.
* **L=1 column:** step 3 draws it as plain squares, with the square of the known degree-38 polynomial marked ★.\
  It is not part of the 560 searched squares, so later steps hide it.
* **One screen:** each step is meant to fit without scrolling (the stage ends by about 700 px on a 1290 × 728 window).\
  The notes and claims sit in a drop-down in the header, and there is no footer.\
  Steps 4 and 7 put their result and cost boxes in the left column.
* **Fixed grid:** steps 3, 4 and 5 share one space above the grid (a goal box, the clock, the collection).\
  Rows have the same height with or without the `L=1` column, so the grid does not move between them.
* **Collection:** step 5 shows one box: the count and the current find on top, the model slots and buttons below.\
  A slot shows `? ? ?` until the replay reaches that model's first find, then stays lit.\
  Two spare `+` slots are left for future finds.\
  The project's scope rule (the squares past degree 37) is not a find, so steps 5 and 6 leave it out.
* **Stepping:** on step 5 the `◀` and `▶` buttons move one find at a time and pause the replay.
* **Step 6:** the find that closes no grid square (the `L=1` column) is drawn as a column on the left of its mini-map.
* **Next button:** on step 4 the first press starts the search; after that it moves on.
* **Fixed buttons:** the stage has one minimum height, and `Back` and `Next` sit at the foot of the left column.\
  They are in the same place on all seven steps; the last step adds `Open the dashboard →` beside `Start over`.
* **Standard size:** step 3 (`The grid`) sets the stage height, `615px`, and every step is held to it.\
  A step whose text runs longer grows the stage and moves the buttons, so shorten the text.\
  `test_every_step_has_step_threes_size_and_button_place` measures all seven steps in a real browser.
* **Step 5 button:** the first `Show me the advances` press plays the advances; the next press moves on.
* **Roots:** step 2 plots the roots of the trace −1 and trace −2 polynomials.\
  They are computed at build time from the recurrence in `docs/Pisot-family-conjecture.md` and checked against the recorded values.
* **Numbers:** the cost figures are read at build time from `ETA_ROWS`, `ROOT_CAP_KEEP`, `etaSpeed` and `etaBurn` in `docs/dashboard.html`.\
  The first-design figure (`10²¹` nodes at `t = 17`) and its 25–30× growth come from `muse-resume/pipeline/README.md`.\
  The degrees 16, 38, 72, 122 and 188 come from the table in `README.md`.
* **Illustration:** step 4's green is not the real search state, and the page says so.\
  Step 7 is the real one.
* **Savings:** only two exclusions have a documented time or money figure (the root caps and the root-coordinate proposal).\
  The other cards say that no saving was measured.
* **Query:** `?end` jumps the sweep to its end, `?k=6` starts the step 5 montage at find 6 (the last).
* **Built by:** `python3 analysis/exclusion_library/build_library.py`, with the explorer.\
  `--check` fails when a source changed and the page was not rebuilt.

## Checks

* **Intro page:** `python3 analysis/test_exclusion_library.py` (class `IntroPage`).
* **Tutorial button:** `python3 analysis/test_dashboard_tour.py` (also run by `make test-scripts`).
* **GitHub logo and tollbooth button:** `python3 analysis/test_dashboard_tollbooth.py`. The 🚧 button opens `docs/tollbooth.html` in a panel (a new tab on a narrow screen); see `docs/CI.md`, "tollbooth".
* **Simulator:** `python3 analysis/test_dashboard_sim.py` (also run by `make test-scripts`).\
  It checks the cells and feed keys against `watch_status.py`, draws all nine kinds of run with and without a failure through the real page, and checks that the switch starts off, greys the controls out and gives no feed until it is on.
* **Redraw hold:** `python3 analysis/test_dashboard_hold.py` (also run by `make test-scripts`).\
  It plays the first visit, a return from the background, a poll in flight mid-visit and a hung poll through the page's own timing code.
* **Scroll hold:** `python3 analysis/test_dashboard_scrollhold.py` (also run by `make test-scripts`).\
  It plays a swipe, its coasting, a relay pulse and a finger that never lifts through the page's own timing code, and checks that `#heatGrid` and `#testBoxes` are rewritten only when their HTML changed.
* **Safety rule:** `python3 analysis/test_dashboard_hidden.py` (also run by `make test-scripts`).
* **Row marks:** `python3 analysis/test_dashboard_markers.py`.
* **Switch wiring:** `python3 analysis/test_dashboard_providers.py`.
* **Oracle default:** `python3 analysis/test_dashboard_oradefault.py`.
* **ORA group and totals:** `python3 analysis/test_dashboard_ora.py` (also run by `make test-scripts`).
* **Orchestrator bar and Nodes list:** `python3 analysis/test_dashboard_orchbar.py`.
* **Job queue timeline:** `python3 analysis/test_dashboard_jobs.py`.
* **ORCH list:** `python3 analysis/test_dashboard_orchnode.py` (also run by `make test-scripts`).
* **Spend label:** `python3 analysis/test_dashboard_spent.py`.
* **Disk figure:** `python3 analysis/test_dashboard_orchdisk.py`; the watcher side is in `analysis/test_watch_speed.py`.
* **Powering off:** `python3 analysis/test_dashboard_poweringoff.py`. A node's last upload before it powers itself off carries `powering_off`; the Nodes list then reads `powering off` instead of the cloud's slower `running`.
* **Grace:** `python3 analysis/test_dashboard_poweringoff.py` also covers it. A node waiting out its grace period carries `grace_until` (epoch seconds) in its feed, or `grace_stay` while a `stay_up` file pauses it. The Nodes list then reads `grace 0:32` and counts down by itself each second; a passed deadline, a silent feed or `powering off` hides it.\
  `job.py status` reads the orchestrator's feed, which sees node reports once a round (`ORCH_CHECK_SEC`, default `120 s`), so it misses many `45 s` grace periods or shows `GRACE over?`.\
  The dashboard reads the node's own pulse and is the live countdown.
