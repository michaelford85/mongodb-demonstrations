#!/usr/bin/env bash
# Store the Atlas connection strings in Secret Manager (run once after
# `make foundation`, before `make app`).
#
# The Terraform outputs give the cluster host; the app_user password lives in
# Terraform state, so this script assembles the full URI and versions the
# secrets. Never prints credentials.
set -euo pipefail
cd "$(dirname "$0")/../terraform/00-foundation"

# shellcheck disable=SC1091
source ../.env 2>/dev/null || true

if [ -n "${ATLAS_PROJECT_ID:-}" ]; then
  export TF_VAR_atlas_project_id="$ATLAS_PROJECT_ID"
fi
if [ -n "${ATLAS_PUBLIC_KEY:-}" ] && [ -z "${MONGODB_ATLAS_PUBLIC_KEY:-}" ]; then
  export MONGODB_ATLAS_PUBLIC_KEY="$ATLAS_PUBLIC_KEY"
fi
if [ -n "${ATLAS_PRIVATE_KEY:-}" ] && [ -z "${MONGODB_ATLAS_PRIVATE_KEY:-}" ]; then
  export MONGODB_ATLAS_PRIVATE_KEY="$ATLAS_PRIVATE_KEY"
fi

echo "step 1/3: reading app_user password from terraform state..."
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
if [ -z "$PASS" ]; then
  echo "ERROR: could not read app password from terraform state" >&2
  exit 1
fi

echo "step 2/3: reading cluster host from outputs..."
HOST=$(terraform output -raw main_cluster_connection_string | sed 's#^mongodb+srv://##')
if [ -z "$HOST" ]; then
  echo "ERROR: main_cluster_connection_string output is empty" >&2
  exit 1
fi

PROJECT="${GCP_PROJECT_ID:-${ATLAS_PROJECT_ID:+${GCP_PROJECT_ID}}}"
PROJECT="${GCP_PROJECT_ID:?ERROR: set GCP_PROJECT_ID in .env}"

echo "step 3/3: adding secret version in project $PROJECT..."
URI="mongodb+srv://app_user:${PASS}@${HOST}/?retryWrites=true&w=majority"
printf '%s' "$URI" | gcloud secrets versions add mongodb-connection-string --data-file=- --project "$PROJECT"
echo "mongodb-connection-string secret version added."

if [ "${ENABLE_IN_COUNTRY:-0}" = "1" ]; then
  IC_HOST=$(terraform output -raw in_country_cluster_connection_string | sed 's#^mongodb+srv://##')
  printf '%s' "mongodb+srv://app_user:${PASS}@${IC_HOST}/" \
    | gcloud secrets versions add in-country-connection-string --data-file=- --project "$PROJECT"
  echo "in-country-connection-string secret version added."
fi
