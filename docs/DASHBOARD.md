# Dashboard

The dashboard (`docs/dashboard.html`) is the one page that shows what the fleet is doing and what it costs.\
This page explains the parts that decide what is shown for each cloud provider, and the safety rule that keeps running machines in view.

## Pills

A pill is a small rounded label.\
The dashboard has two kinds, and both belong to a provider.

* **Status pill:** one per provider in the header, such as `ORA: 1 of 3 running`.\
  A dot shows whether the provider's feed is live.
* **Node pill:** one per machine inside the provider's card, such as `E5 4c 100%` (name, vCPUs, CPU use).\
  A machine reads `off` until it publishes.

## Provider switches

The Providers switches (GCP, AWS, ORA, LOCAL) let you hide a provider you are not using, for example Oracle before it is set up.\
A switch hides the provider's card and its status pill.\
The node pills sit inside the card, so they go with it.

* **Saved on this device:** the choice is kept in the browser's `localStorage`.
* **One visit only:** `?disable=ora,aws` hides those providers for that visit and saves nothing.
* **Totals still count:** the totals, the sparkline, the heat map and its work marks include every provider, switched on or not.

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

## Checks

* **Safety rule:** `python3 analysis/test_dashboard_hidden.py` (also run by `make test-scripts`).
* **Switch wiring:** `python3 analysis/test_dashboard_providers.py`.
