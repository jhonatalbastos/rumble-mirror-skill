---
name: rumble-mirror
description: Beginner-friendly setup and operation of own-brand Rumble channels that mirror AUTHORIZED YouTube sources only (the owner's own channels, creators with documented authorization covering republication + monetization on Rumble, or public-domain/CC licenses compatible with commercial reuse) — guided Rumble account and Oracle Cloud Free Tier VM setup, intake questions, criteria-based source research with an easy 0–10 potential score, a per-source authorization gate recorded before any download, channel creation, owner-approved validation posts, then an automated RSS→download→upload pipeline on the Muse computer (Oracle VM for download/compression only; upload via the logged-in browser with a compressed file) with a GitHub Pages dashboard and weekly supervision. No GitHub Actions executor.
---

# Rumble Mirror — implement and operate

You are setting up an automated YouTube→Rumble mirroring operation for
your user (the **owner**), for **authorized sources only**. Assume the
owner may be starting from zero — a new computer, Muse just installed,
no Rumble or cloud account yet — and explain each setup step in plain
language, one decision at a time. The model: guided account/VM setup →
intake questions → research candidate channels by criteria → present a
shortlist ranked by an easy-to-understand potential score → ask the
owner, **per source**, whether they have authorization → only sources
with a complete authorization record proceed. Architecture, decided up
front:

- **GitHub = showcase and memory**: this skill repo, plus the owner's
  own repo hosting the dashboard on GitHub Pages (public link) and
  versioning config/state.
- **Your Muse computer = executor**: the pipeline runs at
  `~/workspace/rumble-mirror`, scheduled by Muse crons. After
  validation, the owner may approve **full automation** once: rounds
  every 12h, reporting only when stuck (§5). Supervision is a weekly
  chat summary.
- **Never GitHub Actions as executor** — account-suspension risk (its
  terms cover CI/CD, not a general cron), worse YouTube bot-check on
  its datacenter IPs, and the Rumble session would live in cache/secrets.
- **Guided Oracle Cloud Free Tier VM for download/compression only**
  (§0 step 5) is part of the standard setup: shape
  `VM.Standard.E2.1.Micro` (1 CPU / 1 GB RAM) with the default storage.
  A pipeline host or free VM sits on a datacenter IP that Rumble may
  answer with HTTP 403 — it downloads and compresses; the upload route
  that works in practice is the logged-in browser with a compressed
  file (§5). Nothing in the routine may depend on the owner's PC. If a
  step breaks, the pipeline pauses and reports — it never improvises a
  dependent route.

## Standing rules (carry these verbatim in spirit, always)

1. **Authorization gate — the lawful model.** A source is eligible only
   if it is (a) the owner's own channel, (b) a third-party channel with
   **documented creator authorization covering republication AND
   monetization on Rumble**, or (c) public domain / a Creative Commons
   license **compatible with commercial reuse** (e.g. CC BY; never
   CC BY-NC; check share-alike terms before using CC BY-SA). Before any
   download, the record goes into `config.yaml`: who granted it, when,
   the scope (including limits and revocation terms), and where the
   proof lives. **A bare "yes" in chat without the record does NOT
   unlock a source.** The gate is enforced in code: the monitor skips
   unrecorded sources, the worker never selects them and refuses them
   again before download and before upload, queued items are purged,
   and the reporter lists them as blocked. Credit lines, own-brand
   naming and a creator's absence from Rumble are **not** a rights
   basis and never substitute for authorization.
2. **Nothing new without owner approval** — sources, caps, categories,
   schedules, channels. Present, get an explicit yes, then build.
3. **Own brand only.** Never a third-party creator's name or avatar as
   the channel brand (that is impersonation and risks the whole
   account). The source is credited/attributed prominently in the
   channel description, the fixed tags, and every video's credit line —
   attribution is a license/authorization term to honor, not a
   substitute for having the right.
4. **Syndication always OFF** (YouTube/Facebook/Vimeo) unless the
   recorded authorization explicitly covers it. Default off: it adds
   exposure and no Rumble-player revenue.
5. **License: "Rumble Player"** on every upload (60% of net player ad
   revenue, all rights retained). Selecting it warrants the uploader
   holds the necessary rights — true only because the authorization
   gate recorded the basis first. Never Video Management.
6. **No fake viewers.** No residential proxies, no view-fraud scheme of
   any kind. WARP proxy mode is download egress only.
7. **Secrets never in git or chat.** Password via secure entry card;
   browser profile, cookies, `.env`, tokens, SQLite DBs, logs,
   downloads and brand images are never committed (strict `.gitignore`
   + secret scan before every push).
8. **Hard confirmation.** Never claim publication without
   content-manager or public-page evidence. Never duplicate an
   already-published item. Never verify by database title (sources
   retitle) — use the public page `og:title` or URL slug.
9. **Report failures exactly.** Exact error, exact counts, no invented
   numbers, no silent fallbacks. A failed round is reported, not hidden.
10. **Verification block: pause first, solver as alternative.** If
    Rumble falls into a human-verification/Cloudflare loop, the
    primary route is: pause the round, preserve files and queue,
    retry hours later (it eases on its own) or let the owner resolve
    it in the live browser. A local FlareSolverr instance is the
    alternative method if the primary route keeps failing (§0 step 4).
    The long-term official route is a Simple Upload API token.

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
3. Optional: `deno` as yt-dlp's JS runtime (some formats need it).
4. **Human verification / Cloudflare block on Rumble.** Headed
   Chromium under Xvfb resolves the Turnstile on `upload.php` in
   normal operation. If Rumble falls into a human-verification loop:
   - **Primary route:** pause the round, preserve the
     downloaded/compressed files and the queue exactly as they are,
     and retry hours later — the loop eases on its own — or let the
     owner resolve it in the live browser. Report the pause with the
     exact state.
   - **Alternative method — local FlareSolverr**, to try when the
     primary route keeps failing: run a local instance, e.g. Docker
     `docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest`
     (any local install exposing the same API works), set
     `FLARESOLVERR_URL=http://127.0.0.1:8191/v1` in the pipeline
     environment (cron jobs included), and `uploader.py` will use it
     to obtain fresh `cf_clearance` cookies and fetch Rumble pages
     through the challenge when direct access is blocked. Keep the
     instance local-only — never expose its port publicly.
   - **Long-term official route:** Rumble's **Simple Upload API**.
     Request a token by email to `bd@rumble.com` (account handle,
     member-since, channels and daily volume, what the pipeline
     does), check for the reply daily, and send the owner a single
     reminder after 14 days without a reply. If a token arrives, only
     the upload module changes; the rest of the pipeline stays.
5. **Guided Oracle Cloud Free Tier VM (download/compression only).**
   Treat this as a standard setup step and walk a beginner through it
   slowly, explaining each screen before they click. Target shape:
   **`VM.Standard.E2.1.Micro` — 1 CPU / 1 GB RAM — with the default
   boot-volume storage** (do not enlarge storage or pick a bigger
   shape without the owner's explicit decision). Its datacenter IP can
   get HTTP 403 from Rumble, so never assign it the upload role (§5).
   - **Create the Oracle Cloud account with the owner present.** They
     enter their own personal details and complete any email/phone
     verification themselves. Oracle may request a payment card for
     identity verification even on the Free Tier: the owner enters it
     personally on Oracle's site — **never ask for, receive, type or
     store card data in chat**. Explain before they start that this
     verification step may appear, so it is not a surprise.
   - **Decide the access route before creating anything:** generate or
     choose the SSH key pair, confirm the private key is stored where
     the machine that will use the VM can reach it, and test that the
     owner understands where it lives. Oracle does not let you change
     the instance key later — that mistake forces recreating the
     instance.
   - **Network first if needed:** if the creation form blocks
     assigning a public IP, create the VCN/subnet (with internet
     gateway and route) first, then the instance. Allow SSH (port 22)
     only from the owner's current IP where practical; never open
     extra ports "just in case".
   - **Create the instance:** current Ubuntu image, shape
     `VM.Standard.E2.1.Micro`, default boot volume, public IPv4
     assigned, the SSH public key chosen above. Before the final
     create click, read the summary back to the owner. **If the
     displayed cost estimate is above zero, stop and show it to the
     owner — even inside the free quota.** Never silently pick a paid
     shape or paid add-on.
   - **Free capacity is intermittent:** if Oracle reports no capacity
     for the shape/region, report the exact error and let the owner
     choose to wait/retry or use an equivalent free shape. Do not
     substitute a paid shape to get past it.
   - **First login and hardening:** SSH in with the chosen key, apply
     system updates, confirm the public IP and hostname, and record
     (in the owner's notes, not in git) the region, shape, public IP
     and where the SSH key is stored. Dynamic groups / IAM policies
     only with the owner's explicit approval, scoped to this instance.
   - **Honest sizing:** 1 GB RAM is small. **Swap is mandatory before
     any video work** (create and enable a swap file, persisted across
     reboot). Downloads and compression on the VM are **strictly
     sequential** — one file at a time — and compression will be slow;
     if the Muse computer is faster, compress there instead and use
     the VM mainly for downloading. Aggressive cleanup: check space
     before every large download; delete the original after verified
     compression + confirmed upload; delete the compressed file after
     publication; keep only previews, metadata and the queue; rotate
     logs weekly.

## 1. Rumble account (owner present, guided step by step)

Walk a beginner through this one screen at a time; do not assume they
already have an account or know the vocabulary.

1. **Create the account together.** Open Rumble's sign-up page with the
   owner present. They choose the username/handle and enter their own
   email; they complete any email verification or human-verification
   step themselves. The password is entered through the **secure
   entry card / vault — never in chat, never typed by you into a form
   from a chat message**. If the desired username is taken, the owner
   picks the alternative; never invent one for them.
2. **First login in the right profile.** The one-time login happens in
   the pipeline's persistent browser profile
   (`~/workspace/rumble-mirror/profile/`) so the uploader inherits the
   session. The owner performs the login step; you verify the result
   (upload page opens authenticated; `uploader.py --inspect` locates
   the form).
3. **Basic account checks before building anything:** confirm the
   account email is verified, note the exact account handle, and
   immediately verify **syndication is OFF** (YouTube/Facebook/Vimeo)
   in account settings — leave it off (standing rule 4).
- **Profiles are distinct.** Logging into Rumble in the Muse browser
  does not log in the local uploader profile, and vice versa. Know
  which profile each route uses, and run the session check on the
  real profile of the route in use, early — not after a failed round.
- Track session validity with `scripts/session_check.py` (reads the
  `u_s` cookie expiry, never its value). Sessions last ~30 days; warn
  the owner about a week before expiry. Expired session = pause and
  ask for a fresh owner login.
- Explain the money honestly before building anything: US$ 50 settled
  cashout minimum, deposits can take 1–180 days, estimates settle over
  15–60 days, cash can take ~6 months; no official RPM table; earnings
  are account-level only (no per-channel revenue metric exists).

## 2. Intake, scored curation, then the authorization question

The flow is fixed: **intake questions → criteria-based search →
shortlist ranked by potential score → per-source authorization
question → record → only then config.**

1. **Intake questions first — ask, record, and let the answers drive
   everything after.** Before researching anything, ask the owner in
   plain language (one consolidated message is fine):
   - **How many channels** do you want to bring from YouTube to Rumble
     to start with? (Suggest starting small — 1–3 — and expanding
     after the first 30-day evaluation; the owner decides.)
   - **Posting frequency per channel?** (e.g. 1/day, 2/day, a few per
     week.) Derive each channel's `daily_cap` from this answer; the
     cap is a ceiling, not a target.
   - **Theme/niche** — a specific theme they have in mind, or are they
     open to suggestions based on what performs on Rumble?
   - **Language and target audience?**
   - **Starting point for sources:** their own YouTube channels,
     creators they know or could ask for authorization, or
     public-domain/CC catalogs?
   Record the answers in the operation notes and use them to set the
   research criteria, the number of channels created in §3, and each
   channel's cap. If an answer changes later, that is a scope change
   needing explicit confirmation (standing rule 2).
2. **Research and curate with a potential score.** Search by the
   intake criteria: niche, language, activity (uploads/week), proven
   view counts, catalog size, and video length compatible with the
   channel minimum (a source whose typical video is under the minimum
   will starve the channel — check the distribution, not the
   average). Evergreen niches (finance, explainer, crime, health,
   history…) seed from back catalog; news/politics publishes fresh
   releases only. Start from what the owner can plausibly authorize:
   their own channels, creators they know or can ask, and
   public-domain/CC catalogs in the niche. Multi-source channel =
   3 active sources + 1–2 backups; single-source = 1 source + a
   disabled pivot. Resolve each candidate's YouTube `channel_id` from
   its handle via yt-dlp metadata. **Never guess an ID** — an
   unconfirmable candidate stays off the list with a TODO.
   For **each candidate**, assign a **potential score from 0 to 10**
   estimating its chance to gain views and monetize with Rumble's
   audience, with a **one-line rationale** a beginner immediately
   understands (for example: "8/10 — politics niche with strong Rumble
   demand, daily uploads match your 2/day goal, little direct
   competition on Rumble"). Weigh:
   - **Niche fit with Rumble's audience and estimated RPM** —
     politics/news and finance/crypto have historically been the
     strongest earners; there is **no official RPM table**, so label
     every RPM figure an estimate, never a promise.
   - **Source size and momentum** — subscribers, recent views per
     video, and whether views are growing, flat or falling.
   - **Cadence fit** — the source's upload frequency vs the owner's
     desired posting frequency from intake (a monthly source cannot
     feed a daily channel alone).
   - **Length/format fit** — typical duration vs the channel minimum,
     evergreen vs time-sensitive content.
   - **Competition/presence on Rumble** — an official active channel
     or strong mirrors already there lower the score (see step 3).
   - **Authorization feasibility** — own channel (easiest), a reachable
     creator who could plausibly grant documented authorization, or a
     CC/public-domain catalog; an unreachable major creator scores low
     here however big they are.
   The score is a curation aid for the owner's choice — an estimate
   with stated uncertainty, never a guarantee of views or income, and
   it **never bypasses the authorization question** in step 5.
3. **Practical filter (secondary, NOT a rights basis):** prefer sources
   with no official *active* Rumble channel, so the mirror does not
   compete with the creator's own presence. **External search is
   provisional**: before presenting the shortlist as meeting the
   owner's filter, verify official presence **inside logged-in
   Rumble** — verified badge, handle, about page — and record what
   you find (verified official channel active/dormant, unverified
   same-name account, fan mirror and its view ceiling). A same-name
   channel without the badge is **unconfirmed**, never "official" and
   never "absent". If the presence you find contradicts the owner's
   filter, pause and ask for a decision before creating or uploading
   anything. A creator's absence from Rumble, however complete,
   **never** makes republication acceptable by itself — it only
   informs the business case. If an authorized creator later launches
   their own Rumble channel, revisit the arrangement with the owner.
4. **Present the shortlist ranked by potential score** — highest score
   first, each candidate with its 0–10 score, one-line rationale, key
   numbers, proposed brand name and cadence — so the owner immediately
   sees which channels have the most potential and why, and can pick
   how many to start with (matching the intake answer). State plainly
   that scores and RPM figures are estimates, not promises. The owner
   chooses the sources; the score only informs that choice.
5. **Ask the authorization question** for the chosen sources, in **one
   consolidated, pre-filled question covering every chosen source and
   every field**. Do not drip-feed follow-up questions field by field.
   Once the owner has standard terms, pre-fill the question with them
   (plus the contract date) so they only confirm or correct — but
   **explicit confirmation per source is still required** before any
   record is created; pre-filled is not pre-approved. The question
   covers, for each chosen source: authorization type (`own`,
   `creator`, or `license`); who granted it (or the exact license and
   licensor); date granted/recorded/verified; scope, explicitly
   covering **republication and monetization on Rumble** for creator
   authorization — confirm monetization, back catalog vs new videos
   only, limits and revocation explicitly, never assume them — or
   commercial reuse for a license; where the proof lives; and any
   conditions (for example, required description text or a link to
   the official YouTube channel). Also ask whether any terms or date
   are shared across sources. If the owner explicitly says the same
   terms and/or date apply to multiple sources, accept that single
   answer for those sources — but still write a **complete record for
   each source** in `config.yaml`; shared terms never become a shared
   or partial record. Verify the grantor actually holds the rights:
   the creator, or the network/label/employer that owns them — a
   grant from someone who does not hold the rights records nothing.
   This is metadata only: documents are confidential — **never ask to
   see the contracts themselves**, and a generic proof location such
   as "signed contract in my possession" is acceptable. For a license,
   verify it actually applies to the videos (channel-level claims vs
   per-video notices differ) and is compatible with monetized reuse —
   CC BY-NC is out; CC BY-SA needs a share-alike check first. If the
   owner does not have authorization yet, that source waits — offer to
   draft the request to the creator; do not proceed on an expectation.
6. **No record, no source.** A source the owner cannot document stays
   **out of `config.yaml`** (keep it on a revisitable candidate list in
   the channel notes, not in the pipeline). A bare "yes, I have
   authorization" in chat is the start of the record, not the record:
   every field must be present before the source is enabled, even when
   one consolidated answer supplies shared terms for several sources.
   The code enforces this — an enabled source with an incomplete record
   is blocked, logged and reported, never silently run.

## 3. Create the channels

- Own-brand title; description written at creation naming the
  authorized source(s) prominently, with attribution exactly as the
  authorization/license requires (templates in `templates/`). If an
  authorization record's optional `conditions` require specific
  description text and/or a link — for example, a fan-channel notice
  and a link to the official YouTube channel — put that text/link in
  the Rumble channel description **verbatim** and verify it on the
  public channel page before proceeding. Rumble has no channel-level
  category — category is per video at upload.
- **Check name/handle availability before the creation batch** and
  prepare an owner-approved alternative for each channel up front, so
  a taken name does not stall the batch mid-way. If a desired
  handle/slug is taken and no approved alternative exists, **stop that
  channel and ask the owner**. Never invent a name.
- **Record the exact public URL Rumble assigns** each channel (the
  name without spaces; a custom URL may not be eligible yet) — that
  exact URL, not the intended one, goes into `config.yaml` and every
  report.
- **Every created channel must receive its own visual identity before
  activation** — no channel goes live with default or blank branding.
  Generate a logo + banner kit per channel (own brand, no third-party
  creator likeness), store under `~/workspace/rumble-mirror/identity/<channel>/`
  (local-only, never committed). Show **avatar + banner together** to
  the owner for approval before applying, then verify each image on
  the public channel page — Rumble centers the banner and does not
  fill the whole strip, so judge the crop on the real page, not the
  source file. Descriptions must remain untouched by branding.
- Register each channel in `config.yaml` in **validation mode**
  (`enabled: false`): niche, canonical `rumble_channel` URL with
  numeric id, `daily_cap` (derived from the owner's intake frequency;
  defaults evergreen 1/day, news up to 2/day — a ceiling, not a
  target), `min_duration_sec` (evergreen 360–600; news
  ~300), `description_lines`, `tags` (source name included), and
  **only sources with a complete authorization record**, each with its
  `authorization` block and `enabled` flag. Backups/pivots stay
  `enabled: false` and need their own complete record before they can
  ever be enabled.
- Run `monitor.py` once: each authorized source's current feed is
  recorded as `seen_baseline`, so the queue starts empty — no backlog
  flood. If the log shows an `[auth-gate] BLOCKED` line, stop and
  complete that record with the owner; do not work around it.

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

Two modes. **Supervised rounds** (default until validation is
confirmed): schedule with Muse crons, ~4 rounds/day, owner sees the
results. **Full automation** (the default once validation posts are
confirmed live): the owner approves the routine **once** — no
video-by-video approval after that. Field-tested shape:

- Rounds **every 12h**; each channel's cap is the `daily_cap` derived
  from the owner's intake frequency (field-tested default:
  **2 uploads/day/channel**); **newest releases first, then back
  catalog**; standard metadata template; anti-duplication check
  before every upload; the published URL registered in the queue the
  moment it exists; aggressive cleanup (files deleted on confirmed
  upload, failures ≤48h).
- **Report only when stuck** — verification loop, persistent
  bot-check, session expiring, disk pressure — in chat and, if the
  owner indicates an address, by email as well. Silence means it is
  running; the weekly supervision (§7) still happens.
- A **new source, new cap or new scope still requires explicit owner
  confirmation**, automation or not. Full automation approves the
  routine, never its expansion.

Each round runs:

- `monitor.py` — RSS into the queue (baseline rule on first sight of a
  source).
- `xvfb-run -a venv/bin/python worker.py` — the round: purge disabled
  sources, 48h cleanup, then per enabled channel up to its daily cap.
- `reporter.py` — daily summary + `data/report.json`.

Pipeline invariants (already coded; keep them):

- Hard filters: no Shorts (<180s or `/shorts/`), no live/unfinished
  premieres, per-channel minimum duration. Filter below-minimum items
  already at enqueue time where duration is known, so the queue never
  fills with items that can never run.
- **Downloads are sequential, never parallel.** Parallel downloads
  caused timeouts and bot-checks on items that worked one by one. An
  item that hits the bot-check stops and waits for a later round; the
  others continue. No improvised cookies, ever. `ffprobe`-verify
  every downloaded and every compressed file before it goes further.
  Check free space in `/tmp` **and** the workspace before a large
  download. Catalog enumeration may stop at the ~100 most recent
  uploads (pagination can answer 403): declare that limit to the
  owner — never present a partial queue as the full catalog.
- **Daily cap counts every upload that generated a Rumble URL**,
  including limbo items awaiting verification — counting only confirmed
  `published` items blows through the cap when verification lags.
- `select_next` never reselects `downloaded` (limbo) items: they may
  already be live. Reconcile limbo against the content manager/public
  page by `og:title` or slug; never blindly re-upload.
- **One true queue across routes.** An upload done outside the
  pipeline (manual browser, owner's Chrome, any route) must have its
  URL registered in the queue **immediately** — the queue is the
  single record of what is already live. Before each batch or retry,
  reconcile the queue against the public channel pages, with a backup
  of the queue taken first. A blocked item gets checked for "already
  published?" before any new attempt. This is what prevents
  republishing live videos.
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
- **Upload route (field-tested): logged-in browser + compressed
  file.** Pipeline-host and free-VM networks sit on datacenter IPs
  that Rumble can answer with HTTP 403: such a host is for
  download/compression, not necessarily for upload. **Test destination
  reachability from each network before assigning it an upload role.**
  What works in practice: grant the compressed file directly to the
  logged-in browser and upload from there. Practical ceiling observed
  **~100 MB** per file. Compression recipe: 720p when it fits (CRF 28
  or a target bitrate), otherwise 854×480 with the bitrate computed
  from the duration; AAC 64–80k; MP4 with faststart; `ffprobe`-verify
  the result; grant only the finished file. **Quality below the
  approved one is the owner's decision — never silent compression.**
  Prove every candidate route in four separate things before trusting
  it: destination reachable, session logged in, file attaches,
  verification completes. (On the owner's own Chrome the verification
  may not appear, yet attaching a granted file can fail repeatedly —
  each of the four can break independently.)
- **Temporary-link staging is must-validate-first, not the default.**
  Staging via Muse's built-in storage (temporary expiring link the
  browser downloads from) failed in practice: the browser blocked the
  storage link and did not capture large downloads from external
  hosts. Do not promise original quality through that route without
  end-to-end validation using a real-size file. If it is validated
  and used: anyone holding the link can access the file until it
  expires, so generate it only for the upload window with the
  shortest expiry, never publish it, expire/delete right after
  confirmed upload, and host only with the owner's approval of the
  files and the service. External free hosts are a worse fallback
  (size limits, privacy) and also need explicit owner approval.
- Authorization-gate enforcement: sources that are disabled or lack a
  complete authorization record are purged at round start, never
  selected, and asserted eligible both before download and again
  before upload (against fresh config). Blocked enabled sources are
  logged every round and listed by `reporter.py` until the owner
  completes the record. If an authorization is revoked or expires,
  disable the source the same day and purge its queue.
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
account earnings with staleness noted, dashboard link refreshed, any
sources blocked by the authorization gate (what record is missing),
and the Simple Upload API token request state if one is pending
(checked daily; one owner reminder after 14 days without a reply).
In full-automation mode this weekly summary plus stuck-reports (§5)
are the only routine messages.
Periodically re-verify records: authorizations with a term, licenses
whose notices changed, creators who launched their own Rumble channel.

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
- A route can pass three of the four proofs and fail the fourth:
  reachable destination, logged-in session, file attaches,
  verification completes. Test all four, separately, per route.
- Parallel downloads look faster and fail more: sequential downloads
  succeeded on the same items that timed out or bot-checked in
  parallel.
- Free-VM access choices can be irreversible (SSH key on Oracle):
  decide the access route before creating the instance, not after.
