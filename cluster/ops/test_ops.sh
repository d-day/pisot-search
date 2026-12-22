#!/usr/bin/env bash
# Offline test of the ops scripts: aws, gcloud, ssh, scp and sleep are replaced by stubs
# that log their calls, so nothing touches a real account or machine.
#   bash cluster/ops/test_ops.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin" "$T/home"
cp "$HERE"/*.sh "$T/ops/"; mkdir -p "$T/cluster"; ln -s "$T/ops" "$T/cluster/ops" 2>/dev/null
LOG="$T/calls.log"; : > "$LOG"; echo none > "$T/state"
DATA_SUM="$(printf data | sha256sum | awk '{print $1}')"

cat > "$T/bin/aws" <<STUB
#!/bin/bash
echo "aws \$*" >> "$LOG"
st() { cat "$T/state"; }
case "\$*" in
  *"get-parameter"*) echo ami-test ;;
  *"describe-spot-price-history"*) echo "0.40 us-east-1a" ;;
  *"run-instances"*) echo running > "$T/state"; echo i-test ;;
  *"start-instances"*) echo running > "$T/state" ;;
  *"stop-instances"*) echo stopped > "$T/state" ;;
  *"terminate-instances"*) echo none > "$T/state" ;;
  *"describe-instances"*"--filters"*) [ "\$(st)" = none ] || echo i-test ;;
  *"State.Name"*) st ;;
  *"PublicIpAddress"*) echo 1.2.3.4 ;;
  *"SpotInstanceRequestId"*) echo sir-test ;;
esac
STUB
cat > "$T/bin/gcloud" <<STUB
#!/bin/bash
echo "gcloud \$*" >> "$LOG"
case "\$*" in
  *"compute ssh"*) shift; while [ "\$1" != --command ] && [ \$# -gt 0 ]; do shift; done; exec "$T/bin/ssh" "\$2" ;;
  *"compute scp"*) printf data > "\${@: -1}" ;;
  *"instances describe"*) case "\$(cat "$T/state")" in none) exit 1 ;; running) echo RUNNING ;; stopped) echo TERMINATED ;; esac ;;
  *"instances create"*) echo running > "$T/state" ;;
  *"instances start"*) echo running > "$T/state" ;;
  *"instances stop"*) echo stopped > "$T/state" ;;
  *"instances delete"*) echo none > "$T/state" ;;
esac
STUB
cat > "$T/bin/ssh" <<STUB
#!/bin/bash
cmd="\${@: -1}"; echo "ssh \$cmd" >> "$LOG"
case "\$cmd" in
  *"is-active pisot-node"*) [ -f "$T/inactive" ] && echo inactive || echo active ;;
  *sha256sum*) echo "$DATA_SUM  /tmp/x" ;;
  *journalctl*) echo "[update] up to date at abc1234" ;;
esac
exit 0
STUB
cat > "$T/bin/scp" <<STUB
#!/bin/bash
echo "scp \$*" >> "$LOG"; printf data > "\${@: -1}"
STUB
cat > "$T/bin/systemctl" <<STUB
#!/bin/bash
echo "systemctl \$*" >> "$LOG"
case "\$*" in
  *show-environment*) exit 0 ;;
  *is-active*) if [ "\$(cat "$T/lstate")" = active ]; then echo active; else echo inactive; exit 3; fi ;;
  *" cat "*) [ "\$(cat "$T/lstate")" != none ] || exit 1 ;;
  *" start"*) echo active > "$T/lstate"
     # a worker on a test run writes its cell list first
     if [ -f "$T/home/.pisot/test.env" ] && [ -f "$T/home/.config/systemd/user/pisot-node.service.d/test-run.conf" ]; then
       id="\$(sed -n 's/^PISOT_SPECULATIVE_RUN_ID=//p' "$T/home/.pisot/test.env")"; d="$T/home/.pisot/data/speculative/\$id"
       mkdir -p "\$d"; echo '{"cells": [["A",11,0,2],["A",11,0,3]]}' > "\$d/run.json"
     fi ;;
  *" stop"*) echo inactive > "$T/lstate" ;;
  *disable*) echo none > "$T/lstate" ;;
esac
exit 0
STUB
cat > "$T/bin/journalctl" <<STUB
#!/bin/bash
echo "[update] up to date at abc1234"
STUB
echo none > "$T/lstate"
printf '#!/bin/bash\nexit 0\n' > "$T/bin/sleep"
chmod +x "$T/bin/"*

cat > "$T/ops/clusters/t-aws.env" <<EOF2
PROVIDER=aws
AWS_REGION=us-east-1
AWS_INSTANCE_TYPE=c7i.8xlarge
AWS_KEY_NAME=k
AWS_SECURITY_GROUP=sg-1
AWS_INSTANCE_PROFILE=prof
AWS_SSH_KEY=/dev/null
ARCHIVE_DIR=$T/arch
PISOT_T_MIN=12
PISOT_S3_QUEUE=s3://bucket/queue
EOF2
# a tiny source repo for the local provider to clone
S="$T/srcrepo"; mkdir -p "$S/cluster/node"
cp "$HERE/../node/pisot-node.user.service" "$S/cluster/node/"
printf '#!/bin/bash\nmkdir -p "$(dirname "$0")/../muse-resume/pipeline"; touch "$(dirname "$0")/../muse-resume/pipeline/enum_q"; chmod +x "$(dirname "$0")/../muse-resume/pipeline/enum_q"\n' > "$S/cluster/build_linux.sh"
(cd "$S" && git init -q -b main && git -c user.email=t@t -c user.name=t add -A && git -c user.email=t@t -c user.name=t commit -q -m init)
cat > "$T/ops/clusters/t-local.env" <<EOF2
PROVIDER=local
PISOT_REPO_URL=file://$S
PISOT_REF=main
PISOT_WORKERS=2
ARCHIVE_DIR=$T/arch
EOF2
cat > "$T/ops/clusters/t-gcp.env" <<EOF2
PROVIDER=gcp
GCP_PROJECT=proj
GCP_ZONE=us-central1-a
GCP_INSTANCE=node1
GCP_MACHINE_TYPE=c4-highcpu-32
GCP_SCOPES=storage-rw
ARCHIVE_DIR=$T/arch
PISOT_SHARD=0/4
EOF2

PASS=0; FAIL=0
check() { # check "name" command...
  local n="$1"; shift
  if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; fi
}
ops() { PATH="$T/bin:$PATH" HOME="$T/home" bash "$T/ops/$1" "${@:2}" 2>&1; }
logged() { grep -q -- "$1" "$LOG"; }
not_logged() { ! grep -q -- "$1" "$LOG"; }
reset() { : > "$LOG"; }

# --- deploy (AWS) ---
out="$(ops deploy.sh t-aws --yes)"; echo "$out" | tail -3
check "deploy creates a persistent Spot instance" logged 'SpotInstanceType=persistent,InstanceInterruptionBehavior=stop'
check "deploy sets stop-on-shutdown"            logged 'instance-initiated-shutdown-behavior stop'
check "deploy tags the cluster"                 logged 'pisot-cluster'
check "deploy ends working"                     grep -q 't-aws: working' <<<"$out"
out="$(ops deploy.sh t-aws --yes)"
check "deploy refuses when a node exists"       grep -q 'already exists' <<<"$out"
out="$(ops deploy.sh t-aws t-gcp --yes)"
check "deploy takes one cluster only"           grep -q 'one cluster at a time' <<<"$out"

# --- stop / start / update ---
reset; out="$(ops stop.sh t-aws)"
check "stop drains with SIGUSR1 first"          logged 'kill --kill-whom=main -s USR1 pisot-node'
check "stop then powers off"                    logged 'stop-instances'
check "stop reports stopped"                    grep -q 'stopped' <<<"$out"
reset; out="$(ops stop.sh t-aws)"
check "stop on a stopped node is a no-op"       not_logged 'stop-instances'
reset; out="$(ops update.sh t-aws)"
check "update on a stopped node does nothing"   grep -q 'update itself the next time' <<<"$out"
check "update on a stopped node makes no change" not_logged 'start-instances'
reset; out="$(ops start.sh t-aws)"
check "start starts the instance"               logged 'start-instances'
check "start shows the update line"             grep -q 'up to date at abc1234' <<<"$out"
reset; out="$(ops update.sh t-aws)"
check "update drains then restarts the service" logged 'systemctl start pisot-node'
check "update drains first"                     logged 'USR1'
reset; ops update.sh t-aws --check >/dev/null
check "update --check runs the checker only"    logged 'update.sh --check'
check "update --check does not restart"         not_logged 'systemctl start pisot-node'
reset; ops update.sh t-aws --force --yes >/dev/null
check "update --force passes --force"           logged 'update.sh --force'
reset; ops stop.sh t-aws --now >/dev/null
check "stop --now skips the patient drain"      not_logged 'USR1'
check "stop --now still stops the service"      logged 'systemctl stop pisot-node'

# --- several clusters at once ---
echo none > "$T/state"; reset
out="$(ops start.sh t-aws t-gcp)"
check "several clusters need --yes"             grep -q 'need --yes' <<<"$out"

# --- teardown ---
echo running > "$T/state"; reset
out="$(ops teardown.sh t-aws --yes)"; echo "$out" | tail -4
check "teardown archives before deleting"       bash -c "ls '$T/arch'/t-aws-*.tgz >/dev/null 2>&1"
check "teardown verifies a checksum file"       bash -c "ls '$T/arch'/t-aws-*.tgz.sha256 >/dev/null 2>&1"
check "teardown cancels the Spot request"       logged 'cancel-spot-instance-requests'
check "teardown terminates"                     logged 'terminate-instances'
check "cancel comes before terminate"           bash -c "[ \$(grep -n cancel-spot '$LOG' | cut -d: -f1) -lt \$(grep -n terminate-instances '$LOG' | cut -d: -f1) ]"
echo stopped > "$T/state"; reset
out="$(ops teardown.sh t-aws --yes)"
check "teardown starts a stopped node to read it" logged 'start-instances'
echo running > "$T/state"; reset
out="$(ops teardown.sh t-aws --no-archive --yes)"
check "teardown --no-archive skips the tarball" not_logged 'tar -C'

# --- GCP + dry-run ---
echo none > "$T/state"; reset
out="$(ops deploy.sh t-gcp --yes --dry-run)"; echo "$out" | tail -3
check "gcp deploy builds a Spot/STOP create"    grep -q 'provisioning-model=SPOT' <<<"$out"
check "dry-run runs no create"                  not_logged 'instances create'
echo none > "$T/state"; reset
out="$(ops deploy.sh t-gcp --yes)"
check "gcp deploy creates the instance"         logged 'instances create node1'
reset; out="$(ops stop.sh t-gcp)"
check "gcp stop uses gcloud stop"               logged 'instances stop node1'
echo running > "$T/state"; reset
out="$(ops teardown.sh t-gcp --yes --dry-run)"
check "dry-run teardown deletes nothing"        not_logged 'instances delete'
check "dry-run teardown does not stop anything" not_logged 'instances stop'

# --- local provider (this machine, user-level service) ---
reset; out="$(ops deploy.sh t-local --yes)"; echo "$out" | tail -4
check "local deploy writes node.env with paths"   grep -q "PISOT_DATA=$T/home/.pisot/data" "$T/home/.pisot/node.env"
check "local deploy never powers off"             grep -q 'PISOT_POWEROFF_WHEN_DONE=0' "$T/home/.pisot/node.env"
check "local deploy clones and builds"            test -x "$T/home/.pisot/src/muse-resume/pipeline/enum_q"
check "local deploy installs the user unit"       test -f "$T/home/.config/systemd/user/pisot-node.service"
check "local deploy starts it"                     logged 'systemctl --user start --no-block pisot-node'
check "local deploy does not enable auto-start"   not_logged 'systemctl --user enable'
check "local deploy ends working"                 grep -q 't-local: working' <<<"$out"
out="$(ops deploy.sh t-local --yes)"
check "local deploy refuses a second time"        grep -q 'already exists' <<<"$out"
reset; ops stop.sh t-local >/dev/null
check "local stop drains with USR1 (no sudo)"     logged 'systemctl --user kill --kill-whom=main -s USR1 pisot-node'
check "local stop uses no sudo"                   not_logged 'sudo'
reset; out="$(ops start.sh t-local)"
check "local start starts the user service"       logged 'systemctl --user start --no-block pisot-node'
reset; ops update.sh t-local >/dev/null
check "local update restarts the user service"    logged 'systemctl --user start pisot-node'

# --- test runs on the local node ---
L="$T/home/.pisot"; OV="$L/test.env"; DROP="$T/home/.config/systemd/user/pisot-node.service.d/test-run.conf"
RD="$L/data/speculative/t11-x"; mkdir -p "$T/node"; printf '#!/bin/bash\necho "update $PISOT_SRC $PISOT_REF" >> "%s"\n' "$LOG" > "$T/node/update.sh"
out="$(ops test.sh t-aws start --t 11)"
check "test.sh refuses a cloud node"              grep -q 'only runs on this machine' <<<"$out"
out="$(ops test.sh t-local start --t 11)"
check "test.sh refuses a running node"            grep -q 'stop it first' <<<"$out"
ops stop.sh t-local >/dev/null; cp "$L/node.env" "$T/node.env.before"
out="$(ops test.sh t-local start --t 11)"
check "test.sh refuses code without test runs"    grep -q 'too old for test runs' <<<"$out"
check "...and leaves no test settings behind"     test ! -e "$OV" -a ! -e "$DROP"
mkdir -p "$L/src/cluster/node" "$L/src/muse-resume/pipeline"
echo PISOT_SPECULATIVE_RUN_ID > "$L/src/cluster/node/run.sh"; echo --test-run > "$L/src/muse-resume/pipeline/worker.py"
for bad in "--t x" "--t 12-11" "--t 11 --kind proof" "--t 11 --run-id a/b" "--t 11 --workers 0" "--t 11 --by a;b"; do
  out="$(ops test.sh t-local start $bad)"; check "test.sh rejects $bad" bash -c "grep -q ^error <<<'$out' && test ! -e '$OV'"
done
reset; out="$(ops test.sh t-local start --t 11 --dry-run)"
check "test.sh --dry-run changes nothing"         bash -c "! grep -q ' start' '$LOG' && test ! -e '$OV'"
reset; out="$(ops test.sh t-local start --t 11 --run-id t11-x --by Drew --workers 3)"; echo "$out" | tail -2
check "test.sh updates the node's code first"     logged "update $L/src main"
check "test.sh writes a speculative run"          bash -c "grep -q '^PISOT_MODE=speculative$' '$OV' && grep -q '^PISOT_SPECULATIVE_RUN_ID=t11-x$' '$OV' && grep -q '^PISOT_T_MIN=11$' '$OV' && grep -q '^PISOT_T_MAX=11$' '$OV'"
check "test.sh labels it"                         bash -c "grep -q '^PISOT_TEST_KIND=verification$' '$OV' && grep -q '^PISOT_TEST_BY=Drew$' '$OV'"
check "test.sh runs alone by default"             grep -q '^PISOT_TEST_SHARED=0$' "$OV"
check "test.sh never powers off or holds"         bash -c "grep -q '^PISOT_POWEROFF_WHEN_DONE=0$' '$OV' && grep -q '^PISOT_POWEROFF_WHEN_IDLE=0$' '$OV' && grep -q '^PISOT_HOLD=0$' '$OV'"
check "test.sh sets the worker count once"        test "$(grep -c '^PISOT_WORKERS=' "$OV")$(grep '^PISOT_WORKERS=' "$OV")" = 1PISOT_WORKERS=3
check "test settings are private"                 test "$(stat -c %a "$OV")" = 600
check "test settings override through systemd"    grep -q "^EnvironmentFile=$OV$" "$DROP"
check "test.sh reports the run"                   grep -q 'speculative/t11-x' <<<"$out"
out="$(ops test.sh t-local start --t 11 --run-id other)"
check "a second start is refused"                 grep -q 't11-x is still set up' <<<"$out"
echo '{"case":"A","t":11,"delta":0,"L":2}' > "$RD/results.jsonl"; ops stop.sh t-local >/dev/null
out="$(ops test.sh t-local wait)"; rc=$?
check "wait fails if the run did not complete"    bash -c "[ $rc != 0 ] && grep -q '1/2 cells' <<<'$out'"
echo '{"case":"A","t":11,"delta":0,"L":3}' >> "$RD/results.jsonl"
out="$(ops test.sh t-local wait)"; rc=$?
check "wait ends when every cell is done"         bash -c "[ $rc = 0 ] && grep -q 't11-x: complete' <<<'$out'"
ops start.sh t-local >/dev/null; reset; out="$(ops test.sh t-local end)"
check "end drains the run"                        logged 'USR1 pisot-node'
check "end removes the test settings"             test ! -e "$OV" -a ! -e "$DROP"
check "end keeps the results"                     test -s "$RD/results.jsonl"
check "end leaves node.env as it was"             cmp -s "$L/node.env" "$T/node.env.before"
check "node.env is private"                       test "$(stat -c %a "$L/node.env")" = 600
reset; out="$(ops test.sh t-local end)"
check "end without a run touches nothing"         bash -c "grep -q 'nothing to end' <<<'$out' && ! grep -q -e USR1 -e ' stop' '$LOG'"
reset; out="$(ops teardown.sh t-local --yes)"
check "local teardown archives data"              bash -c "ls '$T/arch'/t-local-*.tgz >/dev/null 2>&1"
check "local teardown removes the service"        logged 'systemctl --user disable --now pisot-node'
check "local teardown removes ~/.pisot"           test ! -e "$T/home/.pisot"
check "local teardown leaves other files alone"   test -d "$T/home"

# --- node.env rendering / safety ---
user_data() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-aws; make_userdata"; }
check "user-data writes the cluster settings"   bash -c "$(declare -f user_data); PATH='$T/bin:$PATH'; T='$T'; user_data | grep -q 'PISOT_S3_QUEUE=s3://bucket/queue'"
echo 'PISOT_BAD="has space"' >> "$T/ops/clusters/t-aws.env"
check "values with spaces are rejected"         bash -c "PATH='$T/bin:$PATH' bash -c \". '$T/ops/lib.sh'; load_cluster t-aws; make_userdata\" 2>&1 | grep -q 'plain'"

# --- optional AWS key for a GCP node on the S3 queue ---
printf 'AKIATESTKEY0000000 secretvalue123\n' > "$T/awskey"
gcp_ud() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-gcp; make_userdata"; }
check "gcp user-data has no AWS key unless asked" bash -c "$(declare -f gcp_ud); T='$T'; ! gcp_ud | grep -q AWS_ACCESS_KEY_ID"
echo "GCP_AWS_CREDENTIALS_FILE=$T/awskey" >> "$T/ops/clusters/t-gcp.env"
check "gcp user-data carries the AWS key when configured" bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud | grep -q '^AWS_ACCESS_KEY_ID=AKIATESTKEY0000000$'"
check "gcp user-data sets the key's region"          bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud | grep -q '^AWS_DEFAULT_REGION=us-east-2$'"
printf 'onlyonefield\n' > "$T/badkey"
sed -i "s#GCP_AWS_CREDENTIALS_FILE=.*#GCP_AWS_CREDENTIALS_FILE=$T/badkey#" "$T/ops/clusters/t-gcp.env"
check "a malformed key file is rejected"             bash -c "$(declare -f gcp_ud); T='$T'; gcp_ud 2>&1 | grep -q 'ACCESS_KEY_ID SECRET'"

# --- hold by default; release lifts it ---
sed '/PISOT_BAD/d' "$T/ops/clusters/t-aws.env" > "$T/ops/clusters/t-hold.env"
hold_ud() { PATH="$T/bin:$PATH" bash -c ". '$T/ops/lib.sh'; load_cluster t-hold; make_userdata"; }
check "new nodes are written held by default"       bash -c "$(declare -f hold_ud); T='$T'; hold_ud | grep -q '^PISOT_HOLD=1$'"
echo 'PISOT_HOLD=0' >> "$T/ops/clusters/t-hold.env"
check "an explicit PISOT_HOLD=0 is respected"        bash -c "$(declare -f hold_ud); T='$T'; hold_ud | grep -q '^PISOT_HOLD=0$'"
check "release.sh exists and parses"                 bash -n "$T/ops/release.sh"

echo; echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
