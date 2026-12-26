# Height-map prototype

A parked prototype: the dashboard's coverage grid, lifted out of the page as a 3D height map.
It is not linked from the dashboard, the tour or the README.

## What it does

- **Starts flat:** it opens as the dashboard's own grid, then tips up and each square rises by its search work.
- **Real data:** caps, colours and labels are read from `docs/dashboard.html`; rows `t=8` to `13` use measured node counts from the ledger.
- **Estimates:** rows `t=14` to `17` are labelled estimates from the dashboard's cost model.

## Run it

```
python3 analysis/exclusion_library/prototypes/build_heightmap.py
```

Then open `analysis/exclusion_library/prototypes/heightmap.html` in a browser. It is a single file.

## Not done

Making it replace the dashboard's heat map needs the live parts: node colours, selection, tooltips, test-run boxes and the simulator.
