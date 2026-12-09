#!/usr/bin/env bash
# Store the Atlas connection strings in Secret Manager (run once after
# `make foundation`, before `make app`).
#
# The Terraform outputs give the cluster host; the app_user password lives in
# Terraform state, so this script assembles the full URI and versions the
# secrets. Never prints credentials.
set -euo pipefail
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$SCRIPT_DIR/../terraform/00-foundation"

# shellcheck disable=SC1091
source "$SCRIPT_DIR/../.env" 2>/dev/null || true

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
# password is percent-encoded (RFC 3986) so special characters don't break the URI
URI=$(GCP_PROJECT="$GCP_PROJECT_ID" python3 - <<'PY'
import json, os, subprocess
from urllib.parse import quote_plus
s = json.load(open("terraform.tfstate"))
pw = next(r["instances"][0]["attributes"]["result"] for r in s.get("resources", [])
          if r["type"] == "random_password" and r["name"] == "app_password")
host = subprocess.run(["terraform", "output", "-raw", "main_cluster_connection_string"],
                      capture_output=True, text=True, check=True).stdout.strip()
host = host.removeprefix("mongodb+srv://")
print(f"mongodb+srv://app_user:{quote_plus(pw)}@{host}/?retryWrites=true&w=majority")
PY
)
if [ -z "$URI" ]; then
  echo "ERROR: could not read app password from terraform state" >&2
  exit 1
fi

PROJECT="${GCP_PROJECT_ID:?ERROR: set GCP_PROJECT_ID in .env}"

echo "step 2/3: adding secret version in project $PROJECT..."
printf '%s' "$URI" | gcloud secrets versions add mongodb-connection-string --data-file=- --project "$PROJECT"
echo "mongodb-connection-string secret version added."

if [ "${ENABLE_IN_COUNTRY:-0}" = "1" ]; then
  IC_HOST=$(terraform output -raw in_country_cluster_connection_string | sed 's#^mongodb+srv://##')
  printf '%s' "mongodb+srv://app_user:${PASS}@${IC_HOST}/" \
    | gcloud secrets versions add in-country-connection-string --data-file=- --project "$PROJECT"
  echo "in-country-connection-string secret version added."
fi
