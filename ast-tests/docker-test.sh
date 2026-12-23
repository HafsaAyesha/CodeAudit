#!/usr/bin/env bash
# Runs the ast-tests inside Playwright's official image, for machines Playwright ships no
# browsers for (macOS 12) or when Firefox and WebKit are needed. Same image as CI.
#
# Needs the E2E stack running first (from the repository root):
#   docker compose -p codeaudit-e2e -f docker-compose.e2e.yml up -d --build --wait
#
# Usage: ./docker-test.sh [playwright test arguments], e.g.
#   ./docker-test.sh --project=setup --project=firefox --project=webkit
set -eu

cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
COMPOSE=(docker compose -p codeaudit-e2e -f "$ROOT/docker-compose.e2e.yml")

# The tests read sign-up codes from the API log, and the container cannot call docker. A log
# file on the bind mount reaches the container too late on macOS, so the log is streamed into
# the container's stdin and written to a file inside it.
#
# Docker Desktop on macOS has no host networking, so the frontend inside the container reaches
# the API through host.docker.internal. Linux node_modules live in named volumes, so the
# macOS node_modules on the host are left alone.
set +e
"${COMPOSE[@]}" logs -f --no-log-prefix e2e-api 2>&1 | docker run -i --rm --init --ipc=host \
  --add-host=host.docker.internal:host-gateway \
  -v "$ROOT:/work" \
  -v codeaudit-ast-frontend-node-modules:/work/frontend/node_modules \
  -v codeaudit-ast-tests-node-modules:/work/ast-tests/node_modules \
  -v codeaudit-ast-npm:/root/.npm \
  -w /work/ast-tests \
  -e AST_API_LOG=/tmp/api.log \
  -e AST_BACKEND_URL=http://host.docker.internal:18000 \
  mcr.microsoft.com/playwright:v1.66.0-noble \
  sh -c 'exec 3<&0; cat <&3 > /tmp/api.log & exec 3<&- </dev/null
         npm --prefix ../frontend ci --no-audit --no-fund >/dev/null &&
         npm ci --no-audit --no-fund >/dev/null &&
         npx playwright test "$@"' sh "$@"
# The log stream ends with SIGPIPE once the container exits, so report the container's result.
exit "${PIPESTATUS[1]}"
