#!/usr/bin/env bash
# Launch an AWS EC2 Spot instance (tries c7i.24xlarge -> c7i.16xlarge -> c7i.8xlarge -> c7i.xlarge)
# to clear trace -2 for T_MIN..T_MAX (optionally sharded via SHARD="1/2") with:
#   - 10s live dual-cloud dashboard updates via S3 (status_aws.json)
#   - Strict 5-event ntfy.sh/pisot-search notifications (benchmark, Pisot found, job done, guard failure)
#   - In-VM budget & idle guard (MAX_BUDGET_USD) + sudo poweroff on completion (STOP preserves EBS!)
#   - @reboot cron auto-resume if Spot-interrupted and restarted
#
# Usage:
#   T_MIN=13 T_MAX=13 SHARD=1/2 MAX_BUDGET_USD=15 bash cluster/aws_run.sh
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

REGION="${REGION:-us-east-1}"
VM_NAME="${VM_NAME:-pisot-aws-t13}"
T_MIN="${T_MIN:-13}"
T_MAX="${T_MAX:-13}"
SHARD="${SHARD:-}"
S3_QUEUE="${S3_QUEUE:-}"
AUTO_BENCH="${AUTO_BENCH:-1}"
REPO_URL="${REPO_URL:-https://github.com/d-day/pisot-search.git}"
NTFY_TOPIC="${NTFY_TOPIC:-pisot-search}"
NTFY_INTERVAL="${NTFY_INTERVAL:-10}"
MAX_BUDGET_USD="${MAX_BUDGET_USD:-12}"
INSTANCE_TYPE="${INSTANCE_TYPE:-}"
KEY_NAME="${KEY_NAME:-pisot-ssh}"
SG_NAME="${SG_NAME:-pisot-sg}"
SSH_KEY="$HOME/.ssh/aws_${KEY_NAME}_${REGION}.pem"

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
STATUS_BUCKET="${STATUS_BUCKET:-pisot-search-status-${ACCOUNT_ID}}"
STATUS_KEY="${STATUS_KEY:-status_aws.json}"
STATUS_S3_URI="s3://${STATUS_BUCKET}/${STATUS_KEY}"
PROFILE_NAME="pisot-s3-status-profile"
ROLE_NAME="pisot-s3-status-role"

# --- 1. Ensure S3 status bucket (public-read status_aws.json + CORS for GitHub Pages) ---
if ! aws s3api head-bucket --bucket "$STATUS_BUCKET" --region "$REGION" >/dev/null 2>&1; then
  echo "=== Creating S3 status bucket $STATUS_BUCKET in $REGION ==="
  aws s3api create-bucket --bucket "$STATUS_BUCKET" --region "$REGION" \
    --create-bucket-configuration LocationConstraint="$REGION" >/dev/null
  aws s3api put-public-access-block --bucket "$STATUS_BUCKET" \
    --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=false,RestrictPublicBuckets=false
  aws s3api put-bucket-policy --bucket "$STATUS_BUCKET" --policy "{
    \"Version\":\"2012-10-17\",
    \"Statement\":[{
      \"Sid\":\"PublicReadStatus\",
      \"Effect\":\"Allow\",
      \"Principal\":\"*\",
      \"Action\":\"s3:GetObject\",
      \"Resource\":\"arn:aws:s3:::${STATUS_BUCKET}/status_*.json\"
    }]
  }"
  aws s3api put-bucket-cors --bucket "$STATUS_BUCKET" --cors-configuration '{
    "CORSRules":[{
      "AllowedOrigins":["https://d-day.github.io","http://localhost:*"],
      "AllowedMethods":["GET","HEAD"],
      "AllowedHeaders":["*"],
      "MaxAgeSeconds":300
    }]
  }'
fi

# --- 2. Ensure IAM Instance Profile so EC2 can write status_aws.json without static keys ---
if ! aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  echo "=== Creating IAM role & instance profile ($ROLE_NAME) ==="
  aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document '{
    "Version":"2012-10-17",
    "Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]
  }' >/dev/null
  aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name pisot-s3-write --policy-document "{
    \"Version\":\"2012-10-17\",
    \"Statement\":[{\"Effect\":\"Allow\",\"Action\":[\"s3:PutObject\"],\"Resource\":\"arn:aws:s3:::${STATUS_BUCKET}/status_*.json\"}]
  }"
fi
if ! aws iam get-instance-profile --instance-profile-name "$PROFILE_NAME" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$PROFILE_NAME" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$PROFILE_NAME" --role-name "$ROLE_NAME"
  echo "=== Waiting 10s for IAM instance profile propagation ==="
  sleep 10
fi

