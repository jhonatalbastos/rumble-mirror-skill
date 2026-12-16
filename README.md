# Rumble Mirror — a Muse skill

A reusable method for running **own-brand Rumble channels that mirror
authorized YouTube sources**, operated end to end by your Muse —
written for someone starting from zero: a new computer, Muse just
installed, no Rumble or cloud account yet. It includes guided Rumble
account creation, guided Oracle Cloud Free Tier VM setup, intake
questions (how many channels, posting frequency, theme, language),
criteria-based source research with an easy **0–10 potential score**
per candidate, a **per-source authorization gate** (your own channels;
creators with documented authorization covering republication +
monetization on Rumble; or public-domain / Creative Commons licenses
compatible with commercial reuse), channel creation, approved
validation posts, then an automated daily pipeline (RSS monitor →
download → upload → confirm → delete the file) with a public dashboard
and weekly supervision.

This repository is the **skill**: instructions plus pipeline scripts.
Your Muse reads `SKILL.md`, installs the scripts on its own computer,
walks you through creating your Rumble account and an Oracle Cloud
Free Tier VM (`VM.Standard.E2.1.Micro`, 1 CPU / 1 GB RAM, default
storage — download/compression only, since its datacenter IP may get
HTTP 403 from Rumble), and runs the operation.

## Architecture (hybrid: GitHub showcase + Muse executor)

- **GitHub = showcase and memory.** This public repo distributes the
  skill. Your own repo hosts the dashboard on GitHub Pages (public
  link) and can version your config/state.
- **Your Muse computer = executor.** The pipeline (monitor, worker,
  uploader, reporter) runs on the Muse computer, scheduled by Muse
  crons and supervised weekly in chat. The upload route that works in
  practice is the **logged-in browser with a compressed file**
  (~100 MB practical ceiling; 720p when it fits, else 854×480) —
  pipeline-host and free-VM networks can get HTTP 403 from Rumble.
  Temporary-link staging through Muse storage is must-validate-first,
  not the default: it failed in practice with real-size files.
