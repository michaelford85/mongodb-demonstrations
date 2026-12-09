#!/usr/bin/env bash
# Build container images with Cloud Build and push to Artifact Registry.
# Scripts are used only for what Terraform can't do well (image builds).
set -euo pipefail

PROJECT="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
REPO="marketing-demo"

for svc in api loadtest; do
  gcloud builds submit \
    --config=- \
    --project "$PROJECT" \
    --tag "${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/${svc}:latest" - <<EOF
steps:
- name: 'gcr.io/cloud-builders/docker'
  args: ['build', '-t', '${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/${svc}:latest',
         '-f', '${svc}/Dockerfile', '.']
images: ['${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/${svc}:latest']
EOF
done
echo "Images pushed to Artifact Registry."