# --- 3. Ensure SSH Key Pair & Security Group ---
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$SSH_KEY" ]; then
  if ! aws ec2 describe-key-pairs --region "$REGION" --key-names "$KEY_NAME" >/dev/null 2>&1; then
    echo "=== Creating EC2 key pair $KEY_NAME ==="
    aws ec2 create-key-pair --region "$REGION" --key-name "$KEY_NAME" \
      --key-type ed25519 --query 'KeyMaterial' --output text > "$SSH_KEY"
    chmod 600 "$SSH_KEY"
  else
    echo "ERROR: Key pair $KEY_NAME exists in $REGION but $SSH_KEY is missing locally."
    exit 1
  fi
fi

SG_ID="$(aws ec2 describe-security-groups --region "$REGION" --group-names "$SG_NAME" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)"
if [ -z "$SG_ID" ] || [ "$SG_ID" = "None" ]; then
  echo "=== Creating Security Group $SG_NAME (SSH port 22) ==="
  SG_ID="$(aws ec2 create-security-group --region "$REGION" --group-name "$SG_NAME" \
    --description "Pisot search SSH access" --query 'GroupId' --output text)"
  aws ec2 authorize-security-group-ingress --region "$REGION" --group-id "$SG_ID" \
    --protocol tcp --port 22 --cidr 0.0.0.0/0 >/dev/null
fi

# --- 4. Resolve latest Ubuntu 24.04 LTS amd64 AMI ---
AMI_ID="$(aws ssm get-parameter --region "$REGION" \
  --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query 'Parameter.Value' --output text)"

# --- 5. Launch Spot Instance (with automatic size fallback) ---
CANDIDATES="${INSTANCE_TYPE:-c7i.24xlarge c7i.16xlarge c7i.8xlarge c7i.xlarge}"
INSTANCE_ID=""
CHOSEN_TYPE=""

for ITYPE in $CANDIDATES; do
  echo "=== Trying AWS Spot $ITYPE in $REGION ==="
  if OUT_ID="$(aws ec2 run-instances --region "$REGION" \
    --image-id "$AMI_ID" \
    --instance-type "$ITYPE" \
    --key-name "$KEY_NAME" \
    --security-group-ids "$SG_ID" \
    --iam-instance-profile Name="$PROFILE_NAME" \
    --instance-market-options '{"MarketType":"spot","SpotOptions":{"SpotInstanceType":"persistent","InstanceInterruptionBehavior":"stop"}}' \
    --instance-initiated-shutdown-behavior stop \
    --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":30,"VolumeType":"gp3","DeleteOnTermination":false}}]' \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=${VM_NAME}}]" \
    --query 'Instances[0].InstanceId' --output text 2>/tmp/aws_launch.err)"; then
    INSTANCE_ID="$OUT_ID"
    CHOSEN_TYPE="$ITYPE"
    break
  else
    cat /tmp/aws_launch.err
  fi
done

if [ -z "$INSTANCE_ID" ]; then
  echo "ERROR: Could not launch any Spot instance from: $CANDIDATES"
  exit 1
fi

case "$CHOSEN_TYPE" in
  *.24xlarge) WORKERS=96; WINDOW=98; HOURLY_USD=1.55 ;;
  *.16xlarge) WORKERS=64; WINDOW=66; HOURLY_USD=0.95 ;;
  *.8xlarge)  WORKERS=32; WINDOW=34; HOURLY_USD=0.40 ;;
  *.4xlarge)  WORKERS=16; WINDOW=18; HOURLY_USD=0.22 ;;
  *.2xlarge)  WORKERS=8;  WINDOW=10; HOURLY_USD=0.11 ;;
  *)          WORKERS=4;  WINDOW=6;  HOURLY_USD=0.06 ;;
esac

echo "=== Waiting for $INSTANCE_ID ($CHOSEN_TYPE, $WORKERS vCPUs) to enter running state ==="
aws ec2 wait instance-running --region "$REGION" --instance-ids "$INSTANCE_ID"
PUBLIC_IP="$(aws ec2 describe-instances --region "$REGION" --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"
echo "=== $VM_NAME ($INSTANCE_ID) live at $PUBLIC_IP; waiting 25s for SSH ==="
sleep 25

SHARD_FLAG=""
if [ -n "$S3_QUEUE" ]; then
  SHARD_FLAG="--s3-queue $S3_QUEUE"
elif [ -n "$SHARD" ]; then
  SHARD_FLAG="--shard $SHARD"
fi

SSH_OPTS="-i $SSH_KEY -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=15"

echo "=== Building v0.5 on $VM_NAME ($CHOSEN_TYPE, $WORKERS vCPUs) and launching t=$T_MIN..$T_MAX $SHARD_FLAG ==="
ssh $SSH_OPTS "ubuntu@${PUBLIC_IP}" "
set -euo pipefail
sudo apt-get update -qq
sudo apt-get install -y -qq gcc git python3 python3-pip >/dev/null
python3 -c 'import sympy, mpmath' 2>/dev/null || pip3 install --break-system-packages -q sympy mpmath
which aws >/dev/null 2>&1 || pip3 install --break-system-packages -q awscli

if [ ! -d ~/pisot-search/.git ]; then
  git clone --depth 1 '$REPO_URL' ~/pisot-search
