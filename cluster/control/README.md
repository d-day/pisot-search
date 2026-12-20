# Pisot fleet control

> **Disabled until further notice (2026-12-20).** Setup was not completed and the dashboard no longer links to the panel. Do not rely on anything below.

Run the watchdog and private queue consumer on **one dedicated standard Google VM**. It operates one Google Spot worker and three EC2 workers. GitHub Pages serves [the control panel](https://d-day.github.io/pisot-search/control.html) after merge and Pages publication. The HTML is public. Google Cloud IAM protects the state and command queue. No incoming web ports, DNS name, certificate, static IP or local watchdog are required.

This is an undeployed implementation. Provisioning creates paid resources, including a VM, disk and ephemeral external IPv4 address, storage and API operations. The orchestrator's own costs and storage are outside the worker estimates. The helpers assume a fresh Debian 12 machine, the default Google network, existing workers with persistent disks and boot-time search resume, and the existing four feeds. Verify these assumptions before enabling writes.

## One-time setup

Use an account with permission to provision the resources and grant IAM roles. Review the scripts first. Use the same reviewed revision in both shells and on the VM. Before merge, use the branch shown below. After merge use main.

1. In [Google Cloud Shell](https://shell.cloud.google.com/) select the compute project. Confirm the existing worker name and zone in the console. Run

```bash
git clone -b fleet/google-control https://github.com/d-day/pisot-search.git
cd pisot-search
gcloud config get-value project
WORKER=pisot-t12 WORKER_ZONE=us-central1-a bash cluster/control/provision.sh
```

The helper asks before creating an e2-small, private uniform-access Cloud Storage bucket with public access prevention, firewall rules, dedicated service account and custom role bound only on the worker. If the CPU quota is full, request capacity or choose another region with ZONE. Do not convert the orchestrator to Spot. Check inherited network rules for unintended access. Restrict SSH to trusted admins with IAP tunnel access and OS Admin Login. Local administrators can use the VM identity.

2. Enter the authorized Google account when prompted. In [Google Auth Platform](https://console.cloud.google.com/auth/clients) configure branding, audience and the Cloud Storage read/write scope. Add the operator as a test user if using testing mode. Create a Web application client with JavaScript origin **https://d-day.github.io** (no path). Keep its client ID and the printed bucket name. The Google Identity Services token flow uses no client secret or custom redirect.

   **Trust boundary.** The bucket grants that account create-only access under commands/ and read access to panel/state.json. Review inherited IAM too. Anyone with broader project storage permissions may also issue commands. Prefer an operator account with no other storage grants. Google's devstorage.read_write scope can access other buckets the user has permission to use. Only connect from the reviewed Pages site. All d-day.github.io paths share an origin. Never commit secrets to Pages. Browser access tokens stay in memory. The dashboard stores the client ID and bucket name locally. Cloud Storage JSON API requests use OAuth, not a CORS allowlist for access control.

3. In [AWS CloudShell](https://console.aws.amazon.com/cloudshell/home) run

```bash
git clone -b fleet/google-control https://github.com/d-day/pisot-search.git
cd pisot-search
python3 cluster/control/aws_role.py
```

Enter the numeric Google **service account** ID from step 1, never your personal account ID. Review all three instance IDs. This creates a role with EC2 describe access and start, stop and reboot limited to those instances. The trust policy checks Google issuer, subject, client and audience. Copy the role ARN. Confirm your Spot request types support stop and start. The controller cannot recreate terminated instances or buy replacements.

4. Use the SSH command printed in step 1 from Google Cloud Shell. On the new VM run

```bash
sudo apt-get update && sudo apt-get install -y git
git clone -b fleet/google-control https://github.com/d-day/pisot-search.git
cd pisot-search
sudo bash cluster/control/install.sh
```

Enter the bucket name, AWS role ARN and compute project. Confirm the four workers, feeds and verified cumulative opening costs for offline nodes. Leave unknown costs blank. Keep /etc/pisot/control.json and /var/lib/pisot/control.json private. This installer targets a fresh VM only.

## Queue protocol

The controller polls every five seconds between operations. Its private state publishes a single random ticket. The browser creates commands/TICKET with ifGenerationMatch=0. One operator command can be outstanding at a time. On a collision refresh and verify activity. Every command must match the ticket and a fixed operation, node and amount schema. Both creation and issue times have a 120-second freshness limit. Synchronize clocks.

The single controller consumes the ticket before executing and starts with a new ticket after a restart. A crash can lose a request or its receipt. Check provider state before retrying. Commands age out by bucket lifecycle after seven days, subject to storage retention settings. Automatic recovery is suppressed on queue read errors. Provider calls and feed polling can delay Stop All. Use cloud consoles in an emergency.

## Cutover

- From the dashboard choose Control. Enter the client ID and bucket name and connect Google. Verify the authorized account sees all four workers and that an account with no bucket access cannot read state or submit commands. Check public access prevention and compare the private state to the cloud consoles. Reconnect on token expiry. Sign out clears the page session.
- Check that the worker budget guards, checkpoint persistence and boot scripts are functional. Disable the old PC task PisotCloudWatchdog and any other automatic restarters before enabling writes. Otherwise a manual stop can be undone.
- Use sudoedit /etc/pisot/control.json to change enabled to true, then run sudo systemctl restart pisot-control. Set the fleet and node limits before selecting Manage. Test one worker first, including checkpoint recovery. Arm automatic recovery last.
- Pause requests a provider VM stop. It does not flush the solver first. Restart is a provider reboot or GCP reset. Unsaved work can be lost. Resume is an explicit operator start and can use historical spend for stopped nodes. Verify spend and remaining work before clicking. Stop all latches all four workers paused and disarms recovery before issuing individual stop requests. Check the activity log and confirm actual states. A provider may reject a command.
- Polling takes 30 seconds plus provider latency. A stopped managed worker can restart only with recent active work, available budget and valid telemetry. Missing feeds, decreasing counters or stale data block automatic starts. Recovery is limited to three attempts with a 120-second cooldown. Frozen work is flagged after ten minutes without counter change and requires human review.
- The budget guard uses cumulative feed estimates and requests stops at 95% for managed nodes. A stale feed can delay a stop. It cannot guarantee a billing ceiling. Keep independent worker guards. Optional alert_url in the private config accepts an HTTPS endpoint such as a private ntfy topic for best-effort latest-event alerts. Full events go to journald.
- To disarm in an emergency use the cloud consoles to stop the controller first, then the workers. A controller outage leaves running workers under their local safeguards. Inspect sudo journalctl -u pisot-control and sudo systemctl status caddy. One controller is a single point of failure.

## Offline checks

From cluster/control run python3 -m unittest and node test_panel.cjs. These tests use fake providers, storage and browser responses. Live OAuth, IAM, EC2 and GCE transitions still require staging.
