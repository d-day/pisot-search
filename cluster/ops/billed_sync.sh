#!/bin/bash
# Fetch what AWS, Google and (if set up) Oracle billed and publish the daily totals for the dashboard.
# Run it once a day (docs/BILLED_COST.md). Every setting is private and lives in
# ~/.config/pisot/billed.env, never in git:
#
#   BILLED_PUBLISH_URI=s3://<status bucket>/status_billed.json    (required)
#   PISOT_GCP_BILLING_TABLE=<project>.<dataset>.gcp_billing_export_v1_<id>   (Google; optional)
#   PISOT_GCP_PROJECT=<project id>          (count only this Google project; optional)
#   PISOT_OCI_TENANCY=ocid1.tenancy.oc1..…  (also total Oracle usage; optional)
#   PISOT_OCI_PROFILE=DEFAULT               (profile in ~/.oci/config for it; optional)
#   OCI_AUTH=instance_principal             (use Oracle instance principal instead of ~/.oci/config; optional)
#   BILLED_CAPS="aws=200 gcp=300 oci=300"    (limits to show on the dashboard; optional)
#   BILLED_SINCE=2026-12-01                 (first day to total; optional)
#   COST_PUBLISH_URI=s3://<status bucket>/status_cost.json   (also publish the cost ledger's summary; optional,
#   COST_LEDGER_URI=s3://<status bucket>/cost                 needs both; the name must be status_*.json, the only
#                                                             public pattern. docs/COST_LEDGER.md)
#
# aws and gcloud/bq must be on PATH or in the usual places. Cost Explorer costs about a cent a
# request and cost.py never asks it twice in an hour. Pass --dry-run to print the summary only.
set -u
export PATH="$HOME/google-cloud-sdk/bin:$HOME/.local/bin:$PATH"
CONF="${PISOT_BILLED_ENV:-$HOME/.config/pisot/billed.env}"
if [ -f "$CONF" ]; then set -a; . "$CONF"; set +a; fi
: "${BILLED_PUBLISH_URI:?set BILLED_PUBLISH_URI in $CONF}"
HERE="$(cd "$(dirname "$0")" && pwd)"
args=(--publish "$BILLED_PUBLISH_URI" --run)
[ -n "${BILLED_SINCE:-}" ] && args+=(--since "$BILLED_SINCE")
for c in ${BILLED_CAPS:-}; do args+=(--cap "$c"); done
python3 "$HERE/../cost.py" sync "${args[@]}" "$@"
rc=$?
# The ledger's summary, for the dashboard's cost card. Off unless both settings are given;
# a dry run writes nothing. A failure here fails the run, so the timer shows it.
if [ -n "${COST_PUBLISH_URI:-}" ] && [ -n "${COST_LEDGER_URI:-}" ]; then
  case " $* " in
    *" --dry-run "*) ;;
    *) python3 "$HERE/../cost.py" report --uri "$COST_LEDGER_URI" --json --publish "$COST_PUBLISH_URI" --billed-uri "$BILLED_PUBLISH_URI" >/dev/null \
         || { echo "billed_sync: could not publish the cost summary to $COST_PUBLISH_URI" >&2; rc=1; } ;;
  esac
else
  # Not an error (the summary is optional), but never silent: the dashboard's per-node figures come from it and
  # go stale without it. A message, not a failure, so a host that does not publish it keeps a green timer.
  echo "billed_sync: cost summary NOT published (status_cost.json will go stale): set COST_PUBLISH_URI and COST_LEDGER_URI in $CONF" >&2
fi
exit $rc
