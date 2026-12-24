# Dashboard

The dashboard (`docs/dashboard.html`) is the one page that shows what the fleet is doing and what it costs.\
This page explains the parts that decide what is shown for each cloud provider, and the safety rule that keeps running machines in view.

## Pills

A pill is a small rounded label.\
The dashboard has two kinds, and both belong to a provider.

* **Status pill:** one per provider, five across on a row under the header (GCP, AWS, ORA-SMALL, ORA-BIG, LOCAL), such as `ORA-SMALL: LIVE · 12s`.\
  A dot shows whether the provider's feed is live.\
  LOCAL always stands and reads `LOCAL: Offline` while the PC is idle; only its switch hides it.
* **Node pill:** one per machine inside the provider's card, such as `E5 4c 100%` (name, vCPUs, CPU use).\
  A machine reads `off` until it publishes.
  Every provider has one, LOCAL included (`PC off` until the PC publishes).

## What a provider card shows

A card has four cells, two per row.

* **Throughput:** nodes searched per second now.
* **Session Cost:** spend this session, then the idle burn (`⚠ idle $0.34/h`, nodes up but doing no work) and the session hours.\
  A node using CPU the harness did not start shows `⚙ unmanaged activity` instead (see below).
* **Working on:** the tasks this cluster is running now (`3 tasks`, then the first one's name).\
  It is not a finished count, because every cluster holds the same copy of the finished ledger.
* **Total Cost:** spend over every session, with the total hours below and a bar against the cap.

## Work the harness did not start

A node can be busy with a program somebody started by hand, such as a Lean build.\
The harness has no task for it, so the page used to call the node idle.\
Now it says the node is working on something it does not know about.

* **What the page shows:** an amber `⚙ unmanaged activity · 15 cores` where the red idle warning would be, `unmanaged · 15 cores` under "Working on", and the same words in the sparkline legend.\
  The cost figure does not call that node idle.\
  The Bench & ETA projection leaves those cores out of its vCPUs.
* **Where the number comes from:** `unmanaged_activity.py` compares the whole machine's CPU time with the CPU time of the node's own service (`pisot-node.service`).\
  The difference, per second, is the number of cores used by anything else.\
  Steal time is left out, so a busy neighbour on a shared cloud host does not count.
* **Idle needs a still CPU:** the page says "idle" only when the node's CPU is under 2% of the whole machine.\
  At 2% or more, with no task of the harness and no measured unmanaged number, the card says `⚙ unmanaged activity · ~N cores`.\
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
  To follow such a program, give it a box with a watch-only run (`docs/TEST_RUNS.md`, "Watch a program the harness did not start").
* **What it does not change:** when a node powers off, the budget cap, and the cost ledger's labels.\
  A node running unmanaged work can still power itself off at the end of its grace period.
* **Tests:** `analysis/test_unmanaged_activity.py` (the measurement, with fake kernel files) and `analysis/test_dashboard_unmanaged.py` (what the page says).

## Provider switches

The Providers switches (GCP, AWS, ORA, LOCAL) let you hide a provider you are not using, for example Oracle before it is set up.\
A switch hides the provider's card and its status pill.\
The node pills sit inside the card, so they go with it.

* **Saved on this device:** the choice is kept in the browser's `localStorage`.
* **One visit only:** `?disable=ora,aws` hides those providers for that visit and saves nothing.
* **Totals still count:** the totals, the sparkline, the heat map and its work marks include every provider, switched on or not.
* **Oracle config:** the page reads `status_oci_config.json` (written by `oci_burst.sh`, see [ORACLE.md](ORACLE.md)).\
  It labels the Oracle group in use (`Oracle config: ORA-BIG`) and switches the other Oracle box off for that visit, without saving it.\
  Switch that box on by hand to see it anyway.

## Running compute is never hidden

A machine that is up costs money whether or not anyone is looking at it.\
So the page does not let a running provider stay hidden.

* **What happens:** if a provider is switched off while it is running, the page switches it back on.\
  A red banner names the provider and says why.\
  The banner stays until you press Dismiss.
* **What counts as running:** a live feed, or a node that a fresh orchestrator file lists as `running` ([ORCHESTRATOR.md](ORCHESTRATOR.md)).\
  A stale feed or an old orchestrator file does not count.
* **When a switch works again:** once the provider has stopped, switching it off sticks.
* **Where it lives:** `unhideRunningProviders` in `docs/dashboard.html`, called on every render.

If you add anything per provider (a card, pill, marker or list), either leave it out of the switches or cover it in `unhideRunningProviders` and in `analysis/test_dashboard_hidden.py`.

## One row for every t

The heat map draws a row for each t (half-degree).\
The proof's rows and each test run's rows are drawn by the same function, so a change to a row shows up in both.

* **Where it lives:** `heatRowHtml` in `docs/dashboard.html` puts a row together: label, 14 cells, percentage.
* **A view:** each kind of row has a view that says which cells it shows, which nodes are working for it, and its own marks.\
  The proof is one view and each test run is another.
* **Node marks:** one per node whose box is on, in a fixed order, lit only for nodes working for that row's view.\
  The tick box "only working nodes' marks" draws only the lit ones (kept in `localStorage`).\
  The rule for test runs is in [TEST_RUNS.md](TEST_RUNS.md), "The shared visuals".
* **A new kind of row:** add a view and call `heatRowHtml`; do not copy the row markup.

## Checks

* **Safety rule:** `python3 analysis/test_dashboard_hidden.py` (also run by `make test-scripts`).
* **Row marks:** `python3 analysis/test_dashboard_markers.py`.
* **Switch wiring:** `python3 analysis/test_dashboard_providers.py`.
