#!/usr/bin/env bash
# Store the Atlas connection strings in Secret Manager (run once after
# `make foundation`, before `make app`).
#
# The Terraform outputs give the cluster host; the app_user password lives in
# Terraform state, so this script assembles the full URI and versions the
# secrets. Never prints credentials.
set -euo pipefail
cd "$(dirname "$0")/../terraform/00-foundation"

source ../.env 2>/dev/null || true
[ -n "${ATLAS_PROJECT_ID:-}" ] && export TF_VAR_atlas_project_id="$ATLAS_PROJECT_ID"
[ -n "${ATLAS_PUBLIC_KEY:-}" ] && [ -z "${MONGODB_ATLAS_PUBLIC_KEY:-}" ] && export MONGODB_ATLAS_PUBLIC_KEY="$ATLAS_PUBLIC_KEY"
[ -n "${ATLAS_PRIVATE_KEY:-}" ] && [ -z "${MONGODB_ATLAS_PRIVATE_KEY:-}" ] && export MONGODB_ATLAS_PRIVATE_KEY="$ATLAS_PRIVATE_KEY"

# random_password stores the plaintext in tfstate (console prints
# "(sensitive value)", so read the JSON directly).
PASS=$(python3 - <<'PY'
import json
s = json.load(open("terraform.tfstate"))
for r in s.get("resources", []):
    if r["type"] == "random_password" and r["name"] == "app_password":
        print(r["instances"][0]["attributes"]["result"])
PY
)
[ -n "$PASS" ] || { echo "could not read app password from terraform state"; exit 1; }
HOST=$(terraform output -raw main_cluster_connection_string | sed 's#^mongodb+srv://##')

URI="mongodb+srv://app_user:${PASS}@${HOST}/?retryWrites=true&w=majority"
printf '%s' "$URI" | gcloud secrets versions add mongodb-connection-string --data-file=- --project "${GCP_PROJECT_ID:?GCP_PROJECT_ID must be set in .env}"
echo "mongodb-connection-string secret version added."

if [ "${ENABLE_IN_COUNTRY:-0}" = "1" ]; then
  IC_HOST=$(terraform output -raw in_country_cluster_connection_string | sed 's#^mongodb+srv://##')
  printf '%s' "mongodb+srv://app_user:${PASS}@${IC_HOST}/" \
    | gcloud secrets versions add in-country-connection-string --data-file=- --project "${GCP_PROJECT_ID}"
  echo "in-country-connection-string secret version added."
fi
