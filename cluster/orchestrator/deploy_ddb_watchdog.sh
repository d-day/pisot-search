#!/usr/bin/env bash
# Deploy the pisot-ddb-idle-watchdog Lambda + 10-minute EventBridge rule in AWS.
# Runs completely in AWS (never on a laptop). Idempotent: safe to re-run to update code.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROLE_NAME="pisot-ddb-watchdog-role"
FN_NAME="pisot-ddb-idle-watchdog"
RULE_NAME="pisot-ddb-idle-watchdog-10m"
REGION="${PISOT_PIECES_REGION:-us-east-1}"
TABLE_NAME="${PISOT_PIECES_TABLE:-pisot-pieces}"
STATUS_BUCKET="${PISOT_STATUS_S3_BUCKET:-}"
STATUS_KEY="${PISOT_STATUS_S3_KEY:-status_ddb.json}"
STATUS_REGION="${PISOT_STATUS_S3_REGION:-us-east-2}"
# Optional pool of tables to look after ("name:region,name:region", docs/PIECE_QUEUE.md "The table pool").
# Unset: the one table above, exactly as before.
POOL_TABLES="${PISOT_POOL_TABLES:-}"

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT
cp "$HERE/ddb_idle_watchdog.py" "$TMPDIR/lambda_function.py"
python3 - <<PY
import zipfile
with zipfile.ZipFile("$TMPDIR/fn.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.write("$TMPDIR/lambda_function.py", "lambda_function.py")
PY

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
TABLE_ARN="arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/${TABLE_NAME}"
TABLE_RESOURCES_JSON="$(POOL="$POOL_TABLES" ACCOUNT="$ACCOUNT_ID" DEFAULT_ARN="$TABLE_ARN" python3 - <<'PY'
import json, os
pool = os.environ["POOL"].strip()
if not pool:
    print(json.dumps(os.environ["DEFAULT_ARN"]))
else:
    print(json.dumps([f"arn:aws:dynamodb:{r}:{os.environ['ACCOUNT']}:table/{n}" for n, _, r in (p.strip().partition(":") for p in pool.split(","))]))
PY
)"
STATUS_RESOURCES_JSON="$(POOL="$POOL_TABLES" BUCKET="$STATUS_BUCKET" KEY="$STATUS_KEY" python3 - <<'PY'
import json, os
pool, bucket, key = os.environ["POOL"].strip(), os.environ["BUCKET"], os.environ["KEY"]
base = key[:-5] if key.endswith(".json") else key
keys = [key] + ([f"{base}_{p.strip().partition(':')[0]}.json" for p in pool.split(",")[1:]] if pool else [])
print(json.dumps([f"arn:aws:s3:::{bucket}/{k}" for k in keys]))
PY
)"
LOG_GROUP="/aws/lambda/${FN_NAME}"
LOG_GROUP_ARN="arn:aws:logs:${REGION}:${ACCOUNT_ID}:log-group:${LOG_GROUP}:*"

if ! aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  cat > "$TMPDIR/trust.json" <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "lambda.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
JSON
  aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document "file://$TMPDIR/trust.json" >/dev/null
fi

cat > "$TMPDIR/policy.json" <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["dynamodb:DescribeTable", "dynamodb:UpdateTable"],
      "Resource": ${TABLE_RESOURCES_JSON}
    },
    {
      "Effect": "Allow",
      "Action": "cloudwatch:GetMetricStatistics",
      "Resource": "*"
    }
  ]
}
JSON
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name "pisot-ddb-watchdog" --policy-document "file://$TMPDIR/policy.json"

aws logs create-log-group --log-group-name "$LOG_GROUP" --region "$REGION" >/dev/null 2>&1 || true
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 14 --region "$REGION" >/dev/null
cat > "$TMPDIR/logs-policy.json" <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
      "Resource": "${LOG_GROUP_ARN}"
    }
  ]
}
JSON
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name "pisot-ddb-watchdog-logs" --policy-document "file://$TMPDIR/logs-policy.json"

if [ -n "$STATUS_BUCKET" ]; then
  cat > "$TMPDIR/status-policy.json" <<JSON
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:PutObject",
      "Resource": ${STATUS_RESOURCES_JSON}
    }
  ]
}
JSON
  aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name "pisot-ddb-watchdog-status" --policy-document "file://$TMPDIR/status-policy.json"
fi
ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"

ENV_JSON="$(python3 -c "import json; print(json.dumps({'Variables':{'PISOT_DDB_TABLE':'$TABLE_NAME','PISOT_DDB_REGION':'$REGION','BASE_UNITS':'25','IDLE_MINUTES':'20','ACTIVE_SUM_THRESHOLD':'5.0','STATUS_S3_BUCKET':'$STATUS_BUCKET','STATUS_S3_KEY':'$STATUS_KEY','STATUS_S3_REGION':'$STATUS_REGION','HARD_MAX_UNITS':'500'}}))")"
if [ -n "$POOL_TABLES" ]; then
  ENV_JSON="$(ENV_JSON="$ENV_JSON" POOL="$POOL_TABLES" python3 -c "import json, os; d = json.loads(os.environ['ENV_JSON']); d['Variables']['PISOT_DDB_TABLES'] = os.environ['POOL']; print(json.dumps(d))")"
fi
if ! aws lambda get-function --function-name "$FN_NAME" --region "$REGION" >/dev/null 2>&1; then
  for _ in 1 2 3 4 5 6; do
    if aws lambda create-function \
      --function-name "$FN_NAME" \
      --region "$REGION" \
      --runtime python3.12 \
      --role "$ROLE_ARN" \
      --handler lambda_function.handler \
      --zip-file "fileb://$TMPDIR/fn.zip" \
      --timeout 15 \
      --memory-size 128 \
      --environment "$ENV_JSON" >/dev/null 2>&1; then
      break
    fi
    sleep 3
  done
else
  aws lambda update-function-code --function-name "$FN_NAME" --region "$REGION" --zip-file "fileb://$TMPDIR/fn.zip" >/dev/null
  aws lambda wait function-updated --function-name "$FN_NAME" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FN_NAME" --region "$REGION" --environment "$ENV_JSON" >/dev/null
fi
aws lambda wait function-active-v2 --function-name "$FN_NAME" --region "$REGION"

FN_ARN="$(aws lambda get-function --function-name "$FN_NAME" --region "$REGION" --query Configuration.FunctionArn --output text)"
RULE_ARN="$(aws events put-rule \
  --name "$RULE_NAME" \
  --region "$REGION" \
  --schedule-expression "rate(10 minutes)" \
  --state ENABLED \
  --query RuleArn --output text)"

aws lambda add-permission \
  --function-name "$FN_NAME" \
  --region "$REGION" \
  --statement-id "AllowEventBridge10m" \
  --action "lambda:InvokeFunction" \
  --principal "events.amazonaws.com" \
  --source-arn "$RULE_ARN" >/dev/null 2>&1 || true

aws events put-targets \
  --rule "$RULE_NAME" \
  --region "$REGION" \
  --targets "[{\"Id\":\"watchdog\",\"Arn\":\"$FN_ARN\"}]" >/dev/null
echo "deployed $FN_NAME + $RULE_NAME ($REGION, $TABLE_NAME)"