else
  cd ~/pisot-search && git pull --ff-only || true
fi

cd ~/pisot-search
bash cluster/build_linux.sh

cat > ~/run_job.sh <<'INNER'
#!/usr/bin/env bash
set -u
export PATH="\$HOME/.local/bin:\$PATH"
PIPE_DIR=\"\$HOME/pisot-search/muse-resume/pipeline\"
cd \"\$PIPE_DIR\" || exit 1
NTFY_TOPIC=\"$NTFY_TOPIC\"
NTFY_INTERVAL=\"$NTFY_INTERVAL\"

notify() {
  python3 -c \"import sys, urllib.request; req=urllib.request.Request('https://ntfy.sh/'+sys.argv[1], data=sys.argv[3].encode(), headers={'Title': sys.argv[2]}, method='POST'); urllib.request.urlopen(req, timeout=15).read()\" \
    \"\$NTFY_TOPIC\" \"\$1\" \"\$2\" >/dev/null 2>&1 || true
}

BENCH_SUMMARY=\"auto-bench skipped\"
if [ \"$AUTO_BENCH\" != \"0\" ] && [ ! -f startup_bench.txt ]; then
  BENCH_SUMMARY=\"\$(python3 \"\$HOME/pisot-search/cluster/startup_bench.py\" --workers $WORKERS --t-min $T_MIN --t-max $T_MAX --hourly-usd $HOURLY_USD 2>&1 || echo 'bench failed')\"
  echo \"\$BENCH_SUMMARY\" > startup_bench.txt
elif [ -f startup_bench.txt ]; then
  BENCH_SUMMARY=\"Resumed from checkpoint (prior bench cached)\"
fi

notify "AWS $REGION Pisot Started" "$CHOSEN_TYPE ($WORKERS vCPUs, v0.8, budget=$MAX_BUDGET_USD USD) t=$T_MIN..$T_MAX $SHARD_FLAG.
\$BENCH_SUMMARY
Live dashboard: https://d-day.github.io/pisot-search/dashboard.html\"

setsid python3 -u watch_status.py -i \"\$NTFY_INTERVAL\" \
  --s3-uri \"$STATUS_S3_URI\" \
  --ntfy-topic \"\$NTFY_TOPIC\" --ntfy-alerts-only \
  --hourly-usd $HOURLY_USD \
  </dev/null >> aws_ntfy.log 2>&1 &
WATCH_PID=\$!

setsid python3 -u \"\$HOME/pisot-search/cluster/gcp_budget_guard.py\" --watch \
  --machine-type \"$CHOSEN_TYPE\" --hourly-usd $HOURLY_USD --budget-usd \"$MAX_BUDGET_USD\" --ntfy-topic \"\$NTFY_TOPIC\" \
  </dev/null >> aws_budget.log 2>&1 &
GUARD_PID=\$!

python3 -u worker.py --t-min $T_MIN --t-max $T_MAX --caps-mode certified --workers $WORKERS --window $WINDOW --sub-timeout 120 $SHARD_FLAG \
  >> aws_worker.log 2>&1
RC=\$?
if [ \"\$RC\" -eq 0 ]; then
  touch \"\$HOME/pisot_job_done\"
fi

python3 -u watch_status.py --once --s3-uri \"$STATUS_S3_URI\" --hourly-usd $HOURLY_USD >/dev/null 2>&1 || true
kill \"\$WATCH_PID\" \"\$GUARD_PID\" 2>/dev/null || true

SNAP=\"\$(python3 watch_status.py --once 2>&1 | head -n 15)\"
notify "AWS $REGION Pisot t=$T_MIN..$T_MAX DONE (rc=\$RC)" "Node: $VM_NAME ($REGION, $INSTANCE_ID)
\$SNAP

Powering off $VM_NAME ($INSTANCE_ID) now to stop billing."

sleep 5
sudo poweroff
INNER
chmod +x ~/run_job.sh
rm -f ~/pisot_job_done

(crontab -l 2>/dev/null | grep -v 'run_job.sh' || true; echo '@reboot sleep 10 && [ ! -f \$HOME/pisot_job_done ] && setsid \$HOME/run_job.sh </dev/null >>/tmp/run_job.out 2>&1 &') | crontab -

setsid ~/run_job.sh </dev/null >/tmp/run_job.out 2>&1 &
sleep 5
ps aux | grep -E 'run_job|worker\.py|watch_status\.py|gcp_budget_guard|enum_q' | grep -v grep | head -n 15
"

echo "=== LIVE: AWS $VM_NAME ($INSTANCE_ID, $CHOSEN_TYPE, $WORKERS vCPUs, IP=$PUBLIC_IP) ==="
echo "=== Status feed: https://${STATUS_BUCKET}.s3.${REGION}.amazonaws.com/status_aws.json ==="
echo "=== Dashboard:   https://d-day.github.io/pisot-search/dashboard.html ==="
