#!/usr/bin/env bash
# Load seed data. On GCP the Cloud Run `seed` job does this with an injected
# secret; this local path assembles the app_user URI from Terraform state.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${MONGODB_URI:-}" ]; then
  cd terraform/00-foundation
  PASS=$(echo 'random_password.app_password.result' | terraform console 2>/dev/null | head -1 | tr -d '"')
  HOST=$(terraform output -raw main_cluster_connection_string | sed 's#^mongodb+srv://##')
  cd ../..
  export MONGODB_URI="mongodb+srv://app_user:${PASS}@${HOST}/?retryWrites=true&w=majority"
fi

python seed/seed.py --uri "$MONGODB_URI" --scale "${SEED_SCALE:-small}" \
  ${GCP_PROJECT_ID:+--project "$GCP_PROJECT_ID"}
