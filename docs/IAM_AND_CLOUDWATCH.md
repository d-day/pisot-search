# IAM and CloudWatch permissions

This page lists the AWS IAM roles, CloudWatch log groups, and EventBridge rules used by the DynamoDB piece queue and its dashboard controls.

It omits account IDs, full ARNs, instance IDs, Function URLs, tokens, and personal emails. Those stay in local gitignored files (`cluster/ops/clusters/*.env` and `~/.config/pisot/`).

## Privacy check before publishing

Role names, action names, and table names describe the least-privilege design, which is generally safe to publish.

If you prefer not to publish exact resource names (for example, `pisot-ddb-escalate` or `/aws/lambda/pisot-ddb-idle-watchdog`), keep this file local or move those names into private config.

## Roles and holders

Only two small AWS Lambda roles can change `pisot-pieces` capacity; compute workers never can.

| Role | Holder | Main scope |
| --- | --- | --- |
| `pisot-ddb-escalate-role` | `pisot-ddb-escalate` Lambda | `Describe`/`UpdateTable` on `pisot-pieces` |
| `pisot-ddb-watchdog-role` | `pisot-ddb-idle-watchdog` Lambda | `Describe`/`UpdateTable`, metrics, logs |
| Worker profile | Compute nodes | Queue items, `DescribeTable` |

- **Escalation role (`us-east-1`):** allows `dynamodb:DescribeTable` and `dynamodb:UpdateTable` on `pisot-pieces` only, so the relay checks live capacity and `ACTIVE` status before raising symmetric RCU/WCU to `100`, `200`, `300`, `400`, or `500` (updated live `2026-12-29`).
- **Watchdog role (`us-east-1`):** allows `dynamodb:DescribeTable` and `dynamodb:UpdateTable` on `pisot-pieces`, `cloudwatch:GetMetricStatistics` (`AWS/DynamoDB`), `logs:CreateLogStream` / `logs:PutLogEvents` on its own log group, and `s3:PutObject` strictly on `status_ddb.json`.
- **Compute workers:** read and write queue items and read live capacity via `dynamodb:DescribeTable`, with no `dynamodb:UpdateTable` permission.
- **Human operator:** uses local AWS credentials in WSL (`~/.aws/`) to deploy and inspect these resources; nothing is committed to git.

## CloudWatch and EventBridge

One EventBridge rule wakes the idle watchdog every `10 min`, and one log group records its decisions.

| Resource | Setting | Purpose |
| --- | --- | --- |
| `/aws/lambda/pisot-ddb-idle-watchdog` | `14`-day retention | `10 min` audit log |
| `pisot-ddb-idle-watchdog-10m` | `rate(10 minutes)` | Triggers watchdog |

- **Log decisions:** each line records `active`, `decrease_cooldown`, `noop`, or `lowered`.
- **Status feed:** every `10 min` wake-up also publishes a secret-free `status_ddb.json` beside `status_fleet.json` so the dashboard shows the real idle capacity instead of assuming `25`.
- **Tracked in git:** `cluster/orchestrator/deploy_ddb_watchdog.sh` manages `pisot-ddb-watchdog`, `pisot-ddb-watchdog-logs` (`14`-day retention), and `pisot-ddb-watchdog-status` (`s3:PutObject` strictly on `status_ddb.json`).

## Secrets and relay gating

Browser clients never hold AWS credentials or the Lambda Function URL; those stay inside Cloudflare relay secrets and Lambda environment variables.

| Secret | Location | Access |
| --- | --- | --- |
| `DDB_ESCALATE_TOKEN` | Relay, `~/.config/pisot/` | Relay only |
| `DDB_UPDATE_TOKEN` | Relay, Lambda env | Relay → Lambda |
| `DDB_UPDATE_URL` | Relay secret | Never sent out |

- **`DDB_ESCALATE_TOKEN`:** unused while `DDB_PUBLIC_ORIGIN_OK = "1"` enables one-tap dashboard escalation.
- **`DDB_UPDATE_TOKEN`:** Bearer token authenticating the relay call to the `pisot-ddb-escalate` Function URL.
- **`DDB_UPDATE_URL`:** Function URL of `pisot-ddb-escalate`; kept private in Cloudflare secrets.

## Where to inspect or change

These files define or explain each piece, and the AWS CLI commands inspect the live state in `us-east-1`.

- **Escalation helper:** [cluster/orchestrator/ddb_escalate.py](../cluster/orchestrator/ddb_escalate.py)
- **Escalation Lambda entry point:** [cluster/orchestrator/ddb_escalate_lambda.py](../cluster/orchestrator/ddb_escalate_lambda.py) (deployed as `lambda_function.handler`) and [cluster/orchestrator/deploy_ddb_escalate.sh](../cluster/orchestrator/deploy_ddb_escalate.sh), which updates the code only and refuses a zip without a handler.
- **Idle watchdog code:** [cluster/orchestrator/ddb_idle_watchdog.py](../cluster/orchestrator/ddb_idle_watchdog.py) and [cluster/orchestrator/deploy_ddb_watchdog.sh](../cluster/orchestrator/deploy_ddb_watchdog.sh)
- **Relay route:** [cluster/relay/README.md](../cluster/relay/README.md)
- **Live AWS state:** run `aws iam list-role-policies`, `aws logs filter-log-events`, and `aws events describe-rule` in WSL (`us-east-1`).
