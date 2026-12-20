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
read -rp 'Operator Google account email: ' operator
[[ "$operator" =~ ^[A-Za-z0-9._+-]+@gmail\.com$ ]] || exit 1
bucket="pisot-queue-$(openssl rand -hex 12)"
gcloud storage buckets create "gs://$bucket" --location="${zone%-*}" \
  --uniform-bucket-level-access --public-access-prevention
echo "Private bucket: $bucket"
prefix="projects/_/buckets/$bucket/objects"
gcloud storage buckets add-iam-policy-binding "gs://$bucket" --member="user:$operator" \
  --role=roles/storage.objectCreator \
  --condition="expression=resource.name.startsWith('$prefix/commands/'),title=SendCommand"
gcloud storage buckets add-iam-policy-binding "gs://$bucket" --member="user:$operator" \
  --role=roles/storage.objectViewer \
  --condition="expression=resource.name == '$prefix/panel/state.json',title=ReadState"
gcloud iam roles create pisotQueueAgent --project "$project" --title "Pisot queue controller" \
  --permissions storage.objects.get,storage.objects.create,storage.objects.delete --stage GA
gcloud storage buckets add-iam-policy-binding "gs://$bucket" --member="serviceAccount:$sa" \
  --role="projects/$project/roles/pisotQueueAgent"
policy=$(mktemp)
trap 'rm -f "$policy"' EXIT
echo '{"rule":[{"action":{"type":"Delete"},"condition":{"age":7,"matchesPrefix":["commands/"]}}]}' > "$policy"
gcloud storage buckets update "gs://$bucket" --lifecycle-file="$policy"
gcloud compute firewall-rules create pisot-panel-iap --network default --target-tags pisot-panel \
  --allow tcp:22 --source-ranges 35.235.240.0/20 --priority 800
gcloud compute firewall-rules create pisot-panel-deny --network default --target-tags pisot-panel \
  --action DENY --rules all --direction INGRESS --source-ranges 0.0.0.0/0 --priority 900
gcloud compute instances create "$name" --zone "$zone" --machine-type e2-small \
  --provisioning-model STANDARD --image-family debian-12 --image-project debian-cloud \
  --service-account "$sa" --scopes cloud-platform --tags pisot-panel \
  --metadata enable-oslogin=TRUE --shielded-secure-boot
echo "Panel bucket: $bucket"
echo "Google service account numeric ID for AWS:"
gcloud iam service-accounts describe "$sa" --format='value(uniqueId)'
echo "gcloud compute ssh $name --zone $zone --tunnel-through-iap"
