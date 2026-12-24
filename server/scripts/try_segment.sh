#!/usr/bin/env bash
# Sends scripts/sample_segment.json to a running server and prints the result.
# Usage: scripts/try_segment.sh [server-url] [style]
# From WSL, the Windows-hosted server is usually reachable at http://127.0.0.1:8765
# (WSL localhost forwarding) - otherwise use the Windows host IP.
set -euo pipefail
SERVER="${1:-http://127.0.0.1:8765}"
STYLE="${2:-}"
BODY="$(cat "$(dirname "$0")/sample_segment.json")"
if [[ -n "$STYLE" ]]; then
  BODY="$(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); d["style"]=sys.argv[2]; print(json.dumps(d))' "$BODY" "$STYLE")"
fi
curl -sS -X POST "$SERVER/segment" -H 'Content-Type: application/json' -d "$BODY" | python3 -m json.tool