- **Oracle Cloud Free Tier VM = download/compression helper.** The
  standard setup guides you through creating one
  (`VM.Standard.E2.1.Micro`, 1 CPU / 1 GB RAM, default storage),
  including the parts beginners trip on: Oracle may ask for a payment
  card for identity verification even on the free tier (you enter it
  personally on Oracle's site, never in chat), the SSH key must be
  decided before creation because Oracle does not let you change it
  later, free capacity is intermittent, and 1 GB RAM means swap is
  mandatory and downloads/compression run strictly one file at a time.
- **Deliberately NOT GitHub Actions.** Running the pipeline on Actions
  risks account suspension (its terms cover CI/CD of the repo's own
  software, not a general-purpose cron), its datacenter IPs make the
  YouTube bot-check worse, and the Rumble session would have to live in
  cache/secrets renewed by hand. GitHub hosts pages; Muse does work.

```
YouTube sources ──RSS──▶ monitor ──▶ SQLite queue ──▶ worker
                                                        │ download (yt-dlp, WARP proxy, sequential)
                                                        │ compress (~100 MB) → upload via logged-in browser
                                                        ▼
                                              Rumble channels (own brand)
                                                        │ confirm via content manager
                                                        ▼
                                              delete file · reporter · dashboard
```

## How to start

Tell your Muse:

> Implement the skill at github.com/<owner>/<this-repo>

It will follow `SKILL.md`, assuming you are starting from zero:
install the pipeline under `~/workspace/rumble-mirror`, guide your
Rumble account creation step by step (password through the secure
entry card, never in chat; syndication verified OFF), guide the
Oracle Cloud Free Tier VM creation, then ask the **intake questions**
— how many channels you want to bring from YouTube to Rumble, posting
frequency per channel, theme/niche (or open to suggestions), language
and audience, and your starting point for sources. From your answers
it researches candidate channels and presents a shortlist **ranked by
a 0–10 potential score** (niche fit and estimated RPM, source size and
momentum, cadence fit, length/format, competition on Rumble, and how
feasible authorization is), each with a one-line rationale — scores
and RPM figures are estimates, never promises. Then it **asks you per
source whether you have authorization**. Only sources with a complete
authorization record (who granted it, when, scope, where the proof
lives) enter the config — a bare "yes" in chat does not unlock a
source, and the pipeline code refuses unrecorded sources. Then it
creates channels with their own brand and visual identity, shows you
exact preview posts for approval, uploads 2 validation posts per
channel, and only then turns on automation. After validation you may
approve **full automation** once — rounds every 12h, cap 2/day/channel
(or the frequency you chose at intake), newest first plus back
catalog, standard metadata, anti-duplication checks, and reports only
when something is stuck (verification loop, persistent bot-check,
session expiring). You still approve every new source, cap and
channel; nothing is created or changed without you.

## The rules baked into the method

- **Authorization gate (the lawful model).** Every enabled source
  carries a complete record in `config.yaml`: type (`own` / `creator`
  / `license`), who granted it, date, scope, and where the proof
  lives. The monitor skips unrecorded sources, the worker never
  selects/downloads/uploads them (asserted before download and again
  before upload), queued items are purged, and the reporter lists
  blocked sources. Credit, own-brand naming and a creator's absence
  from Rumble are **not** a rights basis.
- **Own brand only.** Never a third-party creator's name or avatar as
  the channel brand. The source is credited/attributed prominently in
  the channel description, the fixed tags and every video's credit
  line, exactly as the authorization or license requires.
- **Practical filter (secondary).** Prefer sources with no official
  *active* Rumble channel so the mirror does not compete with the
  creator's own presence. This is a business filter only — it never
  substitutes for authorization.
- **Syndication always OFF** (YouTube/Facebook/Vimeo) unless the
  recorded authorization explicitly covers it.
- **"Rumble Player" license** on every upload (60% of net ad revenue
  collected in the player; you retain all rights). Selecting it
  warrants you hold the necessary rights — the gate is what makes
  that true. Never Video Management.
- **No fake viewers, ever.** No residential proxies or any view-fraud
  scheme. Cloudflare WARP in proxy mode is used only as download
  egress against the YouTube bot-check.
- **Verification blocks: pause first, solver as alternative.** If
  Rumble falls into a human-verification/Cloudflare loop, the primary
  route is to pause the round, preserve files and queue, retry hours
  later (it eases on its own) or resolve it in the live browser. A
  local FlareSolverr instance is the documented alternative method if
  the primary route keeps failing; the long-term official route is a
  Simple Upload API token requested from Rumble.
- **One true queue across routes.** Uploads done outside the pipeline
  get their URL registered in the queue immediately, and the queue is
  reconciled against the public pages before every batch or retry —
  that is what prevents republishing live videos.
- **Cleanup:** the video file is deleted immediately after a confirmed
  upload; failures are kept at most 48 hours; a disk guard pauses
  downloads below 10 GB free.
- **Hard confirmation:** a video counts as published only when the
  content manager lists it and the public page verifies (by `og:title`
  or URL slug, never the database title — sources retitle). The daily
  cap counts every upload that generated a URL.

## Honest risks — read before starting

- **Rights risk is managed, not zero.** The gate keeps the pipeline
  to sources you own, are authorized for, or that are licensed for
  commercial reuse — but scope limits, expiry/revocation, per-video
  license differences and attribution terms are real. Read each
  authorization/license for what it actually covers (republication
  AND monetization on Rumble), record limits honestly, disable a
  source the day its basis ends, and keep the proof reachable. Rumble
  can still remove videos on a complaint; a complete record is your
  evidence in response.
- **YouTube bot-check is the #1 technical risk.** Downloads come from a
  datacenter IP, and YouTube blocks extraction in waves ("Sign in to
  confirm you're not a bot"). Plan A is Cloudflare WARP in proxy mode
  on the Muse computer; if it cannot be installed or stops working,
  the pipeline pauses and reports instead of improvising. Expect
  intermittent failed rounds.
- **Money is slow and small at first.** Cashout minimum is **US$ 50 in
  settled earnings**. Ad earnings can take 1–180 days to be deposited,
  stay estimated for 15–60 days, and cash can take roughly six months
  to become available. There is no official Rumble RPM table.
- **No per-channel revenue metric.** Rumble reports earnings at account
  level only. Per-channel judgment uses published counts, sampled
  public views, followers and comments — never an invented revenue
  split.
- **Upload networks can be blocked.** Datacenter IPs (pipeline hosts,
  free VMs) can get HTTP 403 from Rumble, and temporary-link staging
  failed in practice with real-size files. The working route is the
  logged-in browser with a compressed file (~100 MB ceiling); quality
  below the approved one is always your decision, never silent.
  Human-verification loops happen too: pause, preserve, retry later
  (local FlareSolverr is the alternative method).
- **Session expiry.** The Rumble login session lasts roughly 30 days;
  renewal needs you to log in again. The skill checks expiry weekly
  and warns about a week before it lapses. Browser and uploader
  profiles are distinct — logging in one does not log in the other.
- **Muse VM replacement.** Muse's computer is replaced on runtime
  updates: processes stop, the home directory persists. Everything
  lives under `~/workspace`, scheduling is via Muse crons, and a
  health check re-establishes whatever is missing.

## Repository layout

```
SKILL.md                  the playbook your Muse follows, end to end
scripts/                  monitor, worker, uploader, reporter, session check, setup
templates/                config.yaml.example, description/credit templates
painel/                   GitHub Pages dashboard (index.html + data.json + spec)
.gitignore                strict: profile, cookies, secrets, DBs, logs, downloads, brand images
```

## Requirements

A Muse account (its computer runs the pipeline). The setup guides you
through creating the rest: a Rumble account, an Oracle Cloud Free Tier
account and VM (`VM.Standard.E2.1.Micro`, 1 CPU / 1 GB RAM, default
storage; Oracle may request a payment card for identity verification
even on the free tier — you enter it personally, never in chat), and a
GitHub account for the dashboard repo. System tools: Python 3,
ffmpeg/ffprobe, Xvfb, curl; Cloudflare WARP (`warp-cli`) strongly
recommended; optional local FlareSolverr (alternative method for
Cloudflare blocks). `scripts/setup.sh` installs the Python side and
reports what is missing.
