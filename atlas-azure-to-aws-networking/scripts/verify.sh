#!/usr/bin/env bash
# Connectivity verification. Runs checks on the Azure test VM via
# `az vm run-command invoke` (no inbound SSH needed) plus two read-only
# workstation checks for Option 2. Prints a PASS/FAIL table against the
# EXPECTED result for each enabled option.
#
# The database password is read from terraform outputs and injected into the
# remote script; it is never echoed to the terminal.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Atlas credentials (and optional AWS_PROFILE) live in .env, git-ignored.
# set -a exports every variable defined in it.
ENV_FILE="${ENV_FILE:-$DIR/.env}"
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi
cd "$DIR"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ── Read terraform outputs ───────────────────────────────────────────────────
OUT_JSON="$(terraform output -json)"
JQ="jq -r"

opt1="$(echo "$OUT_JSON" | jq -r '.enabled_options.value | index("option1-public-tls") != null')"
opt2="$(echo "$OUT_JSON" | jq -r '.enabled_options.value | index("option2-private-vpn") != null')"
RG="$(echo "$OUT_JSON" | jq -r '.azure_resource_group.value')"
VM="$(echo "$OUT_JSON" | jq -r '.azure_vm_name.value')"
NAT_IP="$(echo "$OUT_JSON" | jq -r '.nat_public_ip.value')"
STANDARD_SRV="$(echo "$OUT_JSON" | jq -r '.atlas_standard_srv.value // empty')"
PRIVATE_SRV="$(echo "$OUT_JSON" | jq -r '.atlas_private_endpoint_srv.value // empty')"
DB_USER="$(echo "$OUT_JSON" | jq -r '.db_username.value')"
DB_PW="$(echo "$OUT_JSON" | jq -r '.db_password.value')"
AWS_VPC_CIDR="$(echo "$OUT_JSON" | jq -r '.aws_vpc_cidr.value // empty')"
AWS_REGION="$(echo "$OUT_JSON" | jq -r '.aws_region.value')"
VPN_CONN_ID="$(echo "$OUT_JSON" | jq -r '.aws_vpn_connection_id.value // empty')"

# ── Remote check script (runs on the VM) ─────────────────────────────────────
# The generated password is prepended as an export line (single-quoted; the
# password charset from random_password contains no single quotes, so the
# assignment is injection-safe). It is never echoed to the terminal; it only
# exists in the script sent to run-command.
{
  printf "export MONGO_PW='%s'\n" "$DB_PW"
  cat > "$TMP/remote.sh" <<REMOTE
set -u
USER='$DB_USER'

# 1. Egress IP through the NAT gateway.
EGRESS="\$(curl -s --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')"
echo "EGRESS=\$EGRESS"

# 2. Resolve the standard SRV string (option 1).
if [ -n "$STANDARD_SRV" ]; then
  SRV_HOST="$STANDARD_SRV"
  SRV_HOST="\${SRV_HOST#mongodb+srv://}"; SRV_HOST="\${SRV_HOST%%/*}"; SRV_HOST="\${SRV_HOST%%\?*}"
  echo "DIG_STANDARD_SRV=\$(dig +short _mongodb._tcp.\$SRV_HOST SRV | tr '\n' ';')"
  dig +short _mongodb._tcp.\$SRV_HOST SRV | awk '{print \$NF}' | sed 's/\.$//' | while read -r H; do
    echo "DIG_STANDARD_HOST=\$H -> \$(dig +short \$H | tr '\n' ';')"
  done
  FIRST_HOST="\$(dig +short _mongodb._tcp.\$SRV_HOST SRV | head -1 | awk '{print \$NF}' | sed 's/\.$//')"
  echo "TLS_BRIEF=\$(echo | openssl s_client -connect \${FIRST_HOST}:27017 -brief 2>&1 | grep -i 'Protocol version' || echo 'tls-check-failed')"
fi

# 3. Resolve the private-endpoint SRV string (option 2).
if [ -n "$PRIVATE_SRV" ]; then
  PRV_HOST="$PRIVATE_SRV"
  PRV_HOST="\${PRV_HOST#mongodb+srv://}"; PRV_HOST="\${PRV_HOST%%/*}"; PRV_HOST="\${PRV_HOST%%\?*}"
  echo "DIG_PRIVATE_SRV=\$(dig +short _mongodb._tcp.\$PRV_HOST SRV | tr '\n' ';')"
  dig +short _mongodb._tcp.\$PRV_HOST SRV | awk '{print \$NF}' | sed 's/\.$//' | while read -r H; do
    echo "DIG_PRIVATE_HOST=\$H -> \$(dig +short \$H | tr '\n' ';')"
  done
fi

# 4. mongosh pings. The password travels in the run-command environment only.
if [ -n "$STANDARD_SRV" ] && [ -n "\$MONGO_PW" ]; then
  R1="\$(mongosh "$STANDARD_SRV" --username "\$USER" --password "\$MONGO_PW" --authenticationDatabase admin \\
    --quiet --eval 'db.runCommand({ping:1}).ok' 2>&1 | tail -1)"
  echo "PING_STANDARD=\$R1"
