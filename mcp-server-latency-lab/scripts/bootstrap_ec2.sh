#!/usr/bin/env bash
# Bootstrap a fresh Ubuntu EC2 instance to run the MCP Server latency lab.
#
# Idempotent: safe to re-run; every step is skipped when already done.
# Assumes Ubuntu 22.04/24.04 with an IAM-less setup (no AWS CLI needed).
#
# Usage:
#   ./scripts/bootstrap_ec2.sh [--skip-system]
#
# What it does:
#   1. installs Docker, Node 22, Python venv support (apt)
#   2. installs the pinned MCP server (npm ci) and Python deps (venv)
#   3. generates the self-signed TLS cert for the proxy
#   4. prints the instance's public IP (for the Atlas IP access list)
#      and the SSH port-forward line for the Streamlit UI
#
# It never touches .env contents beyond creating it from .env.example if
# absent (fill in the ATLAS_URI_* values yourself).
set -euo pipefail
cd "$(dirname "$0")/.."

SKIP_SYSTEM="${1:-}"

echo "== 1. system packages =="
if [ "$SKIP_SYSTEM" != "--skip-system" ]; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq ca-certificates curl git python3-venv python3-pip >/dev/null
  if ! command -v docker >/dev/null; then
    curl -fsSL https://get.docker.com | sudo sh
    sudo usermod -aG docker "$USER"
    echo "NOTE: log out and back in (or 'newgrp docker') so docker works without sudo."
  fi
  if ! command -v node >/dev/null || [ "$(node -v | cut -dv -f2 | cut -d. -f1)" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - >/dev/null
    sudo apt-get install -y -qq nodejs >/dev/null
  fi
fi
docker --version; node --version; python3 --version

echo "== 2. pinned MCP server + Python deps =="
[ -d node_modules/mongodb-mcp-server ] || npm ci --no-audit --no-fund
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

echo "== 3. TLS cert for the proxy =="
./topology/gen_tls.sh

echo "== 4. environment =="
if [ ! -f .env ]; then
  cp .env.example .env
  echo "created .env from .env.example — fill in ATLAS_URI_RW / ATLAS_URI_RO / ATLAS_URI_CLEANUP"
else
  echo ".env already present; leaving it alone"
fi

echo "== 5. Atlas access list + UI access =="
PUBLIC_IP="$(curl -s --max-time 10 https://checkip.amazonaws.com || true)"
if [ -n "$PUBLIC_IP" ]; then
  echo "Add this instance's IP to the Atlas project's IP access list: ${PUBLIC_IP%%[$'\n']*}"
  echo "(prefer an Elastic IP so it doesn't rotate; a /32 entry is enough)"
fi
echo "UI (after 'streamlit run app/main.py'):  ssh -L 8501:127.0.0.1:8501 <user>@<this-host>"
echo "Never open port 8443/8501 in the security group; loopback + SSH forwarding only."

echo "== done =="
echo "Next:"
echo "  1. fill in .env (ATLAS_URI_RO required; ATLAS_URI_CLEANUP recommended)"
echo "  2. .venv/bin/python scripts/seed_atlas.py     # if the database is empty"
echo "  3. .venv/bin/python -m bench run --status     # ping should be single-digit ms in-region"
echo "  4. ./scripts/run_hop_checks.sh                # the three-point + gap-signature checks"
