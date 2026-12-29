#!/bin/bash
# Puts the website on Google Cloud Run: ./deploy.sh PROJECT
# It runs as 5 services of at most one instance each (see copies.py), and saves games in Firestore (see saves.py).
# Who may open the site stays as it is; new services are private. Games in progress go on.
#
# Needed once for a project, before the first time:
#   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
#     firestore.googleapis.com --project=PROJECT
#   gcloud iam service-accounts create game-site --project=PROJECT
#   gcloud firestore databases create --location=us-central1 --type=firestore-native --project=PROJECT
#   gcloud firestore fields ttls update expires --collection-group=games --enable-ttl --async --project=PROJECT
#   gcloud projects add-iam-policy-binding PROJECT --role=roles/datastore.user --condition=None \
#     --member=serviceAccount:game-site@PROJECT.iam.gserviceaccount.com
set -euo pipefail
cd "$(dirname "$0")"
PROJECT=${1:?Usage: ./deploy.sh PROJECT}
REGION=us-central1
COUNT=5

name() { if [ "$1" = 1 ]; then echo game-emporium; else echo "game-emporium-$1"; fi; }

number=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
copies=""
for n in $(seq $COUNT); do copies="$copies https://$(name "$n")-$number.$REGION.run.app"; done
image=$REGION-docker.pkg.dev/$PROJECT/cloud-run-source-deploy/site:$(date +%Y%m%d-%H%M%S)

echo "Packaging the site..."
gcloud builds submit . --project="$PROJECT" --tag="$image" --quiet --suppress-logs

deploy() {
  gcloud run deploy "$(name "$1")" --image="$image" --project="$PROJECT" --region=$REGION --quiet \
    --service-account="game-site@$PROJECT.iam.gserviceaccount.com" \
    --cpu=1 --memory=1Gi --min-instances=0 --max-instances=1 --max=1 --no-session-affinity \
    --no-cpu-throttling --execution-environment=gen2 \
    --set-env-vars="COPY=$1,DATABASE=$PROJECT,COPIES=${copies# }" >/dev/null 2>"$logs/$1" || { cat "$logs/$1" >&2; return 1; }
  echo "Copy $1 is ready."
}

logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
jobs=()
for n in $(seq 2 $COUNT); do deploy "$n" & jobs+=($!); done
for job in "${jobs[@]}"; do wait "$job"; done
deploy 1  # last, because it sends people on to the others
echo "Done: https://$(name 1)-$number.$REGION.run.app"
