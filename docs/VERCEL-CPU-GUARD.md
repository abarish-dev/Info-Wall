# Vercel CPU guard (required for deploys)

The Vercel Hobby team `abarish-5280` was paused on 2026-12-05 for exceeding the 4h/month Fluid Active CPU limit.
Every deploy of **info-wall-api** must go through the guard:

```bash
/workspace/bin/vercel-deploy-guarded --prod --yes --scope abarish-5280 --project info-wall-api
```

- Runs `/workspace/bin/vercel-cpu-guard` first. It BLOCKS (exit 1) if rolling-30d CPU is >= 60% of the *effective*
  Hobby limit (4h times any active Vercel boost; currently 12h until 2027-01-04, then automatically 4h again),
  if the 24h burn rate projects > 80% of that limit by the reset/boost-expiry date, or if the team is paused/soft-blocked.
  WARNS at >= 40%. Pass `--limit-basis normal` only to force the plain 4h cap.
- A block is overridden only with an explicit `--override-cpu-guard` (logged to `/workspace/state/vercel-watchdog/log.jsonl`).
- `/workspace/bin/vercel-cpu-watchdog` (scheduled routine) pauses non-essential projects before Vercel does.
- CPU is a proxy (invocations x ~35 ms); Vercel's dashboard is authoritative. No tokens are used or printed.
- This project has **no Git integration** (deploys are CLI-only), so GitHub pushes do not auto-deploy. If a Git link is ever added,
  note that an `ignoreCommand` cannot read usage without a token, so Git auto-deploys would be unguarded — do not add one.

Plain `vercel deploy` / `vercel --prod` bypasses the guard and is against `/workspace/bot-governance.md`.
