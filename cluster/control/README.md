# Pisot fleet control

Run a private Google sign-in panel and watchdog on **one dedicated standard Google VM**. It operates one Google Spot worker and three EC2 workers. No Cloud Run, PC watchdog, SSH tunnel for daily use or long-lived AWS access keys are required.

This is an undeployed implementation. Provisioning creates paid resources, including a VM, disk and external IPv4 address. The orchestrator's own costs and storage are outside the worker estimates. The helpers assume a fresh Debian 12 machine, the default Google network, existing workers with persistent disks and boot-time search resume, and the existing four feeds. Verify these assumptions before enabling writes.

## One-time setup

Use an account with permission to provision the resources and grant IAM roles. Review the scripts first. Use the same reviewed revision in both shells and on the VM. Before merge, use the branch shown below. After merge use main.

1. In [Google Cloud Shell](https://shell.cloud.google.com/) select the compute project. Confirm the existing worker name and zone in the console. Run

```bash
git clone -b fleet/google-control https://github.com/d-day/pisot-search.git
cd pisot-search
gcloud config get-value project
WORKER=pisot-t12 WORKER_ZONE=us-central1-a bash cluster/control/provision.sh
```

The helper asks before creating an e2-small, static address, firewall rules, dedicated service account and custom role bound only on the worker. If the CPU quota is full, request capacity or choose another region with ZONE. Do not convert the orchestrator to Spot. Check inherited network rules for unintended access. Restrict SSH to trusted admins with IAP tunnel access and OS Admin Login. Local administrators can use the VM identity.

2. Point a DNS A record you control at the printed address. In [Google Auth Platform](https://console.cloud.google.com/auth/clients), configure branding and audience, add your account as a test user if needed, then create a **Web application** client. Set the authorized JavaScript origin to https:// followed by your hostname without a path. The panel uses Google Identity Services popup mode. Copy the client ID. No client secret is needed.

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

Enter your DNS hostname, Google web client ID, authorized Gmail address, role ARN and compute project. Verify node names and feeds. For offline nodes provide verified cumulative opening costs or leave unknown. Do not enter zero for unknown spend. Caddy serves HTTPS and proxies only to localhost. Keep /etc/pisot/control.json private. Never upload that file or the state file.

## Cutover

- Visit the HTTPS hostname. Verify sign-in succeeds only for your allowed account. Check unauthenticated /state returns 401, and a signed-out or wrong-origin POST cannot send commands. Compare all four provider states and costs with the cloud consoles. The public dashboard's Control button remembers only the hostname on the current browser. Shift-click to change it.
- Check that the worker budget guards, checkpoint persistence and boot scripts are functional. Disable the old PC task PisotCloudWatchdog and any other automatic restarters before enabling writes. Otherwise a manual stop can be undone.
- Use sudoedit /etc/pisot/control.json to change enabled to true, then run sudo systemctl restart pisot-control. Set the fleet and node limits before selecting Manage. Test one worker first, including checkpoint recovery. Arm automatic recovery last.
- Pause requests a provider VM stop. It does not flush the solver first. Restart is a provider reboot or GCP reset. Unsaved work can be lost. Resume is an explicit operator start and can use historical spend for stopped nodes. Verify spend and remaining work before clicking. Stop all latches all four workers paused and disarms recovery before issuing individual stop requests. Check the activity log and confirm actual states. A provider may reject a command.
- Polling takes 30 seconds plus provider latency. A stopped managed worker can restart only with recent active work, available budget and valid telemetry. Missing feeds, decreasing counters or stale data block automatic starts. Recovery is limited to three attempts with a 120-second cooldown. Frozen work is flagged after ten minutes without counter change and requires human review.
- The budget guard uses cumulative feed estimates and requests stops at 95% for managed nodes. A stale feed can delay a stop. It cannot guarantee a billing ceiling. Keep independent worker guards. Optional alert_url in the private config accepts an HTTPS endpoint such as a private ntfy topic for best-effort latest-event alerts. Full events go to journald.
- To disarm in an emergency use the cloud consoles to stop the controller first, then the workers. A controller outage leaves running workers under their local safeguards. Inspect sudo journalctl -u pisot-control and sudo systemctl status caddy. One controller is a single point of failure.

## Offline checks

Run python3 cluster/control/test_engine.py. The test doubles issue no external commands. Google login, Caddy, IAM federation, DNS, browser layout and real VM transitions still require a staging check. The tools do not deploy or update search binaries.
