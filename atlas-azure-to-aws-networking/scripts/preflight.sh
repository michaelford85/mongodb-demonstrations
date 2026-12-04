#!/usr/bin/env bash
# Read-only prerequisite check for this demo. Makes no changes anywhere.
set -u

PASS=0
FAIL=0
ok()   { printf '  PASS  %s\n' "$1"; PASS=$((PASS + 1)); }
bad()  { printf '  FAIL  %s\n' "$1"; FAIL=$((FAIL + 1)); }
note() { printf '        %s\n' "$1"; }

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Atlas credentials (and optional AWS_PROFILE) live in .env, git-ignored.
# set -a exports every variable defined in it.
ENV_FILE="${ENV_FILE:-$DIR/.env}"
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi
SUBSCRIPTION="${AZURE_SUBSCRIPTION_ID:-${ARM_SUBSCRIPTION_ID:-}}"
TMP_AZ_ERR="$(mktemp)"
trap 'rm -f "$TMP_AZ_ERR"' EXIT

echo "== Atlas-azure-to-aws-networking preflight (read-only) =="

# ── Tools ────────────────────────────────────────────────────────────────────
for tool in terraform aws az jq; do
  if command -v "$tool" >/dev/null 2>&1; then
    ok "$tool installed ($("$tool" --version 2>/dev/null | head -1))"
  else
    bad "$tool not installed"
  fi
done

# ── AWS ──────────────────────────────────────────────────────────────────────
if command -v aws >/dev/null 2>&1; then
  PROFILE="${AWS_PROFILE:-}"
  if IDENTITY="$(aws sts get-caller-identity --output json ${PROFILE:+"--profile" "$PROFILE"} 2>/dev/null)"; then
    ACCOUNT="$(echo "$IDENTITY" | jq -r '.Account')"
    ok "aws sts get-caller-identity succeeded (account ${ACCOUNT}${PROFILE:+, profile $PROFILE})"
  else
    bad "aws sts get-caller-identity failed - run 'aws login' or export AWS_PROFILE"
  fi
fi

# ── Azure ────────────────────────────────────────────────────────────────────
if command -v az >/dev/null 2>&1; then
  if ACCOUNT="$(az account show --output json 2>/dev/null)"; then
    CURRENT_SUB="$(echo "$ACCOUNT" | jq -r '.id')"
    ok "az account show succeeded (subscription ${CURRENT_SUB})"
    if [ -n "$SUBSCRIPTION" ] && [ "$SUBSCRIPTION" != "$CURRENT_SUB" ]; then
      bad "active subscription ${CURRENT_SUB} does not match target ${SUBSCRIPTION}"
      note "run: az account set --subscription ${SUBSCRIPTION}"
    fi
  else
    bad "az account show failed - run 'az login'"
  fi

  echo
  echo "-- Azure resource providers --"
  for NS in Microsoft.Network Microsoft.Compute; do
    if STATE="$(az provider show --namespace "$NS" --query registrationState -o tsv 2>"$TMP_AZ_ERR")"; then
      if [ "$STATE" = "Registered" ]; then
        ok "${NS} registered"
      else
        bad "${NS} is '${STATE}' - register with: az provider register --namespace ${NS}"
      fi
    else
      # The query itself failed (expired token, network, ...). Do not claim the
      # provider is unregistered - surface the underlying error instead.
      bad "${NS}: could not query registration state - is the az login still valid?"
      sed 's/^/        /' "$TMP_AZ_ERR" | head -3
    fi
  done
fi

# ── Atlas credentials ────────────────────────────────────────────────────────
echo
echo "-- Atlas credentials --"
if [ -n "${MONGODB_ATLAS_CLIENT_ID:-}" ] && [ -n "${MONGODB_ATLAS_CLIENT_SECRET:-}" ]; then
  ok "service account credentials set (MONGODB_ATLAS_CLIENT_ID / MONGODB_ATLAS_CLIENT_SECRET)"
elif [ -n "${MONGODB_ATLAS_PUBLIC_API_KEY:-}" ] && [ -n "${MONGODB_ATLAS_PRIVATE_API_KEY:-}" ]; then
  ok "API key credentials set (MONGODB_ATLAS_PUBLIC_API_KEY / MONGODB_ATLAS_PRIVATE_API_KEY)"
elif [ -n "${MONGODB_ATLAS_PUBLIC_KEY:-}" ] && [ -n "${MONGODB_ATLAS_PRIVATE_KEY:-}" ]; then
  note "MONGODB_ATLAS_PUBLIC_KEY / MONGODB_ATLAS_PRIVATE_KEY set; the provider reads"
  note "MONGODB_ATLAS_PUBLIC_API_KEY / MONGODB_ATLAS_PRIVATE_API_KEY - re-export under those names,"
  note "or pass them as TF_VAR_atlas_public_key / TF_VAR_atlas_private_key."
else
  bad "no Atlas credentials found in the environment"
  note "preferred: export MONGODB_ATLAS_CLIENT_ID / MONGODB_ATLAS_CLIENT_SECRET (service account)"
  note "fallback:  export MONGODB_ATLAS_PUBLIC_API_KEY / MONGODB_ATLAS_PRIVATE_API_KEY"
  note "or: cp .env.example .env and fill in the credentials (the scripts source it)"
fi

if grep -q 'REPLACE_WITH_ORG_ID' "$DIR/terraform.tfvars" 2>/dev/null; then
  bad "terraform.tfvars still contains the placeholder atlas_org_id"
elif [ ! -f "$DIR/terraform.tfvars" ]; then
  note "no terraform.tfvars found - atlas_org_id must come from a -var or tfvars file"
else
  ok "terraform.tfvars exists"
fi

# ── SSH key ──────────────────────────────────────────────────────────────────
SSH_KEY="$(grep -E '^\s*ssh_public_key_path' "$DIR/terraform.tfvars" 2>/dev/null | cut -d'"' -f2)"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_rsa.pub}"
SSH_KEY="${SSH_KEY/#\~/$HOME}" # expand leading ~
if [ -f "$SSH_KEY" ]; then
  ok "SSH public key found at $SSH_KEY"
else
  bad "SSH public key not found at $SSH_KEY (set ssh_public_key_path)"
fi

echo
echo "Summary: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
