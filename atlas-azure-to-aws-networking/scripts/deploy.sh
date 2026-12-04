#!/usr/bin/env bash
# Deploy helper. NEVER runs apply without an explicit y/N confirmation.
#   deploy.sh option1 | option2 | both
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DIR"

MODE="${1:-}"
case "$MODE" in
  option1) TOGGLES=(-var="enable_option1_public_tls=true" -var="enable_option2_private_vpn=false") ;;
  option2) TOGGLES=(-var="enable_option1_public_tls=false" -var="enable_option2_private_vpn=true") ;;
  both)    TOGGLES=(-var="enable_option1_public_tls=true" -var="enable_option2_private_vpn=true") ;;
  *)
    echo "usage: $0 option1|option2|both" >&2
    exit 2
    ;;
esac

echo "== terraform plan ($MODE) =="
terraform plan -input=false -out=tfplan "${TOGGLES[@]}"

echo
read -r -p "Apply the plan above? (y/N) " ANSWER
if [ "$ANSWER" = "y" ] || [ "$ANSWER" = "Y" ]; then
  terraform apply tfplan
else
  echo "Aborted - nothing was applied. The saved plan is in tfplan."
  exit 1
fi

echo
echo "Next: ./scripts/verify.sh"
