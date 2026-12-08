#!/usr/bin/env bash
# Generate a self-signed TLS cert for the local proxy. Output is gitignored.
# Usage: scripts/gen_tls.sh [out-dir]
set -euo pipefail
OUT_DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)/topology/certs}"
mkdir -p "$OUT_DIR"
if [ -f "$OUT_DIR/tls.crt" ]; then
  echo "TLS cert already exists at $OUT_DIR/tls.crt; keeping it"
  exit 0
fi
openssl req -x509 -newkey rsa:2048 -keyout "$OUT_DIR/tls.key" -out "$OUT_DIR/tls.crt" \
  -days 30 -nodes -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" 2>/dev/null
chmod 600 "$OUT_DIR/tls.key"
echo "Generated self-signed cert in $OUT_DIR (gitignored)"
