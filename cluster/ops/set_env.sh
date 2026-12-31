#!/usr/bin/env bash
# Change one allowed setting in a running node's node.env, then restart its service.
#   set_env.sh <cluster...|all> KEY=VALUE [--dry-run] [--yes] [--skip-grace]
# Any setting may be changed: a name of capital letters, digits and underscores, and a value of letters, digits and . _ / : , @ % + = - only.
# Two settings are also checked: PISOT_JOBS_STAY_FOR_HELD_MIN (a whole number of minutes from 0 to 120, docs/JOBS.md "Held cells")
# and PISOT_ASTRA_WALK (python or fast, docs/ASTRA_WALK_FAST.md; read the steps there before setting fast).
# Running node: patient drain (as update.sh does), edit the one line, restart the service, read it back.
# Stopped node: refused. Start it first; a stopped machine has no node.env to edit.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
usage() { sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# Prints why KEY=VALUE may not be set, or nothing when it may.
# The line is written through a shell on the node, so a name or value with any other character is refused.
setting_problem() {   # setting_problem KEY VALUE
  case "$1" in
    ''|[!A-Z]*|*[!A-Z0-9_]*) echo "is not a setting name (capital letters, digits and underscores)"; return ;;
  esac
  case "$2" in
    *[!A-Za-z0-9._/:,@%+=-]*) echo "has a character that is not allowed in a value (letters, digits and . _ / : , @ % + = - only)"; return ;;
  esac
  case "$1" in
    PISOT_JOBS_STAY_FOR_HELD_MIN)
      case "$2" in ''|*[!0-9]*) echo "must be a whole number of minutes, 0 to 120"; return ;; esac
      { [ "${#2}" -le 3 ] && [ "$2" -le 120 ]; } || echo "must be 0 to 120 minutes" ;;
    PISOT_ASTRA_WALK)
      case "$2" in python|fast) ;; *) echo "must be python or fast (docs/ASTRA_WALK_FAST.md)" ;; esac ;;
  esac
}
# The file in the node's checkout that reads the setting. A node whose copy does not mention it has older code.
# A setting not listed here is not checked: make sure the node's code reads it.
code_file() {
  case "$1" in
    PISOT_JOBS_STAY_FOR_HELD_MIN) echo cluster/node/job_loop.py ;;
    PISOT_ASTRA_WALK) echo muse-resume/pipeline/walk_selection.py ;;
    PISOT_QCACHE_REUSE) echo muse-resume/pipeline/qcache_reuse.py ;;
  esac
}

KEY=""; VALUE=""; REST=()
for a in "$@"; do
  case "$a" in
    [A-Z]*=*) [ -z "$KEY" ] || { usage >&2; die "one setting at a time"; }
              KEY="${a%%=*}"; VALUE="${a#*=}" ;;
    *) REST+=("$a") ;;
  esac
done

do_set() {
  local st envf now got cf
  st="$(node_state)"
  case "$st" in
    running) ;;
    stopped) die "$CLUSTER: stopped; start it first (start.sh costs money), then run this again" ;;
    none|terminated) die "$CLUSTER: no node" ;;
    *) die "$CLUSTER: state is '$st'; try again when it is running" ;;
  esac
  if [ "$PROVIDER" = local ]; then envf='$HOME/.pisot/node.env'; else envf=/etc/pisot/node.env; fi
  now="$(node_ssh "$SUDO sed -n 's/^$KEY=//p' $envf | tail -n 1" 2>/dev/null)" || die "$CLUSTER: could not read $envf"
  now="${now//[$'\r\n ']/}"
  if [ "$now" = "$VALUE" ]; then say "$CLUSTER: $KEY is already $VALUE"; return 0; fi
  grace_guard "change its settings"
  cf="$(code_file "$KEY")"
  if [ -n "$cf" ] && ! node_ssh "grep -q -F $KEY $NODE_SRC/$cf" >/dev/null 2>&1; then
    warn "$CLUSTER: its code does not read $KEY yet, so the line does nothing until the node is updated (update.sh $CLUSTER)"
  fi
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] drain $CLUSTER, set $KEY=$VALUE in $envf (now: ${now:-not set}), restart the service"
    return 0
  fi
  confirm "$CLUSTER: set $KEY=$VALUE (now: ${now:-not set}) and restart its service?" || die "aborted"
  say "$CLUSTER: draining, then setting $KEY=$VALUE and restarting"
  drain_node patient
  if ! node_ssh "t=\$(mktemp) && $SUDO awk '!/^$KEY=/' $envf > \"\$t\" && echo '$KEY=$VALUE' >> \"\$t\" && $SUDO cp \"\$t\" $envf; rc=\$?; rm -f \"\$t\"; exit \$rc"; then
    warn "$CLUSTER: could not change $envf; starting the service again with its old settings"
    node_ssh "$SYSTEMCTL start pisot-node" || warn "$CLUSTER: that start failed too; check the node"
    die "$CLUSTER: $KEY was not changed"
  fi
  node_ssh "$SYSTEMCTL start pisot-node" || die "$CLUSTER: restart failed"
  notify node_action action=restart by="$(ops_by)" detail="set $KEY=$VALUE in node.env"
  wait_service 300 || die "$CLUSTER: service pisot-node is not active (check: journalctl -u pisot-node)"
  got="$(node_ssh "$SUDO sed -n 's/^$KEY=//p' $envf | tail -n 1" 2>/dev/null)"; got="${got//[$'\r\n ']/}"
  [ "$got" = "$VALUE" ] || die "$CLUSTER: node.env says '$got' after the change, not '$VALUE'"
  say "$CLUSTER: $KEY=$VALUE is set and the service is working."
  say "$CLUSTER: a redeploy rebuilds node.env from the cluster file, so add the same line to clusters/$CLUSTER.env to keep it."
}

parse_args ${REST[@]+"${REST[@]}"}
[ -n "$KEY" ] || { usage >&2; die "give one setting, KEY=VALUE"; }
problem="$(setting_problem "$KEY" "$VALUE")"
[ -z "$problem" ] || die "$KEY=$VALUE: $problem"
dispatch do_set
