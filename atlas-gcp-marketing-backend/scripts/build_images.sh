#!/usr/bin/env bash
# Build container images with Cloud Build and push to Artifact Registry.
# Scripts are used only for what Terraform can't do well (image builds).
set -euo pipefail

PROJECT="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID (or ATLAS_PROJECT_ID) in .env}"
REGION="${GCP_REGION:-us-central1}"
REPO="marketing-demo"
TAG="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}"

for svc in api sync loadtest; do
  echo "=== building ${svc} ==="
  cat > "/tmp/cloudbuild-${svc}.yaml" <<EOF
steps:
- name: 'gcr.io/cloud-builders/docker'
  args: ['build', '-t', '${TAG}/${svc}:latest', '-f', '${svc}/Dockerfile', '.']
images: ['${TAG}/${svc}:latest']
EOF
  gcloud builds submit --project "$PROJECT" --config "/tmp/cloudbuild-${svc}.yaml" .
done

echo "Images pushed to Artifact Registry:"
gcloud artifacts docker images list "$TAG" --project "$PROJECT" 2>/dev/null || true
