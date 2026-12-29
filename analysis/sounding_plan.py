#!/usr/bin/env python3
"""Estimate a Sounding fleet run and check it against per-service caps.

Modelled cost only: slices x paths x measured seconds per path,
divided by cores, times the service rate. Caps are per service
(Google one cap, Amazon one across its nodes, Oracle its own).
A plan that exceeds a cap is reported, never silently trimmed.
"""
import argparse
import json


def estimate(slices, paths_per_slice, sec_per_path, cores, rate_per_hour):
    core_hours = slices * paths_per_slice * sec_per_path / 3600.0
    return {
        "slices": slices,
        "paths": slices * paths_per_slice,
        "core_hours": core_hours,
        "wall_hours": core_hours / max(cores, 1),
        "modelled_dollars": core_hours / max(cores, 1) * rate_per_hour
        if rate_per_hour else None,
        "basis": "modelled from measured sec/path; not billed",
    }


def check_caps(plan_by_service, caps):
    """Return {service: (modelled, cap, ok)}; missing cap means unchecked."""
    out = {}
    for service, plan in plan_by_service.items():
        cap = caps.get(service)
        modelled = plan["modelled_dollars"]
        out[service] = {
            "modelled_dollars": modelled,
            "cap_dollars": cap,
            "ok": None if (cap is None or modelled is None)
            else modelled <= cap,
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--slices", type=int, required=True)
    ap.add_argument("--paths-per-slice", type=int, default=2000)
    ap.add_argument("--sec-per-path", type=float, required=True,
                    help="measured on a comparable slice, not guessed")
    ap.add_argument("--cores", type=int, default=1)
    ap.add_argument("--rate-per-hour", type=float, default=0.0)
    ap.add_argument("--cap-dollars", type=float, default=None)
    args = ap.parse_args(argv)
    plan = estimate(args.slices, args.paths_per_slice, args.sec_per_path,
                    args.cores, args.rate_per_hour)
    plan["cap_check"] = check_caps(
        {"service": plan}, {"service": args.cap_dollars})["service"]
    print(json.dumps(plan, indent=2))
    return 0 if plan["cap_check"]["ok"] is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
