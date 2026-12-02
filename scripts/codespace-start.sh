#!/usr/bin/env bash
# Starts backend (8104) and frontend (3104). Ports stay private to the Codespace owner.
cd "$(dirname "$0")/.."
if [ -n "$CODESPACE_NAME" ]; then
  D="${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
  export NEXT_PUBLIC_API_BASE="https://${CODESPACE_NAME}-8104.${D}"
  export ALLOWED_ORIGINS="https://${CODESPACE_NAME}-3104.${D}"
else
  export NEXT_PUBLIC_API_BASE="http://localhost:8104"
  export ALLOWED_ORIGINS="http://localhost:3104"
fi
mkdir -p .run
(cd backend && nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8104 > ../.run/backend.log 2>&1 &)
(cd frontend && nohup npx next dev -p 3104 > ../.run/frontend.log 2>&1 &)
echo "backend :8104, frontend :3104 (logs in .run/)"
