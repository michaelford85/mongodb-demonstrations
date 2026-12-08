#!/usr/bin/env bash
# Anonymization check for the mcp-server-latency-lab subfolder.
#
# 1. Greps the subfolder (case-insensitive) for every pattern in
#    .denylist.local (one regex per line; blank lines and #-comments skipped).
# 2. Scans for connection-string credentials, 24-char hex ids, and
#    *.mongodb.net hostnames outside allowed placeholder contexts.
#
# Usage: scripts/check_anonymization.sh    (run from the subfolder or anywhere)
# Exits non-zero on any hit.

set -euo pipefail

SUBDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/mcp-server-latency-lab"
if [ ! -d "$SUBDIR" ]; then
  # maybe invoked from inside the subfolder
  SUBDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
DENYLIST="$SUBDIR/.denylist.local"
ALLOWED_HOSTS="$SUBDIR/.env.example"

fail=0

if [ ! -f "$DENYLIST" ]; then
  echo "error: $DENYLIST not found" >&2
  exit 2
fi

# ── 1. denylist patterns ─────────────────────────────────────────────
patterns=$(grep -vE '^\s*(#|$)' "$DENYLIST" || true)
if [ -n "$patterns" ]; then
  echo "== denylist scan =="
  # shellcheck disable=SC2086
  if rg -i -n -f <(printf '%s\n' "$patterns") "$SUBDIR" \
       -g '!.denylist.local' -g '!node_modules' -g '!results' -g '!logs' \
       -g '!.venv' -g '!package-lock.json' -g '!.pytest_cache'; then
    echo "FAIL: denylist term(s) found" >&2
    fail=1
  else
    echo "OK: no denylist hits"
  fi
else
  echo "warn: .denylist.local has no patterns yet; only structural scans run"
fi

# ── 2. structural scans ──────────────────────────────────────────────
echo "== connection-string credential scan =="
# mongodb(+srv)://user:password@ with a non-placeholder credential.
# Allowed: example.com hosts (synthetic test URIs) and <password> placeholders.
hits=$(rg -i -n 'mongodb(\+srv)?://[^/\s"<]*:[^@/\s"<]+@' "$SUBDIR" \
     -g '!.denylist.local' -g '!node_modules' -g '!results' -g '!logs' -g '!.venv' || true)
hits=$(printf '%s\n' "$hits" | grep -v -i 'example\.\|<password>\|user:password@' || true)
if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  echo "FAIL: connection string with embedded credentials found" >&2
  fail=1
else
  echo "OK: no credentialed connection strings"
fi

echo "== 24-char hex id scan (outside fixtures and .env.example) =="
if rg -n '\b[0-9a-f]{24}\b' "$SUBDIR" \
     -g '!node_modules' -g '!results' -g '!logs' -g '!.venv' \
     -g '!package-lock.json' -g '!data/sample_lookups.json' \
     -g '!data/generated'; then
  echo "FAIL: possible 24-character hex identifier found" >&2
  fail=1
else
  echo "OK: no 24-char hex ids"
fi

echo "== *.mongodb.net hostname scan (allowed only as placeholders in .env.example) =="
hits=$(rg -i -n '[a-z0-9.-]+\.mongodb\.net' "$SUBDIR" \
     -g '!node_modules' -g '!results' -g '!logs' -g '!.venv' \
     -g '!package-lock.json' --glob '!.env.example' || true)
if [ -n "$hits" ]; then
  echo "$hits"
  echo "FAIL: *.mongodb.net hostname outside .env.example" >&2
  fail=1
else
  echo "OK: no cluster hostnames outside .env.example"
fi
if rg -i -n '<cluster-host>|<your-' "$ALLOWED_HOSTS" >/dev/null 2>&1; then
  echo "OK: .env.example contains only placeholder hostnames"
else
  echo "warn: verify .env.example still uses placeholders"
fi

if [ "$fail" -ne 0 ]; then
  echo "anonymization check FAILED" >&2
  exit 1
fi
echo "anonymization check PASSED"
