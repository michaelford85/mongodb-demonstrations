#!/usr/bin/env bash
# Load seed data. Reads the Atlas URI from Terraform output or MONGODB_URI.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${MONGODB_URI:-}" ]; then
  MONGODB_URI=$(cd terraform/00-foundation && terraform output -raw mongodb_connection_string)
fi

python seed/seed.py --uri "$MONGODB_URI" --scale "${SEED_SCALE:-small}"
