# Credentials checklist (Oracle and the orchestrator)

These are the steps only Drew can do: sign-ins, keys and account settings for Oracle and the orchestrator. Everything else is in the repo already.

Nothing here goes into git. Keys and filled-in files live in `~/.config/pisot/` (mode 600) or in `cluster/ops/clusters/*.env`, which git ignores. When done, `bash cluster/ops/check_setup.sh` checks it all without changing anything.

## 1. Oracle account and CLI (laptop, WSL)

- [ ] **Account:** sign in at cloud.oracle.com. Upgrade to **pay-as-you-go** (Billing > Upgrade). The Always Free allowance stays, Oracle no longer reclaims idle free machines, and paid shapes become available. Spending still only happens when a node is deployed.
- [ ] **Budget alert:** Billing > Budgets. Create one for the compartment at the amount you are willing to spend, with an email alert at 50% and 90%.
- [ ] **CLI:** `bash -c "$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)"`, accepting the defaults. It installs into `~/bin`, which the ops scripts already search.
- [ ] **Sign in:** run `oci setup config`. It asks for your user OCID, tenancy OCID and region (Profile menu > User settings / Tenancy), makes an API key pair, and writes `~/.oci/config`.
- [ ] **Upload the key:** Profile > User settings > API keys > Add, pasting `~/.oci/oci_api_key_public.pem`. Then `oci iam region list` should answer.

## 2. Compartment and network (Oracle console)

- [ ] **Compartment:** Identity > Compartments > Create, named `pisot`. Copy its OCID.
- [ ] **Network:** Networking > Virtual cloud networks > **Start VCN Wizard** > "Create VCN with Internet Connectivity", in the `pisot` compartment. Copy the **public** subnet's OCID.
- [ ] **Firewall:** the wizard's default security list allows SSH (22) inbound and everything outbound. Nothing else needs opening.
- [ ] **Quota (only for big nodes):** Governance > Limits shows 6 OCPU per x86 family by default. For 16 OCPU or more, file "Request a service limit increase" for `Standard.E5` (or E6) cores.

## 3. Keys for the nodes (laptop, WSL)

- [ ] **SSH key:** run `ssh-keygen -t ed25519 -f ~/.ssh/pisot-oci -N ''`. The `.pub` goes on each node at deploy.
- [ ] **AWS key for the status bucket:** in AWS IAM, create a user `pisot-oci-node` with access keys and this inline policy (replace `BUCKET`). Save it as `~/.config/pisot/oci-node-aws-key`, holding `ACCESS_KEY_ID SECRET` on one line, then `chmod 600` it.

  ```json
  {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject"],
     "Resource": ["arn:aws:s3:::BUCKET/status_oci_*", "arn:aws:s3:::BUCKET/parked/*",
                  "arn:aws:s3:::BUCKET/queue/*", "arn:aws:s3:::BUCKET/shadow/*"]},
    {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:DeleteObject"], "Resource": ["arn:aws:s3:::BUCKET", "arn:aws:s3:::BUCKET/queue/*"]}]}
  ```
  If the AWS nodes' instance profile grants the queue more than this, copy its S3 statements instead, keeping the `parked/*` line.
- [ ] **The other nodes:** add `arn:aws:s3:::BUCKET/parked/*` to the S3 policy of the existing AWS and GCP nodes as well, so a node that powers itself off can park itself ([ORCHESTRATOR.md](ORCHESTRATOR.md#parked-nodes)).

## 4. Cluster files (laptop)

- [ ] **Production node:** `cp cluster/ops/clusters/oci-prod.env.example cluster/ops/clusters/oci-prod.env`. Fill in the compartment and subnet OCIDs, `OCI_SSH_KEY=~/.ssh/pisot-oci` (full path), the key file, and the bucket name.
- [ ] **Free node:** the same for `oci-free-a1.env.example`, if you want an Arm node for smoke tests. Skip it while the orchestrator uses the whole free allowance.
- [ ] **Check:** `bash cluster/ops/check_setup.sh oci-prod oci-free-a1` must end with "all checks passed".
- [ ] **Look before deploying:** `./cluster/ops/deploy.sh oci-prod --dry-run` shows the plan and the estimated price without creating anything. Prices are unverified ([ORACLE.md](ORACLE.md#prices)).

## 5. The orchestrator

- [ ] **Machine:** Compute > Instances > Create. Use Ubuntu 24.04 and `VM.Standard.A1.Flex` with 2 OCPU and 12 GB (Always Free), the `pisot` compartment, the public subnet, and the SSH key from step 3. Copy its OCID.
- [ ] **Its Oracle identity:** Identity > Domains > Dynamic groups > Create `pisot-orchestrator`, with rule `instance.id = '<orchestrator OCID>'`. Then Policies > Create, in the root compartment:

  ```
  Allow dynamic-group pisot-orchestrator to read instances in compartment pisot
  Allow dynamic-group pisot-orchestrator to use instances in compartment pisot where request.permission = 'INSTANCE_POWER_ACTIONS'
  ```
- [ ] **Its AWS identity:** an IAM user `pisot-orchestrator` with access keys and the policy in [ORCHESTRATOR.md](ORCHESTRATOR.md#restricted-permissions). On the orchestrator, run `aws configure` with those keys.
- [ ] **Its GCP identity (if it watches GCP nodes):** a service account with a custom role holding `compute.instances.get`, `compute.instances.start` and `compute.zoneOperations.get`. Copy its JSON key to the orchestrator, then run `gcloud auth activate-service-account --key-file <file>` and `chmod 600` the file.
- [ ] **Software:** SSH in (`ssh -i ~/.ssh/pisot-oci ubuntu@<ip>`), `git clone https://github.com/d-day/pisot-search.git`, then `bash pisot-search/cluster/orchestrator/setup.sh`.
- [ ] **Settings:** fill in `~/.config/pisot/orchestrator.env` on it (`ORCH_CLUSTERS`, `ORCH_STATUS_S3_URI`, `NTFY_TOPIC` if wanted). Then copy the watched cluster files into `pisot-search/cluster/ops/clusters/`; SSH keys are not needed there.
- [ ] **Check, then start:** `bash pisot-search/cluster/ops/check_setup.sh --orchestrator` runs one dry round. Then `sudo systemctl start pisot-orchestrator`. The dashboard's bar should turn green within two minutes.

## 6. Afterwards

- [ ] **Laptop watchdog:** leave the old `PisotCloudWatchdog` task disabled. The orchestrator replaces it.
- [ ] **First real test:** propose a smoke test run on `oci-free-a1` (or `oci-prod`), per AGENTS.md. It is the first time the `oci` commands meet a real account.
- [ ] **Arm parity test:** propose it before any Arm node does proof work ([ORACLE.md](ORACLE.md#arm-and-the-proof)).
