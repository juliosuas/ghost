#!/usr/bin/env bash
# Reproducible local self-audit demo for Ghost 1.0.0 using synthetic sample data.
# Makes zero external network calls and never targets real third-party accounts.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GHOST_BIN="${GHOST_BIN:-ghost}"
TMP_DIR="$(mktemp -d -t ghost-self-audit-demo-XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT

export GHOST_HOME="$TMP_DIR/home"
export NO_COLOR=1

echo "==> 1. Fresh environment: ghost doctor must fail closed (exit 1)"
set +e
env -u GHOST_SECRET_KEY -u GHOST_API_TOKEN -u GHOST_HOST -u GHOST_CORS_ORIGINS \
  GHOST_HOME="$GHOST_HOME" "$GHOST_BIN" doctor --json > "$TMP_DIR/doctor-fail.json"
RC=$?
set -e
if [ "$RC" -ne 1 ]; then
  echo "Expected ghost doctor to exit 1 on missing secrets, got $RC" >&2
  exit 1
fi
echo "Confirmed fail-closed exit code: $RC"

echo "==> 2. Loopback + secret + token: ghost doctor --json must pass (exit 0)"
export GHOST_SECRET_KEY="demo-local-secret-key-not-default"
export GHOST_API_TOKEN="demo-local-api-token"
export GHOST_HOST="127.0.0.1"
"$GHOST_BIN" doctor --json > "$TMP_DIR/doctor-pass.json"
echo "Confirmed secure doctor pass (exit 0)"

echo "==> 3. Import synthetic sample case into local SQLite store"
"$GHOST_BIN" import "$REPO_ROOT/examples/sample-username-case.json"

echo "==> 4. List saved cases"
LIST_OUT="$("$GHOST_BIN" list)"
echo "$LIST_OUT"

CASE_ID="$(printf '%s
' "$LIST_OUT" | grep -Eo '[0-9a-f]{8}' | head -n 1)"
if [ -z "$CASE_ID" ]; then
  echo "Could not parse case ID from ghost list output" >&2
  exit 1
fi

echo "==> 5. Show saved case $CASE_ID"
"$GHOST_BIN" show "$CASE_ID"

echo "==> 6. Export portable JSON case file"
"$GHOST_BIN" export "$CASE_ID" --output "$TMP_DIR/demo-case.json"
echo "Demo completed cleanly with synthetic sample data."
