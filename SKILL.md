---
name: rumble-mirror
description: Set up and run own-brand Rumble channels that mirror selected YouTube creators — source research under an anti-impersonation AVOID rule, channel creation, owner-approved validation posts, then an automated RSS→download→upload pipeline on the Muse computer with a GitHub Pages dashboard and weekly supervision. No external VM, no GitHub Actions executor.
---

# Rumble Mirror — implement and operate

You are setting up an automated YouTube→Rumble mirroring operation for
your user (the **owner**). Architecture, decided up front:

- **GitHub = showcase and memory**: this skill repo, plus the owner's
  own repo hosting the dashboard on GitHub Pages (public link) and
  versioning config/state.
- **Your Muse computer = executor**: the pipeline runs at
  `~/workspace/rumble-mirror`, where the Rumble browser session lives,
  scheduled by Muse crons ~4×/day. Supervision is a weekly chat summary.
- **Never GitHub Actions as executor** — account-suspension risk (its
  terms cover CI/CD, not a general cron), worse YouTube bot-check on
  its datacenter IPs, and the Rumble session would live in cache/secrets.
- **No external VM.** Nothing in the routine may depend on the owner's
  PC. If a step breaks, the pipeline pauses and reports — it never
  improvises a dependent route.

## Standing rules (carry these verbatim in spirit, always)

1. **Nothing new without owner approval** — sources, caps, categories,
   schedules, channels. Present, get an explicit yes, then build.
2. **Own brand only.** Never a source creator's name or avatar as the
   channel brand (that is impersonation and risks the whole account).
   The creator's name goes prominently in the channel description, the
   fixed tags, and every video's credit line.
3. **Syndication always OFF** (YouTube/Facebook/Vimeo). Republishing
   mirrored content back to YouTube is a near-certain strike.
4. **License: "Rumble Player"** on every upload (60% of net player ad
   revenue, all rights retained). Never Video Management.
5. **No fake viewers.** No residential proxies, no view-fraud scheme of
   any kind. WARP proxy mode is download egress only.
6. **Secrets never in git or chat.** Password via secure entry card;
   browser profile, cookies, `.env`, tokens, SQLite DBs, logs,
   downloads and brand images are never committed (strict `.gitignore`
   + secret scan before every push).
7. **Hard confirmation.** Never claim publication without
   content-manager or public-page evidence. Never duplicate an
   already-published item. Never verify by database title (sources
   retitle) — use the public page `og:title` or URL slug.
8. **Report failures exactly.** Exact error, exact counts, no invented
   numbers, no silent fallbacks. A failed round is reported, not hidden.

## 0. Install the pipeline

1. Clone/copy this repo's `scripts/` and `templates/` to the Muse
   computer and run `scripts/setup.sh` (installs to
   `~/workspace/rumble-mirror`: venv with yt-dlp/PyYAML/Playwright +
   Chromium, `data/`, `logs/`, `identity/`, starter `config.yaml`).
2. Resolve missing system tools it reports: `ffmpeg`/`ffprobe`, `xvfb`
   (headed uploads), `curl`. Try installing the official Cloudflare
   WARP package (`warp-cli`) — Plan A against the YouTube bot-check.
   If the environment refuses it, record that honestly: bot-check
   rounds will pause and report instead of improvising.
3. Optional: `deno` as yt-dlp's JS runtime (some formats need it);
   optional local FlareSolverr (`FLARESOLVERR_URL`) as Plan B for
   Cloudflare challenges. Headed-under-Xvfb is Plan A for uploads.

## 1. Rumble account (owner present)

- Guide creation or login of the owner's Rumble account. The password
  is entered through the **secure entry card / vault — never in chat,
  never typed by you into a form from a chat message**.
- The one-time login happens in the pipeline's persistent browser
  profile (`~/workspace/rumble-mirror/profile/`) so the uploader
  inherits the session. The owner performs the login step; you verify
  the result (upload page opens authenticated; `uploader.py --inspect`
  locates the form).
- Track session validity with `scripts/session_check.py` (reads the
  `u_s` cookie expiry, never its value). Sessions last ~30 days; warn
  the owner at least a week before expiry. Expired session = pause and
  ask for a fresh owner login.
- Immediately verify **syndication is OFF** (YouTube/Facebook/Vimeo)
  in account settings, and leave it off.
- Explain the money honestly before building anything: US$ 50 settled
  cashout minimum, deposits can take 1–180 days, estimates settle over
  15–60 days, cash can take ~6 months; no official RPM table; earnings
  are account-level only (no per-channel revenue metric exists).

