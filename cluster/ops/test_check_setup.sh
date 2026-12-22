#!/usr/bin/env bash
# Offline test of check_setup.sh: aws, gcloud and oci are stubs; nothing is signed in or created.
#   bash cluster/ops/test_check_setup.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/ops/clusters" "$T/bin"
cp "$HERE/lib.sh" "$HERE/check_setup.sh" "$T/ops/"
LOG="$T/calls.log"; : > "$LOG"
cat > "$T/bin/aws" <<STUB
#!/bin/bash
echo "aws \$*" >> "$LOG"
case "\$*" in *"get-caller-identity"*) [ -f "$T/aws_out" ] && exit 255; echo 123 ;; *"s3 ls"*) exit 0 ;; esac
STUB
cat > "$T/bin/oci" <<STUB
#!/bin/bash
echo "oci \$*" >> "$LOG"
case "\$*" in
  *"compartment get"*) [ -f "$T/oci_out" ] && exit 1; echo pisot ;;
  *"subnet get"*) cat "$T/subnet" 2>/dev/null || echo false ;;
  *"image list"*) echo ocid1.image.test ;;
  *) [ -f "$T/mutating" ] || touch "$T/mutating.\$RANDOM" ;;
esac
STUB
cat > "$T/bin/gcloud" <<STUB
#!/bin/bash
echo "gcloud \$*" >> "$LOG"
case "\$*" in *"auth list"*) echo me@example.test ;; *"projects describe"*) echo proj ;; esac
STUB
chmod +x "$T/bin/"*
printf 'k\n' > "$T/key"; chmod 600 "$T/key"; printf 'pub\n' > "$T/key.pub"
printf 'AKIA0000 secret\n' > "$T/awskey"; chmod 600 "$T/awskey"
cat > "$T/ops/clusters/o.env" <<EOF2
PROVIDER=oci
OCI_COMPARTMENT_ID=ocid1.compartment.test
OCI_SUBNET_ID=ocid1.subnet.test
OCI_SHAPE=VM.Standard.E5.Flex
OCI_SSH_KEY=$T/key
OCI_AWS_CREDENTIALS_FILE=$T/awskey
PISOT_STATUS_S3_URI=s3://bucket/status_oci_prod.json
PISOT_BUDGET_USD=8
PISOT_HOURLY_USD=0.54
EOF2
cat > "$T/ops/clusters/g.env" <<EOF2
PROVIDER=gcp
GCP_PROJECT=proj
GCP_ZONE=z
GCP_INSTANCE=n
GCP_MACHINE_TYPE=c4-highcpu-32
EOF2

PASS=0; FAIL=0
check() { local n="$1"; shift; if "$@"; then PASS=$((PASS+1)); echo "ok   $n"; else FAIL=$((FAIL+1)); echo "FAIL $n"; tail -5 "$T/out"; fi; }
OUT="$T/out"; RC=0
cs() { PATH="$T/bin:$PATH" HOME="$T" bash "$T/ops/check_setup.sh" "$@" > "$OUT" 2>&1; RC=$?; }
has() { grep -q -- "$1" "$OUT"; }
rc() { [ "$RC" = "$1" ]; }

cs o; tail -3 "$OUT"
check "a complete Oracle setup passes"           rc 0
check "...and says so"                            has 'all checks passed'
check "it checks sign-in"                         has 'compartment visible'
check "it checks the subnet is public"            has 'subnet visible and public'
check "it checks the image for the shape"         has 'Ubuntu 24.04 image'
check "it checks the node key file"               has 'holds a key id and a secret'
check "it changes nothing in Oracle"              bash -c "! ls '$T'/mutating.* >/dev/null 2>&1 && ! grep -qE 'launch|action|terminate|update' '$LOG'"
echo true > "$T/subnet"; cs o
check "a private subnet fails"                    rc 1
check "...saying why"                             has 'subnet is private'
rm -f "$T/subnet"; touch "$T/oci_out"; cs o
check "not signed in to Oracle fails"             rc 1
check "...saying why"                             has 'cannot read the compartment'
rm -f "$T/oci_out"; chmod 644 "$T/awskey"; cs o
check "a key file others can read is a warning"   has 'warn  node AWS key: .* mode 644'
printf 'onlyone\n' > "$T/awskey"; cs o
check "a malformed key file fails"                rc 1
check "...saying what it must hold"               has 'ACCESS_KEY_ID SECRET'
printf 'AKIA0000 secret\n' > "$T/awskey"; chmod 600 "$T/awskey"
echo 'OCI_SHAPE=VM.Standard.A1.Flex' >> "$T/ops/clusters/o.env"; cs o
check "an Arm shape gets the parity warning"      has 'Arm: test runs only'
cs g
check "GCP without a status file is warned"       has 'no PISOT_STATUS_S3_URI'
cs
check "no names: every cluster file (g)"          has '== g'
check "no names: every cluster file (o)"          has '== o'
echo 'GCP_ZONE=CHANGE-ME' >> "$T/ops/clusters/g.env"; cs g
check "placeholders left in fail"                 rc 1
check "...saying so"                              has 'CHANGE-ME placeholders'
printf 'PROVIDER=oci\n' > "$T/ops/clusters/bad.env"; cs bad
check "a file that does not load fails"           rc 1
check "...saying so"                              has 'does not load'
printf 'ORCH_CLUSTERS=o missing:watch\n' > "$T/orch.env"; chmod 600 "$T/orch.env"
PISOT_ORCH_ENV="$T/orch.env" cs --orchestrator
check "orchestrator: its settings file"           has 'ok    settings'
check "orchestrator: a cluster file it has"       has 'ok    cluster file o'
check "orchestrator: a cluster file it lacks"     has 'no clusters/missing.env'

echo; echo "passed $PASS, failed $FAIL"; [ "$FAIL" = 0 ]
