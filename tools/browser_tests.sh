#!/bin/bash
# Every browser test, in 3 shards side by side. Each shard starts its own server on its own port with its own data folder, so
# they do not wait on each other. A shard sends more than the 30 questions a minute one visitor may send, so that limit
# is higher for browser tests (web/playwright.config.ts); tests/ checks the real one. The default (npx playwright test) still runs all of them one by one.
#   PG_PYTHON=python3.11 tools/browser_tests.sh [folder for the logs]
cd "$(dirname "$0")/../web" || exit 1
out=${1:-$(mktemp -d)}; mkdir -p "$out"; pids=()
for i in 1 2 3; do
  PG_RATE_LIMIT_WORK=300/60 PG_E2E_PORT=$((8800 + i)) PG_E2E_JSON="$out/shard$i.json" npx playwright test --shard=$i/3 > "$out/shard$i.txt" 2>&1 & pids+=($!)
done
code=0; for p in "${pids[@]}"; do wait "$p" || code=1; done
grep -hE "^ +[0-9]+ (passed|failed|skipped|flaky)|^ +e2e/" "$out"/shard?.txt; echo "logs: $out"; exit $code
