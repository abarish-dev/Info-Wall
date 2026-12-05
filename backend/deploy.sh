#!/usr/bin/env bash
# CPU-guarded deploy of the info-wall-api Vercel project. Pass --override-cpu-guard to force past a guard block.
# See docs/VERCEL-CPU-GUARD.md.
set -euo pipefail
cd "$(dirname "$0")"
exec /workspace/bin/vercel-deploy-guarded "$@" --prod --yes --scope abarish-5280 --project info-wall-api