fi
if [ -n "$PRIVATE_SRV" ] && [ -n "\$MONGO_PW" ]; then
  R2="\$(mongosh "$PRIVATE_SRV" --username "\$USER" --password "\$MONGO_PW" --authenticationDatabase admin \\
    --quiet --eval 'db.runCommand({ping:1}).ok' 2>&1 | tail -1)"
  echo "PING_PRIVATE=\$R2"
fi

# 5. Insert and read back one document, using whichever path answers.
if [ -n "\$MONGO_PW" ]; then
  URI="$STANDARD_SRV"; [ -z "\$URI" ] && URI="$PRIVATE_SRV"
  if [ -n "\$URI" ]; then
    PATH_USED="option2-private-vpn"
    [ "\$URI" = "$STANDARD_SRV" ] && PATH_USED="option1-public-tls"
    CHECK_PATH="\$PATH_USED" mongosh "\$URI" --username "\$USER" --password "\$MONGO_PW" --authenticationDatabase admin --quiet \\
      --eval 'c = db.getSiblingDB("demo").connectivity_check; c.insertOne({path: process.env.CHECK_PATH, at: new Date()}); printjson(c.findOne({}, {sort: {_id: -1}}))' \\
      2>&1 | tail -5
  fi
fi
REMOTE
}
chmod 600 "$TMP/remote.sh"

echo "== Running checks on ${VM} (this takes a minute or two) =="
az vm run-command invoke \
  --resource-group "$RG" --name "$VM" \
  --command-id RunShellScript \
  --scripts "@$TMP/remote.sh" \
  -o json > "$TMP/invocation.json"

# On run-command failure the JSON shape differs; capture whatever came back.
jq -r '.value[0].message // empty' "$TMP/invocation.json" > "$TMP/remote.out" || true
if [ ! -s "$TMP/remote.out" ]; then
  echo "run-command returned no message - raw response:"
  cat "$TMP/invocation.json"
  exit 1
fi
cat "$TMP/remote.out"

# ── Evaluate results ─────────────────────────────────────────────────────────
echo
echo "==================== RESULTS ===================="
declare -a TABLE=()

IP_IN_CIDR="$(python3 - "$AWS_VPC_CIDR" <<'PY'
import sys, ipaddress
net = ipaddress.ip_network(sys.argv[1]) if sys.argv[1] else None
print(net) if net else print("")
PY
)"

egress="$(grep -o 'EGRESS=[0-9.]*' "$TMP/remote.out" | cut -d= -f2)"
if [ "$opt1" = "true" ]; then
  [ "$egress" = "$NAT_IP" ] && TABLE+=("PASS|Egress IP via NAT gateway|expected $NAT_IP|got ${egress:-none}") \
    || TABLE+=("FAIL|Egress IP via NAT gateway|expected $NAT_IP|got ${egress:-none}")
else
  [ "$egress" = "$NAT_IP" ] && TABLE+=("PASS|Egress IP via NAT gateway|expected $NAT_IP|got $egress") \
    || TABLE+=("FAIL|Egress IP via NAT gateway|expected $NAT_IP|got ${egress:-none}")
fi