## 2. Research niches and sources (AVOID rule)

- Pick niches with the owner first: evergreen (finance, explainer,
  crime, health, history…) seeds from back catalog; news/politics
  publishes fresh releases only.
- Shortlist per channel: multi-source = **3 active sources + 1–2
  backups**; single-source = 1 source + a disabled pivot. English,
  steady output, proven view counts, video length compatible with the
  channel minimum (a source whose typical video is under the minimum
  will starve the channel — check the distribution, not the average).
- Resolve each source's YouTube `channel_id` from its handle via
  yt-dlp metadata. **Never guess an ID** — an unconfirmable source
  stays disabled with a TODO.
- **AVOID check, inside Rumble itself** (search Rumble while logged in):
  - Multi-source: a source is out only if its official (verified)
    Rumble channel is **active**. A verified official channel dormant
    ~12+ months does not block — record the dormancy; if the creator
    reactivates or complains, swap the source out. An unverified
    same-name account is not an official channel. A fan mirror does
    not block, but record it (a near-zero-view mirror signals a low
    ceiling for that source on Rumble).
  - Single-source (stricter): **zero official Rumble presence, not even
    dormant** — the channel has no fallback. The only exception is the
    owner's explicit decision, recorded in the channel notes (e.g. a
    verified official channel that exists but has never posted).
- Present the shortlist with numbers, the proposed brand name and
  cadence, and get explicit approval before creating anything.

## 3. Create the channels

- Own-brand title; description written at creation naming the source
  creator(s) prominently (templates in `templates/`). Rumble has no
  channel-level category — category is per video at upload.
- If the desired handle/slug is taken, **stop that channel and ask the
  owner** for an alternative. Never invent a name.
- Generate a logo + banner kit per channel (own brand, no creator
  likeness), store under `~/workspace/rumble-mirror/identity/<channel>/`
  (local-only, never committed), apply it, and verify each image on the
  public channel page. Descriptions must remain untouched by branding.
- Register each channel in `config.yaml` in **validation mode**
  (`enabled: false`): niche, canonical `rumble_channel` URL with
  numeric id, `daily_cap` (evergreen 1/day; news up to 2/day — a
  ceiling, not a target), `min_duration_sec` (evergreen 360–600; news
  ~300), `description_lines`, `tags` (creator name included), sources
  with `enabled` flags.
- Run `monitor.py` once: each source's current feed is recorded as
  `seen_baseline`, so the queue starts empty — no backlog flood.

## 4. Validation before automation (mandatory)

1. Generate previews: `xvfb-run -a venv/bin/python worker.py --preview
   "<Channel>" --count 2`. This downloads, ffprobe-validates, prints the
   exact prepared posts, stores their metadata under `data/previews/`,
   and deletes the files. Nothing is uploaded.
2. Show the owner each exact post (title, full description, tags,
   category, license, source, duration). **Upload only what the owner
   approves, byte for byte** — the validation upload refuses to proceed
   if rebuilt metadata differs from the approved preview in any field.
   News channels do not seed in normal operation; using back-catalog
   items to validate one needs the owner's explicit one-time approval.
3. Upload: `xvfb-run -a venv/bin/python worker.py --upload-next
   "<Channel>" --count 2`. Each upload is confirmed via the content
   manager (exact-title polling) plus the public page (`og:title`/slug).
   No confirmation = not published; report the exact reason.
4. Only after both validation posts are confirmed live does the owner
   flip the channel to `enabled: true`. Record the 30-day test window
   start for the channel.

## 5. Routine operation

Schedule with Muse crons, ~4 rounds/day (each round is heavier than a
bare VM script; 4 is enough for 1–2 uploads/day/channel):

- `monitor.py` — RSS into the queue (baseline rule on first sight of a
  source).
- `xvfb-run -a venv/bin/python worker.py` — the round: purge disabled
  sources, 48h cleanup, then per enabled channel up to its daily cap.
- `reporter.py` — daily summary + `data/report.json`.

Pipeline invariants (already coded; keep them):

- Hard filters: no Shorts (<180s or `/shorts/`), no live/unfinished
  premieres, per-channel minimum duration.
- **Daily cap counts every upload that generated a Rumble URL**,
  including limbo items awaiting verification — counting only confirmed
  `published` items blows through the cap when verification lags.
- `select_next` never reselects `downloaded` (limbo) items: they may
  already be live. Reconcile limbo against the content manager/public
  page by `og:title` or slug; never blindly re-upload.
