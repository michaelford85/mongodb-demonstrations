#!/usr/bin/env bash
# Build container images with Cloud Build and push to Artifact Registry.
# Scripts are used only for what Terraform can't do well (image builds).
set -euo pipefail

PROJECT="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID (or ATLAS_PROJECT_ID) in .env}"
REGION="${GCP_REGION:-us-central1}"
REPO="marketing-demo"
TAG="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}"
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
BUILD_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

# Cloud Build stages sources in gs://PROJECT_cloudbuild; the build service
# account needs object access there (idempotent grant).
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member "serviceAccount:${BUILD_SA}" \
  --role roles/storage.objectAdmin \
  --condition=None -q >/dev/null 2>&1 || \
  echo "(note: could not grant storage.objectAdmin to ${BUILD_SA}; if the build fails with storage.objects.get denied, grant it manually)"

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
