#!/usr/bin/env bash
# Run from Google Cloud Shell, in the worker project. Creates billable resources.
set -euo pipefail
project=$(gcloud config get-value project)
zone=${ZONE:-us-central1-a}
name=pisot-orchestrator
sa="$name@$project.iam.gserviceaccount.com"
worker=${WORKER:-pisot-t12}
wzone=${WORKER_ZONE:-us-central1-a}
gcloud compute instances describe "$worker" --zone "$wzone" >/dev/null
echo "Project $project. Standard e2-small in $zone. Target worker $worker in $wzone."
read -rp "Type CREATE to provision: " answer
[[ "$answer" == CREATE ]] || exit 1
gcloud iam service-accounts create "$name"
gcloud iam roles create pisotWorkerPower --project "$project" --title "Pisot worker power" \
  --permissions compute.instances.get,compute.instances.start,compute.instances.stop,compute.instances.reset --stage GA
gcloud compute instances add-iam-policy-binding "$worker" --zone "$wzone" \
  --member "serviceAccount:$sa" --role "projects/$project/roles/pisotWorkerPower"
gcloud compute addresses create "$name" --region "${zone%-*}"
ip=$(gcloud compute addresses describe "$name" --region "${zone%-*}" --format='value(address)')
gcloud compute firewall-rules create pisot-panel-web --network default --target-tags pisot-panel \
  --priority 800 --allow tcp:80,tcp:443 --source-ranges 0.0.0.0/0
gcloud compute firewall-rules create pisot-panel-iap --network default --target-tags pisot-panel \
  --allow tcp:22 --source-ranges 35.235.240.0/20 --priority 800
gcloud compute firewall-rules create pisot-panel-deny --network default --target-tags pisot-panel \
  --action DENY --rules all --direction INGRESS --source-ranges 0.0.0.0/0 --priority 900
gcloud compute instances create "$name" --zone "$zone" --machine-type e2-small \
  --provisioning-model STANDARD --image-family debian-12 --image-project debian-cloud \
  --service-account "$sa" --scopes cloud-platform --address "$ip" --tags pisot-panel \
  --metadata enable-oslogin=TRUE --shielded-secure-boot
echo "DNS A record: $ip"
echo "Google service account numeric ID for AWS:"
gcloud iam service-accounts describe "$sa" --format='value(uniqueId)'
echo "gcloud compute ssh $name --zone $zone --tunnel-through-iap"