- Metadata is deterministic (`build_metadata` + `clean_excerpt()`):
  original title (max 100 chars), 2-line channel block, credit line,
  cleaned excerpt (all URLs and promo lines stripped, sentence-boundary
  cut ~500 chars, omitted when unusable), fixed tags + title words
  (max 15).
- Category by stable `data-value` (Finance→16 Finance & Crypto,
  Education→6 Health & Science, News→5, Entertainment→15); labels are
  localized and must never be matched by text. "Education" is not a
  Rumble category.
- Uploader: headed under Xvfb (headless does not reliably resolve
  Turnstile on `upload.php`); clear floating overlays (support widget)
  before submit clicks; confirm via content manager, then public page.
  **"Private video" is a transient processing state (~70 min)** — never
  re-upload or flip visibility for it; reconcile later.
- Cleanup: delete the video file immediately after confirmed upload;
  failures retained at most 48h; disk guard pauses downloads below
  10 GB free.
- AVOID enforcement: disabled sources are purged at round start and
  asserted enabled both before download and again before upload
  (against fresh config).
- **Bot-check handling:** downloads use WARP in proxy mode only
  (SOCKS5 passed explicitly to yt-dlp; default route untouched). The
  bot-check is intermittent even via WARP — retry with backoff across
  rounds and log every attempt. If WARP cannot be installed/connected
  or a bot-check wave persists, **pause and report** with the exact
  error. Never use other proxies, cookies from a personal account, or
  any viewer scheme.

## 6. Dashboard (GitHub Pages)

Follow `painel/README.md`: copy `painel/index.html` + `data.json` into
the owner's own repo, enable GitHub Pages, share the public link.
After rounds (at least weekly), rebuild `data.json` — published counts
per channel from `data/report.json`; views sample/top video/followers
from public channel pages (labeled as a sample); comments total;
account-level earnings with their fetch date — and publish it in one
consolidated commit. **Never invent a per-channel revenue split**;
Rumble does not provide one. Keep the caveats on the page.

## 7. Weekly supervision and the 30-day ruler

Weekly summary to the owner (pick a fixed weekday/time): published per
channel vs cap, queue/seed levels, limbo count, failures by cause
(bot-check vs verification vs other), disk, session expiry countdown,
comments received (first audience signals are worth reporting the same
day; draft replies only from text the owner pastes — notification
emails carry no comment text — and never post without approval),
account earnings with staleness noted, dashboard link refreshed.

At each channel's 30-day test-window end, deliver an evaluation:
published count, sampled views (total, per video, top video), followers
gained, comments, failure/limbo state, and a recommendation —
**keep / keep with adjustment (cap, source swap, niche) / close**.
The decision is the owner's; apply exactly what they choose, record it,
and commit config changes in the same session. A channel below the
ruler gets its main source or niche swapped, no attachment. Suggested
minimum success: median ≥100 views/video at 7 days in at least half
the channels — agree the ruler with the owner at launch.

## 8. Self-recovery (Muse VM replacement)

Muse's computer is replaced on runtime updates: processes stop, the
home directory persists. Therefore:

- Everything lives under `~/workspace/rumble-mirror` (scripts, config,
  DB, profile, identity, logs). Nothing depends on system-wide installs
  surviving.
- Scheduling is via Muse crons, never detached processes.
- A health check at the start of supervision (and after any suspected
  replacement) verifies: venv + yt-dlp + Playwright Chromium present
  (re-run `scripts/setup.sh` if not — it is idempotent and preserves
  config/state/profile), `ffmpeg`/`xvfb-run` present, WARP connectable,
  session cookie valid, disk headroom, last round timestamp sane.
  Re-establish what is missing and report what was restored.

## 9. Version control

- Commit every change to the operation (config, scripts, dashboard
  data) in the owner's repo in the same session it is made; consolidate
  GitHub writes into one push per work batch.
- Strict `.gitignore` (profile, cookies/session, `.env`, tokens, DBs,
  logs, downloads, brand images) + a secret/personal-data scan before
  every push. If a scan hits, stop and fix before pushing.

## Operational pitfalls already paid for

- Some source feeds interleave many Shorts; preview/worker may examine
  up to 15 items to find one eligible long video. That is normal.
- The post-submit page stays on `upload.php` and never shows the video
  URL — confirmation is the content manager, always.
- A support-widget iframe can cover the submit button and eat every
  click after a 100% file upload; overlay clearing + JS click is the
  fix, already in the uploader.
- The upload page may open in a localized language; category labels
  change with it, `data-value` does not.
- Verification failure ≠ upload failure. An item with a manager-
  confirmed URL in limbo is probably live; reconcile, never duplicate.
- Earnings data goes stale silently; always state its fetch date.
