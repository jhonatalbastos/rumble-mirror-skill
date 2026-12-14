# Dashboard (painel) — GitHub Pages spec

The dashboard is the public showcase of the hybrid design: **GitHub hosts
the page, the implementer's Muse computer does all the work.** The
channels it lists mirror authorized sources only (own channels,
documented creator authorization, or commercial-reuse licenses —
recorded per source in the pipeline config; see `SKILL.md`). No
GitHub Actions executor — running the pipeline on Actions risks account
suspension (Actions terms are for CI/CD of the repo's own software) and
its datacenter IPs make the YouTube bot-check worse. GitHub's job here
is only: distribute the skill, host this static page, and version state.

## Setup (once, in the implementer's OWN repo)

1. The implementer creates their own GitHub repo (e.g.
   `rumble-mirror-state`) — public if they want the dashboard link
   public, which is the point of this design.
2. Copy `index.html` and `data.json` from this folder into that repo
   (root, or a `docs/` folder).
3. Enable GitHub Pages for that repo/branch/folder. The dashboard is
   then reachable at the Pages URL — the public link to share.
4. Keep the pipeline's `config.yaml` versioned in the same repo if
   desired. **Never** commit the browser profile, cookies/session,
   `.env`, tokens, the SQLite DB, logs or downloads — the strict
   `.gitignore` in this skill repo is the template.

## Refresh procedure (the implementer's Muse, after rounds)

After each worker round (or at least in the weekly supervision), Muse
rebuilds `data.json` and publishes it to the implementer's repo in one
consolidated commit:

- **Published counts per channel** — from the pipeline DB
  (`data/report.json`, written by `reporter.py`).
- **Views sample + top video + followers per channel** — read from the
  public channel pages. Label them as a sample: first-page public
  counts are not official lifetime totals.
- **Comments total** — count of audience comment notifications seen;
  notification emails do not include comment text, so Muse drafts
  replies only when the owner pastes the text, and never posts without
  approval.
- **Earnings (account level only)** — from the account earnings page,
  with the date it was fetched. Rumble provides **no per-channel
  revenue metric**: never invent or imply a per-channel split. If the
  earnings figure is stale, say so in `earnings_as_of`.
- **Latest published** — newest items with channel, title, URL, date.
- `updated_at` — refresh timestamp (UTC ISO).

## data.json schema

See the example `data.json` in this folder. Fields: `updated_at`,
`account`, `earnings_30d_usd` (nullable), `earnings_as_of` (nullable),
`comments_total`, `channels[]` (`name`, `url`, `published`,
`views_sample`, `top_video_views`, `followers`, `test_window`), and
`latest_published[]` (`channel`, `title`, `url`, `published_at`).
`index.html` renders exactly this schema and carries the caveats
(account-level earnings, sampled views, US$ 50 cashout minimum, slow
payouts) on the page itself.
