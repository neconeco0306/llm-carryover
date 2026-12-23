#!/bin/sh
# Usage: start a fresh server, then
#   sh repro.sh alone     asks target.json only
# restart the server, then
#   sh repro.sh after     asks the earlier request(s) first
# Set URL to test another address, and LLM_CARRYOVER_API_KEY if it needs a key.
set -eu
cd "$(dirname "$0")"
URL=${URL:-http://127.0.0.1:8098/v1}
ask() {
  curl -sS "$URL/chat/completions" -H 'Content-Type: application/json' \
    ${LLM_CARRYOVER_API_KEY:+-H "Authorization: Bearer $LLM_CARRYOVER_API_KEY"} -d @"$1"
}
case "${1:-}" in
  alone) ;;
  after) for f in before-1.json; do ask "$f" >/dev/null; done ;;
  *) echo "usage: sh repro.sh alone|after" >&2; exit 2 ;;
esac
ask target.json | python3 -c 'import json,sys
m = json.load(sys.stdin)["choices"][0]["message"]
print(m.get("reasoning_content") or m.get("reasoning") or "", m.get("content") or "", m.get("tool_calls") or "")'
