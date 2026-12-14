# Rumble Mirror — a Muse skill

A reusable method for running **own-brand Rumble channels that mirror
selected YouTube creators**, operated end to end by your Muse: source
research with an anti-impersonation rule, channel creation, approved
validation posts, then an automated daily pipeline (RSS monitor →
download → upload → confirm → delete the file) with a public dashboard
and weekly supervision.

This repository is the **skill**: instructions plus pipeline scripts.
Your Muse reads `SKILL.md`, installs the scripts on its own computer,
guides your Rumble account setup, and runs the operation. No external
VM is needed.

## Architecture (hybrid: GitHub showcase + Muse executor)

- **GitHub = showcase and memory.** This public repo distributes the
  skill. Your own repo hosts the dashboard on GitHub Pages (public
  link) and can version your config/state.
- **Your Muse computer = executor.** The pipeline (monitor, worker,
  uploader, reporter) runs where your Rumble session lives, scheduled
  by Muse crons ~4×/day, supervised weekly in chat.
- **Deliberately NOT GitHub Actions.** Running the pipeline on Actions
  risks account suspension (its terms cover CI/CD of the repo's own
  software, not a general-purpose cron), its datacenter IPs make the
  YouTube bot-check worse, and the Rumble session would have to live in
  cache/secrets renewed by hand. GitHub hosts pages; Muse does work.

```
YouTube sources ──RSS──▶ monitor ──▶ SQLite queue ──▶ worker
                                                        │ download (yt-dlp, WARP proxy)
                                                        │ upload (Playwright, headed)
                                                        ▼
                                              Rumble channels (own brand)
                                                        │ confirm via content manager
                                                        ▼
                                              delete file · reporter · dashboard
```

## How to start

Tell your Muse:

> Implement the skill at github.com/<owner>/<this-repo>

It will follow `SKILL.md`: install the pipeline under
`~/workspace/rumble-mirror`, guide your Rumble account creation/login
(password through the secure entry card, never in chat), research
sources under the AVOID rule, create channels with their own brand,
show you exact preview posts for approval, upload 2 validation posts
per channel, and only then turn on automation. You approve every new
source, cap and channel; nothing is created or changed without you.

## The rules baked into the method

- **Own brand only.** Never a source creator's name or avatar as the
  channel brand. The creator is credited prominently in the channel
  description, the fixed tags and every video's credit line.
- **AVOID rule.** A source with an official *active* Rumble channel is
  out. Multi-source channels may use a source whose verified official
  channel has been dormant 12+ months (recorded; swap it out if the
  creator returns or complains). Single-source channels require *zero*
  official Rumble presence, not even dormant — exceptions only by your
  explicit, recorded decision.
- **Syndication always OFF** (YouTube/Facebook/Vimeo). Republishing
  mirrored content back to YouTube is a near-certain strike, with no
  revenue gain.
- **"Rumble Player" license** on every upload (60% of net ad revenue
  collected in the player; you retain all rights). Never Video
  Management.
- **No fake viewers, ever.** No residential proxies or any view-fraud
  scheme. Cloudflare WARP in proxy mode is used only as download
  egress against the YouTube bot-check.
- **Cleanup:** the video file is deleted immediately after a confirmed
  upload; failures are kept at most 48 hours; a disk guard pauses
  downloads below 10 GB free.
- **Hard confirmation:** a video counts as published only when the
  content manager lists it and the public page verifies (by `og:title`
  or URL slug, never the database title — sources retitle). The daily
  cap counts every upload that generated a URL.

## Honest risks — read before starting

- **Copyright / account risk.** Mirroring uploads third-party videos.
  The upload flow has you warrant that you own or license the content,
  and Rumble can remove videos on a rights-holder complaint; punishment
  can escalate to the whole account, all channels and earnings. The
  AVOID rule, own-brand naming and credit lines reduce exposure; they
  do not eliminate it. This is your decision to make with open eyes.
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
- **Session expiry.** The Rumble login session lasts roughly 30 days;
  renewal needs you to log in again. The skill checks expiry weekly
  and warns before it lapses.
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

A Muse account (its computer runs the pipeline), a Rumble account, and
a GitHub account for the dashboard repo. System tools: Python 3,
ffmpeg/ffprobe, Xvfb, curl; Cloudflare WARP (`warp-cli`) strongly
recommended. `scripts/setup.sh` installs the Python side and reports
what is missing.
