#!/usr/bin/env bash
# Destroy helper. NEVER runs destroy without an explicit y/N confirmation.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Atlas credentials (and optional AWS_PROFILE) live in .env, git-ignored.
# set -a exports every variable defined in it.
ENV_FILE="${ENV_FILE:-$DIR/.env}"
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi
cd "$DIR"

echo "This destroys ALL resources created by this demo (cluster, VPN, VM, endpoints, project)."
echo "Nothing here is worth keeping - but double-check you are in the right state directory."
echo
read -r -p "Type 'destroy' to confirm: " ANSWER
[ "$ANSWER" = "destroy" ] || { echo "Aborted."; exit 1; }

terraform destroy -input=false