tls="$(grep 'TLS_BRIEF=' "$TMP/remote.out" | cut -d= -f2- | tr -s ' ')"
if [ "$opt1" = "true" ]; then
  echo "$tls" | grep -qiE '1\.[23]' && TABLE+=("PASS|Option 1: TLS negotiated to Atlas|TLS 1.2/1.3|${tls:-none}") \
    || TABLE+=("FAIL|Option 1: TLS negotiated to Atlas|TLS 1.2/1.3|${tls:-none}")
fi

ping_std="$(grep 'PING_STANDARD=' "$TMP/remote.out" | cut -d= -f2-)"
if [ "$opt1" = "true" ]; then
  [ "$ping_std" = "1" ] && TABLE+=("PASS|Option 1: mongosh ping over public SRV|ping ok|got ${ping_std:-none}") \
    || TABLE+=("FAIL|Option 1: mongosh ping over public SRV|ping ok|got ${ping_std:-error}")
elif [ -n "$STANDARD_SRV" ]; then
  # Intentional negative test: no access list entry, public path must fail.
  [ "$ping_std" != "1" ] && TABLE+=("PASS|Option 1 (negative test): public ping BLOCKED by access list|must fail|as expected") \
    || TABLE+=("FAIL|Option 1 (negative test): public ping BLOCKED by access list|must fail|ping unexpectedly succeeded")
fi

if [ "$opt2" = "true" ]; then
  ping_prv="$(grep 'PING_PRIVATE=' "$TMP/remote.out" | cut -d= -f2-)"
  [ "$ping_prv" = "1" ] && TABLE+=("PASS|Option 2: mongosh ping over private SRV|ping ok|got $ping_prv") \
    || TABLE+=("FAIL|Option 2: mongosh ping over private SRV|ping ok|got ${ping_prv:-error}")

  # Private hostnames should resolve into the AWS VPC CIDR.
  PRIV_IPS="$(grep 'DIG_PRIVATE_HOST=' "$TMP/remote.out" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | sort -u | tr '\n' ' ')"
  if [ -n "$PRIV_IPS" ] && [ -n "$IP_IN_CIDR" ]; then
    if python3 - "$AWS_VPC_CIDR" $PRIV_IPS <<'PY' 2>/dev/null
import sys, ipaddress
net = ipaddress.ip_network(sys.argv[1])
ok = all(ipaddress.ip_address(p) in net for p in sys.argv[2:])
sys.exit(0 if ok else 1)
PY
    then
      TABLE+=("PASS|Option 2: private hostnames resolve inside $AWS_VPC_CIDR|private IPs|$PRIV_IPS")
    else
      TABLE+=("FAIL|Option 2: private hostnames resolve inside $AWS_VPC_CIDR|private IPs|public IP(s): $PRIV_IPS - see README DNS section")
    fi
  else
    TABLE+=("FAIL|Option 2: private hostnames resolve inside $AWS_VPC_CIDR|private IPs|no host dig output")
  fi
fi

printf '%-6s %-55s %-15s %s\n' RESULT CHECK EXPECTED OBSERVED
for row in "${TABLE[@]}"; do
  IFS='|' read -r s c e o <<< "$row"
  printf '%-6s %-55s %-15s %s\n' "$s" "$c" "$e" "$o"
done

# ── Workstation-side checks (Option 2, read-only) ─────────────────────────────
if [ "$opt2" = "true" ]; then
  echo
  echo "== VM NIC effective route table (AWS VPC CIDR should point at VirtualNetworkGateway) =="
  NIC_NAME="$(az network nic list --resource-group "$RG" --query '[0].name' -o tsv)"
  az network nic show-effective-route-table --resource-group "$RG" --name "$NIC_NAME" \
    -o table | grep -iE "$IP_IN_CIDR|VirtualNetworkGateway|Source|State|Address" || true

  echo
  echo "== AWS VPN tunnel status =="
  if [ -n "$VPN_CONN_ID" ]; then
    aws ec2 describe-vpn-connections \
      --vpn-connection-ids "$VPN_CONN_ID" --region "$AWS_REGION" \
      --query 'VpnConnections[].VgwTelemetry[].{tunnel:OutsideIpAddress,status:Status,lastChange:LastStatusChangeTime}' \
      --output table
  fi
fi

echo
echo "Done. A document with the path used and a timestamp was inserted into demo.connectivity_check."
