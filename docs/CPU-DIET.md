# CPU diet (Dec 2026) — what changed, how to ship it

Vercel Hobby team `abarish-5280` was soft-blocked (fair use, Active CPU) on
Dec 5 2026. Hobby gives 4 CPU-hours/month; the walls were polling every 30 s.
Walls already in the field (Mom's, Jess's) run old firmware that cannot be told
to slow down, so the fix is **server-side first, firmware second**.

## Server (backend/) — works for every wall, including old firmware
* `backend/polling.py`: TTL tables + poll-hint maths (unit tested in
  `backend/tests/test_cpu_diet.py`).
* CDN caching (`Cache-Control: public, s-maxage=N, stale-while-revalidate=M`)
  on 200 responses, so repeat polls are answered by Vercel's edge and never
  start a function:

| Endpoint | Edge TTL (s-maxage) |
|---|---|
| `/api/device/scores`, `/api/teams/status` | `np` (below): 45 s while a followed game is live, otherwise time until 10 min before the next start, max 1 h |
| `/api/device/planes` | 60 s (15 min overnight 11 PM–6 AM ET) |
| `/api/device/vip` | 120 s (10 min overnight) |
| `/api/device/quotes` | 120 s market open, 5 min pre/after, 30 min closed/weekend, 1 h overnight (crypto 10 min) |
| `/api/device/markets` | 2 min open, 5 min pre, 15 min after, 1 h closed |
| `/api/weather/current`, `/api/device/sky` | 15 min (1 h overnight) |
| `/api/device/folly` | 30 min (1 h overnight) |
| `/api/device/lake`, `/api/device/tv` | 1 h |
| `/api/device/flight` | 60 s |
| `/api/device/daily`, `/api/device/seen`, `/api/firmware/*`, `/api/device/time`, family/Memoir endpoints | **never cached** (daily varies by User-Agent and records wall check-ins) |

* Scores: response now carries `"np"` (seconds until the next useful poll).
  Computed from the ESPN schedule the server already reads: live game -> 60,
  game later today -> start minus 10 min, TBD time -> 15 min, nothing on -> 3600.
  Per-team lookups are cached 30 min unless a game is live/near; the ESPN
  scoreboard is cached 10 min unless something is live/near.
* Planes: adsb.lol result cached 55 s in memory (fresh window), upstream timeout
  8 s -> 4 s, failed-upstream fallback kept 10 min; routes cached 12 h (misses
  30 min); route thread pool skipped when every route is cached; adsb.im (now
  returning 403) backs off 15 min instead of being retried every poll.
* All other upstream timeouts 8 s -> 5 s; `vercel.json` `maxDuration` 30 -> 12.

## Firmware (main 1.3.5, simple/Mom 1.2.24) — optional, faster walls only
* Scores: poll interval is whatever the server's `np` says (60 s .. 1 h);
  re-polls immediately when teams or tickers are edited in the app.
* Planes 30 s -> 60 s; VIP 60 s -> 120 s; weather and sky 15 min -> 30 min;
  quotes 3 min when the market is open, 15 min otherwise (crypto 10 min);
  markets page 3 min open / 30 min otherwise.
* Quiet hours 11 PM–6 AM ET: planes 5 min, VIP 10 min, weather/sky/quotes 1 h.
* Pinned-flight tracking stays at 60 s.
* Built from `civics-fed51-slides` (deployed backend) + cherry-picks of the
  1.3.3a simple-mode fix, the NYI logo, and the 1.3.4 "no black gaps around
  page fades" candidate. Artifacts: `backend/fw-staged/` (bin + meta.json,
  NOT served; `.vercelignore`d) and UF2s in `/workspace/fw_build/cpu-diet/`
  on the box. Rebuild: `cd firmware && pio run -e adafruit_matrixportal_esp32s3`
  (main) / `-e mom_simple`; UF2 via `python3 tools/mkuf2.py firmware.bin out.uf2`.

## Phone app (frontend/) — needs a new app build to take effect
Team statuses 30 s -> 60 s, planes overhead 25 s -> 60 s, stock rows 60 s -> 120 s.

## Deploy checklist (after the Vercel team is un-paused)
1. `cd backend && vercel deploy --prod` (project info-wall-api). No env changes.
2. Verify:
   `curl -sI 'https://<api>/api/device/scores?teams=NFL:CAR' | grep -i cache-control`
   -> `s-maxage=...`; body has `"np"`. Second request shows `x-vercel-cache: HIT`.
   `curl -sI .../api/device/daily` has no s-maxage.
3. OTA (only if Adam OKs it — it shows an update notice in the app):
   * Mom's simple-mode wall: copy `fw-staged/simple-1.2.24/{firmware.bin,meta.json}`
     to `backend/public/fw/simple/`, commit, redeploy. It self-installs overnight.
   * Main walls: copy `fw-staged/main-1.3.5/{firmware.bin,meta.json}` to
     `backend/public/fw/`, commit, redeploy; each owner taps Install update in the app
     while near the wall (Bluetooth).
