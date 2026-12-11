#!/bin/bash
set -euo pipefail
BASE="$1"
fail=0
check() {
  local label="$1"; shift
  if "$@"; then echo "PASS $label"; else echo "FAIL $label"; fail=1; fi
}
check "index" curl -fsS -o /dev/null "$BASE/"
check "token" bash -c 'curl -fsS "$0/api/token" | python3 -c "import json,sys; assert json.load(sys.stdin)[\"token\"]" ' "$BASE"
check "packages" bash -c 'curl -fsS "$0/api/packages" | python3 -c "import json,sys; d=json.load(sys.stdin); assert \"packages\" in d and d[\"packages\"]; assert \"leaf\" in d[\"packages\"][0]; assert \"size_mb\" in d[\"packages\"][0]"' "$BASE"
check "services" bash -c 'curl -fsS "$0/api/services" | python3 -c "import json,sys; assert \"services\" in json.load(sys.stdin)"' "$BASE"
check "doctor" bash -c 'curl -fsS "$0/api/doctor" | python3 -c "import json,sys; assert \"output\" in json.load(sys.stdin)"' "$BASE"
check "config" bash -c 'curl -fsS "$0/api/config" | python3 -c "import json,sys; assert \"output\" in json.load(sys.stdin)"' "$BASE"
check "cleanup-preview" bash -c 'curl -fsS "$0/api/cleanup/preview" | python3 -c "import json,sys; assert \"lines\" in json.load(sys.stdin)"' "$BASE"
check "unauthorized-post" bash -c 'code=$(curl -sS -o /dev/null -w "%{http_code}" -X POST -H "Content-Type: application/json" -d "{}" "$0/api/update"); test "$code" = "403"' "$BASE"
exit $fail
