#!/usr/bin/env bash
# Update the code of the pisot-ddb-escalate Lambda (the relay's table step-up). Code only:
# it never touches the role, the Function URL or the settings (DDB_UPDATE_TOKEN, PISOT_DDB_TABLE).
# Before uploading it unpacks the zip and checks that `lambda_function.handler` can be imported,
# because a zip without a handler makes every request fail with a 502.
# Run in WSL (the AWS credentials live there):  bash cluster/orchestrator/deploy_ddb_escalate.sh [--dry-run]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
FN_NAME="pisot-ddb-escalate"
REGION="${PISOT_PIECES_REGION:-us-east-1}"
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT
mkdir "$TMPDIR/pkg" "$TMPDIR/check"
cp "$HERE/ddb_escalate_lambda.py" "$TMPDIR/pkg/lambda_function.py"
cp "$HERE/ddb_escalate.py" "$TMPDIR/pkg/ddb_escalate.py"
python3 - <<PY
import zipfile
with zipfile.ZipFile("$TMPDIR/fn.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.write("$TMPDIR/pkg/lambda_function.py", "lambda_function.py")
    z.write("$TMPDIR/pkg/ddb_escalate.py", "ddb_escalate.py")
PY
(cd "$TMPDIR/check" && python3 -m zipfile -e "$TMPDIR/fn.zip" . && python3 -I - <<'PY'
import sys
sys.path.insert(0, ".")
import lambda_function
assert callable(getattr(lambda_function, "handler", None)), "the zip has no handler"
print("zip check: lambda_function.handler imports")
PY
)

if [ "$DRY" = 1 ]; then echo "dry run: zip built and checked, nothing uploaded"; exit 0; fi

before="$(aws lambda get-function-configuration --function-name "$FN_NAME" --region "$REGION" --query '[LastModified,CodeSha256]' --output text)"
echo "before: $before"
aws lambda update-function-code --function-name "$FN_NAME" --region "$REGION" --zip-file "fileb://$TMPDIR/fn.zip" >/dev/null
aws lambda wait function-updated --function-name "$FN_NAME" --region "$REGION"
echo "after:  $(aws lambda get-function-configuration --function-name "$FN_NAME" --region "$REGION" --query '[LastModified,CodeSha256,Handler]' --output text)"
