#!/usr/bin/env python3
"""Rumble Mirror — shared modules.

Config, SQLite state, optional Cloudflare WARP (proxy mode), disk guard,
deterministic metadata templates, item selection (queue + evergreen
back-catalog seeding) and cleanup.

Cleanup rule (non-negotiable): the video file is deleted immediately after
the upload is CONFIRMED (URL captured, verified, recorded in SQLite) —
never before. Failed/filtered items keep their files at most 48 hours.

Everything lives next to these scripts (BASE). On the implementer's Muse
computer the install directory is ~/workspace/rumble-mirror/, with the
scripts in its root (or a scripts/ subfolder — BASE follows this file).
"""
import json
import re
import shutil
import sqlite3
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent
# If the scripts sit in a scripts/ subfolder, state lives one level up.
if BASE.name == "scripts":
    BASE = BASE.parent
DOWNLOADS = BASE / "data" / "downloads"
CLEANUP_LOG = BASE / "data" / "cleanup.log"
STATUS_JSON = BASE / "data" / "status.json"
PREVIEWS = BASE / "data" / "previews"

DISK_MIN_FREE_GB = 10
FAILED_RETENTION_HOURS = 48

# Niche -> category label used in previews. The uploader maps these to
# Rumble's real categories by stable data-value (see uploader.py):
# "Finance" and "Education" do NOT exist as Rumble upload categories.
CATEGORY_BY_NICHE = {
    "finance": "Finance",        # -> Finance & Crypto (data-value 16)
    "explainer": "Education",    # -> Health & Science (data-value 6)
    "news": "News",              # -> News (data-value 5)
    "politics": "News",          # -> News (data-value 5)
    "crime": "Entertainment",    # -> Entertainment (data-value 15)
}
# Evergreen niches may seed from the back catalog (seen_baseline) when no
# fresh release is queued. News/politics publish fresh releases only.
EVERGREEN_NICHES = {"finance", "explainer", "crime"}

# Generic per-niche description block (2 lines). A channel overrides this
# with its own `description_lines` in config.yaml — that is where the
# channel's own brand name belongs. Never put a source creator's name in
# the channel brand; the creator is credited in the credit line of every
# video, in the channel description and in the fixed tags.
NICHE_LINES = {
    "finance": [
        "Personal finance and investing — explained in plain English.",
        "New video every day.",
    ],
    "explainer": [
        "Big projects, turning points and hidden stories — explained clearly.",
        "New video every day.",
    ],
    "news": [
        "Reporting and analysis on wars, geopolitics and world events.",
        "New videos every day.",
    ],
    "politics": [
        "Political commentary and analysis.",
        "New videos every day.",
    ],
    "crime": [
        "True crime case files — full-length investigations and the stories behind the cases.",
        "New case every day.",
    ],
}

# Generic per-niche fixed tags. A channel overrides with its own `tags` in
# config.yaml (include the source creator's name there for discovery).
FIXED_TAGS = {
    "finance": ["personal finance", "investing", "money", "retirement", "taxes"],
    "explainer": ["geopolitics", "history", "documentary", "explained"],
    "news": ["news", "geopolitics", "world news", "analysis"],
    "politics": ["politics", "conservative", "news", "commentary"],
    "crime": ["true crime", "crime", "cold case", "murder mystery", "investigation", "documentary"],
}

VIDEOS_SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id        TEXT PRIMARY KEY,
    source_name     TEXT NOT NULL,
    source_yt_id    TEXT NOT NULL,
    target_channel  TEXT NOT NULL,
    title           TEXT,
    published       TEXT,
    url             TEXT,
    state           TEXT NOT NULL DEFAULT 'new',
    first_seen_at   TEXT NOT NULL
);
"""

EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS disabled_source_events (
    ts             TEXT NOT NULL,
    target_channel TEXT NOT NULL,
    source_name    TEXT NOT NULL,
    video_id       TEXT,
    action         TEXT NOT NULL
);
"""

MIGRATIONS = [
    "ALTER TABLE videos ADD COLUMN duration_sec INTEGER",
    "ALTER TABLE videos ADD COLUMN width INTEGER",
    "ALTER TABLE videos ADD COLUMN height INTEGER",
    "ALTER TABLE videos ADD COLUMN fps REAL",
    "ALTER TABLE videos ADD COLUMN is_live INTEGER",
    "ALTER TABLE videos ADD COLUMN seed INTEGER DEFAULT 0",
    "ALTER TABLE videos ADD COLUMN attempts INTEGER DEFAULT 0",
    "ALTER TABLE videos ADD COLUMN fail_reason TEXT",
    "ALTER TABLE videos ADD COLUMN rumble_url TEXT",
    "ALTER TABLE videos ADD COLUMN file_path TEXT",
    "ALTER TABLE videos ADD COLUMN downloaded_at TEXT",
    "ALTER TABLE videos ADD COLUMN published_at TEXT",
    "ALTER TABLE videos ADD COLUMN last_attempt_at TEXT",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config() -> dict:
    return yaml.safe_load((BASE / "config.yaml").read_text(encoding="utf-8"))


def defaults(cfg: dict) -> dict:
    return cfg.get("defaults", {}) or {}


def connect_db(cfg: dict) -> sqlite3.Connection:
    db_path = BASE / defaults(cfg).get("state_db", "data/seen.db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(VIDEOS_SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(videos)")}
    for stmt in MIGRATIONS:
        col = stmt.split("ADD COLUMN")[1].strip().split()[0]
        if col not in cols:
            conn.execute(stmt)
    conn.execute(EVENTS_SCHEMA)
    conn.commit()
    return conn


def channel_by_name(cfg: dict, name: str) -> dict | None:
    for ch in cfg.get("channels", []):
        if ch.get("name") == name:
            return ch
    return None


def free_gb() -> float:
    return shutil.disk_usage(BASE).free / (1024 ** 3)


def ytdlp_path() -> str:
    """yt-dlp: prefer the install venv, fall back to PATH."""
    cand = BASE / "venv" / "bin" / "yt-dlp"
    if cand.exists():
        return str(cand)
    return shutil.which("yt-dlp") or "yt-dlp"


def deno_path() -> str | None:
    """Optional JS runtime for yt-dlp (some formats need it)."""
    cand = BASE / "bin" / "deno"
    if cand.exists():
        return str(cand)
    return shutil.which("deno")


# ------------------------------------------------------------------- WARP
# Plan A against the YouTube bot-check ("Sign in to confirm you're not a
# bot"), which hits datacenter IPs in waves. WARP runs in PROXY MODE ONLY:
# a local SOCKS5 passed explicitly to yt-dlp. The machine's default route
# never changes. This is an egress change for downloads, NOT a viewer
# scheme — residential proxies / fake viewers are fraud and are banned by
# this skill. If WARP cannot be installed or connected, the round pauses
# and reports; never improvise another workaround.

def warp_enabled(cfg: dict) -> bool:
    return bool(defaults(cfg).get("use_warp", True))


def warp_proxy(cfg: dict) -> str:
    return defaults(cfg).get("warp_proxy", "socks5h://127.0.0.1:40000")


def _run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def warp_connect(cfg: dict, log=print) -> bool:
    """Connect WARP in proxy mode and verify warp=on. Never touches the
    default route. Returns False (round must pause) on any failure."""
    if not warp_enabled(cfg):
        log("[warp] disabled in config (defaults.use_warp=false) — direct egress")
        return True
    if not shutil.which("warp-cli"):
        log("[warp] warp-cli not installed — cannot connect. Pause and report; "
            "do not improvise a workaround.")
        return False
    try:
        # --accept-tos is a GLOBAL flag: it goes before the subcommand.
        _run(["warp-cli", "--accept-tos", "mode", "proxy"])
        _run(["warp-cli", "--accept-tos", "connect"])
        for _ in range(15):
            out = _run(["warp-cli", "--accept-tos", "status"]).stdout
            if "Connected" in out:
                chk = _run(
                    ["curl", "-s", "--max-time", "15", "--proxy", warp_proxy(cfg),
                     "https://www.cloudflare.com/cdn-cgi/trace"]
                ).stdout
                ok = "warp=on" in chk
                log(f"[warp] connected (proxy mode); warp=on check: {ok}")
                return ok
            time.sleep(2)
    except Exception as exc:
        log(f"[warp] ERROR connecting: {exc!r}")
    return False


def warp_disconnect(cfg: dict, log=print) -> None:
    if not warp_enabled(cfg) or not shutil.which("warp-cli"):
        return
    try:
        _run(["warp-cli", "--accept-tos", "disconnect"])
        log("[warp] disconnected")
    except Exception as exc:
        log(f"[warp] ERROR disconnecting: {exc!r}")


# --------------------------------------------------------------- metadata
def adapt_title(original: str) -> str:
    t = re.sub(r"\s+", " ", (original or "").strip())
    if len(t) <= 100:
        return t
    cut = t[:100].rsplit(" ", 1)[0]
    return cut or t[:100]


_URL_RE = re.compile(
    r"(https?://\S+|www\.\S+|\b[\w-]+\.(?:com|net|org|io|co|tv|gg|me|shop|store|link|site|online)\b\S*)",
    re.IGNORECASE,
)
_PROMO_RE = re.compile(
    r"(social\s+media|subscri|follow\s+(me|us|on|@|him|her|them)|sponsor|merch|patreon|affiliate"
    r"|call\s+now|use\s+code|promo\s+code|discount\s+code"
    r"|trusted\s+partner|our\s+partner|brought to you by"
    r"|check\s+out\s+(my|our|his|her|their)\b|other\s+(youtube\s+)?channels)",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}|\b\d{3}-[A-Z]{4,}\b)")


def clean_excerpt(raw: str, limit: int = 500) -> str:
    """Cleaned excerpt of the source description: every URL removed, promo
    lines stripped whole (subscribe/follow calls, sponsor/merch/patreon/
    affiliate lines, discount codes, phone numbers, cross-promo), cut at
    the last sentence boundary within ~limit chars — never mid-word.
    Returns '' when nothing usable remains (the excerpt is then omitted)."""
    if not raw:
        return ""
    kept = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        if _PROMO_RE.search(line) or _URL_RE.search(line) or _PHONE_RE.search(line):
            continue  # promo / link / phone line: dropped whole
        kept.append(line)
    text = re.sub(r"\s+", " ", " ".join(kept)).strip()
    if not text:
        return ""
    if len(text) <= limit:
        # drop a trailing fragment without punctuation (e.g. a "References"
        # heading whose link list was removed)
        ends = list(re.finditer(r"[.!?](?:\s|$)", text))
        if ends and ends[-1].start() + 1 < len(text):
            return text[: ends[-1].start() + 1].strip()
        return text
    window = text[:limit]
    ends = list(re.finditer(r"[.!?](?:\s|$)", window))
    if not ends:
        return ""  # no sentence boundary in range: nothing usable
    return window[: ends[-1].start() + 1].strip()


def build_metadata(channel: dict, item: dict, yt_meta: dict) -> dict:
    """Deterministic metadata for one post (no per-video AI). The same
    inputs always produce byte-identical output, which is what makes the
    preview -> approval -> upload flow exact."""
    niche = channel.get("niche", "")
    title = adapt_title(yt_meta.get("title") or item.get("title") or "")
    credit = (
        f"Originally published by {item.get('source_name')} on YouTube: "
        f"https://www.youtube.com/watch?v={item['video_id']}"
    )
    excerpt = clean_excerpt(yt_meta.get("description") or "")
    lines = channel.get("description_lines") or NICHE_LINES.get(niche, [])
    parts = list(lines) + ["", credit]
    if excerpt:
        parts += ["", excerpt]
    tags = list(channel.get("tags") or FIXED_TAGS.get(niche, []))
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']{2,}", title.lower()):
        if w not in tags and len(tags) < 15:
            tags.append(w)
    return {
        "title": title,
        "description": "\n".join(parts),
        "tags": tags,
        "category": channel.get("category") or CATEGORY_BY_NICHE.get(niche, ""),
        # License option: always "Rumble Player" (60% of net ad revenue
        # collected in the player; the uploader retains all rights).
        # Selecting it warrants the uploader holds the necessary rights —
        # which is exactly what the authorization gate records before any
        # source reaches this point. Never Video Management.
        "license": "Rumble Player",
        "rumble_channel_url": channel.get("rumble_channel", ""),
        "channel_name": channel.get("name", ""),
    }


# ------------------------------------------------------ authorization gate
# LAWFUL MODEL (hard gate, enforced in code): a source may be monitored,
# downloaded or uploaded ONLY with a complete authorization record in
# config.yaml. Eligible bases, and only these:
#   own     — the owner's own YouTube channel;
#   creator — documented authorization from the creator covering
#             republication AND monetization on Rumble;
#   license — public domain or a Creative Commons license compatible
#             with commercial reuse (e.g. CC BY; NOT CC BY-NC).
# Credit lines, own-brand naming and a creator's absence from Rumble are
# NOT a rights basis and never substitute for this record. A bare "yes"
# in chat does not unlock a source: who granted it, when, the scope, and
# where the proof lives must all be recorded first (metadata only; the
# proof document itself is never required). Optional `conditions`
# records required terms, such as exact channel-description text/links.
# Sources without a
# complete record are skipped by the monitor, never selected by the
# worker, refused again before download and before upload, purged from
# the queue, and surfaced by the reporter.

AUTH_TYPES = {"own", "creator", "license"}
_PLACEHOLDER_RE = re.compile(
    r"(todo|placeholder|xxxx|<[^>]*>|example\.com|change[- ]?me)",
    re.IGNORECASE,
)


def _auth_field_ok(value) -> bool:
    """A record field counts only if present, non-trivial, and not a
    template placeholder."""
    if value is None:
        return False
    text = str(value).strip()
    return len(text) >= 3 and not _PLACEHOLDER_RE.search(text)


def _auth_date_ok(value) -> bool:
    if isinstance(value, (date, datetime)):
        return True
    if not _auth_field_ok(value):
        return False
    try:
        date.fromisoformat(str(value).strip()[:10])
        return True
    except ValueError:
        return False


def authorization_problems(source: dict) -> list[str]:
    """Why this source's authorization record is incomplete ([] = the
    gate passes). Scope wording is checked so a vague record cannot
    unlock republication + monetization by accident."""
    auth = source.get("authorization")
    if not isinstance(auth, dict) or not auth:
        return ["no authorization record"]
    problems = []
    atype = str(auth.get("type") or "").strip().lower()
    if atype not in AUTH_TYPES:
        problems.append("authorization.type must be own|creator|license")
    if not _auth_field_ok(auth.get("granted_by")):
        problems.append("authorization.granted_by missing/placeholder")
    if not _auth_date_ok(auth.get("date")):
        problems.append("authorization.date missing/not an ISO date")
    if not _auth_field_ok(auth.get("proof")):
        problems.append("authorization.proof (where the proof lives) missing/placeholder")
    if "conditions" in auth:
        conditions = auth.get("conditions")
        if not isinstance(conditions, str) or not _auth_field_ok(conditions):
            problems.append("authorization.conditions must be a non-placeholder string when provided")
    scope = str(auth.get("scope") or "")
    if not _auth_field_ok(scope):
        problems.append("authorization.scope missing/placeholder")
    else:
        low = scope.lower()
        if atype == "creator":
            if "rumble" not in low:
                problems.append("authorization.scope must name Rumble")
            if not re.search(r"republish|republication|repost|mirror|distribut", low):
                problems.append("authorization.scope must cover republication")
            if not re.search(r"monet|revenue|commercial", low):
                problems.append("authorization.scope must cover monetization")
        elif atype == "license":
            if not re.search(r"commercial|monet|revenue", low):
                problems.append("authorization.scope must state commercial reuse is allowed")
            if re.search(r"\bnc\b|non-?commercial", low) and "not" not in low:
                problems.append("non-commercial licenses are not compatible with monetized reuse")
        elif atype == "own":
            if not re.search(r"own|owner|mine|my channel", low):
                problems.append("authorization.scope must state it is the owner's own channel")
    return problems


def source_authorized(source: dict) -> bool:
    return not authorization_problems(source)


def blocked_sources(cfg: dict) -> list[dict]:
    """Enabled sources the authorization gate is currently blocking:
    [{channel, source, problems}]. Disabled sources are not listed —
    a disabled backup without a record is normal; enabling it is what
    requires the record."""
    blocked = []
    for channel in cfg.get("channels", []):
        for src in channel.get("sources", []):
            if not src.get("enabled"):
                continue
            problems = authorization_problems(src)
            if problems:
                blocked.append({
                    "channel": channel.get("name"),
                    "source": src.get("name"),
                    "problems": problems,
                })
    return blocked


def log_blocked_sources(cfg: dict, log=print) -> list[dict]:
    blocked = blocked_sources(cfg)
    for b in blocked:
        log(f"[auth-gate] BLOCKED {b['source']} -> {b['channel']}: "
            f"{'; '.join(b['problems'])} — source skipped until a complete "
            f"authorization record is in config.yaml")
    return blocked


# -------------------------------------------------------------- selection
def enabled_source_names(channel: dict) -> list[str]:
    return [s.get("name") for s in channel.get("sources", []) if s.get("enabled")]


def eligible_source_names(channel: dict) -> list[str]:
    """Enabled AND authorized — the only sources the pipeline may touch."""
    return [s.get("name") for s in channel.get("sources", [])
            if s.get("enabled") and source_authorized(s)]


def source_enabled(channel: dict, source_name: str | None) -> bool:
    """True only if the source is in the channel config AND enabled.
    A source absent from the config counts as disabled."""
    for s in channel.get("sources", []):
        if s.get("name") == source_name:
            return bool(s.get("enabled"))
    return False


def source_block_reason(channel: dict, source_name: str | None) -> str | None:
    """None when the source may proceed (present, enabled, authorized);
    otherwise the exact reason it is refused."""
    for s in channel.get("sources", []):
        if s.get("name") == source_name:
            if not s.get("enabled"):
                return f"source disabled in config: {source_name}"
            problems = authorization_problems(s)
            if problems:
                return (f"authorization gate: {source_name} has no complete "
                        f"authorization record ({'; '.join(problems)})")
            return None
    return f"source not in config: {source_name}"


def source_eligible(channel: dict, source_name: str | None) -> bool:
    return source_block_reason(channel, source_name) is None


def record_disabled_event(conn: sqlite3.Connection, channel_name: str,
                          source_name: str, video_id: str | None, action: str) -> None:
    conn.execute(
        "INSERT INTO disabled_source_events (ts, target_channel, source_name, video_id, action) "
        "VALUES (?, ?, ?, ?, ?)",
        (now_iso(), channel_name, source_name, video_id, action),
    )


def disabled_source_events_last_24h(conn: sqlite3.Connection) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM disabled_source_events WHERE ts >= ?", (cutoff,)
        ).fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def purge_disabled_sources(conn: sqlite3.Connection, cfg: dict, log=print) -> dict:
    """PURGE (authorization-gate + disabled-source defense): delete every
    baseline/queued item whose source is DISABLED in the config or lacks
    a complete authorization record — such an item must never be selected
    or published. Each removal is recorded in disabled_source_events.
    Returns {(channel, source): removed}."""
    removed: dict[tuple[str, str], int] = {}
    for channel in cfg.get("channels", []):
        for src in channel.get("sources", []):
            if src.get("enabled") and source_authorized(src):
                continue
            src_name = src.get("name")
            rows = conn.execute(
                "SELECT * FROM videos WHERE target_channel = ? AND source_name = ? "
                "AND state IN ('seen_baseline', 'new')",
                (channel["name"], src_name),
            ).fetchall()
            for row in rows:
                item = dict(row)
                if item.get("file_path"):
                    delete_item_files(item, reason="purge-disabled-source", log=log)
                record_disabled_event(conn, channel["name"], src_name,
                                      item["video_id"], "purged")
                conn.execute("DELETE FROM videos WHERE video_id = ?", (item["video_id"],))
            if rows:
                removed[(channel["name"], src_name)] = len(rows)
                why = ("disabled source" if not src.get("enabled")
                       else "source without a complete authorization record")
                log(f"[purge] {channel['name']} / {src_name}: {len(rows)} item(s) "
                    f"from a {why} removed from the DB")
    conn.commit()
    return removed


RUMBLE_URL_RE = re.compile(r"https?://rumble\.com/v[0-9A-Za-z]+")


def extract_rumble_url(text: str | None) -> str | None:
    """First Rumble video URL in a text (e.g. the fail_reason of an upload
    whose public-page verification failed after the manager confirmed)."""
    if not text:
        return None
    m = RUMBLE_URL_RE.search(text)
    return m.group(0) if m else None


def published_today(conn: sqlite3.Connection, channel_name: str) -> int:
    """Uploads GENERATED today (UTC) for the channel: confirmed published
    items PLUS limbo items ('downloaded' with a Rumble URL recorded in
    fail_reason). The daily cap counts every upload that generated a URL.

    Counting only state='published' is a proven defect: when public-page
    verification fails (Cloudflare/processing), the item sits in limbo
    with its URL already confirmed by the content manager, the counter
    stays at 0, and every round uploads the next item — blowing through
    the cap. Limbo counts by attempt day (last_attempt_at)."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    verified = conn.execute(
        "SELECT COUNT(*) FROM videos WHERE target_channel = ? "
        "AND state = 'published' AND substr(published_at, 1, 10) = ?",
        (channel_name, today),
    ).fetchone()[0]
    limbo = conn.execute(
        "SELECT COUNT(*) FROM videos WHERE target_channel = ? "
        "AND state = 'downloaded' AND fail_reason LIKE '%rumble.com/v%' "
        "AND substr(last_attempt_at, 1, 10) = ?",
        (channel_name, today),
    ).fetchone()[0]
    return verified + limbo


def select_next(conn: sqlite3.Connection, channel: dict,
                exclude_ids: tuple | list = ()) -> dict | None:
    """Next item for the channel: 'new' queue first (oldest first); with no
    fresh release, an evergreen channel seeds from the baseline back
    catalog (newest first). Only ELIGIBLE sources are considered (enabled
    AND with a complete authorization record — the gate). Items in state
    'downloaded' are NEVER reselected — a downloaded
    item may already be live on Rumble with verification pending, and
    reselecting it risks a duplicate upload. Limbo items are reconciled
    against the content manager / public page, never blindly re-uploaded.
    Returns a dict or None."""
    name = channel["name"]
    enabled = eligible_source_names(channel)
    if not enabled:
        return None
    ph = ",".join("?" for _ in enabled)
    excl_sql = ""
    excl_args: list = []
    if exclude_ids:
        excl_sql = " AND video_id NOT IN (%s)" % ",".join("?" for _ in exclude_ids)
        excl_args = list(exclude_ids)
    row = conn.execute(
        f"SELECT * FROM videos WHERE target_channel = ? AND state = 'new' "
        f"AND source_name IN ({ph}){excl_sql} ORDER BY published ASC LIMIT 1",
        (name, *enabled, *excl_args),
    ).fetchone()
    if row:
        d = dict(row)
        d["seed"] = 0
        return d
    if channel.get("niche") in EVERGREEN_NICHES:
        row = conn.execute(
            f"SELECT * FROM videos WHERE target_channel = ? "
            f"AND state = 'seen_baseline' AND source_name IN ({ph}){excl_sql} "
            f"ORDER BY published DESC LIMIT 1",
            (name, *enabled, *excl_args),
        ).fetchone()
        if row:
            d = dict(row)
            d["seed"] = 1
            return d
    return None


# ---------------------------------------------------------------- cleanup
def log_cleanup(msg: str) -> None:
    CLEANUP_LOG.parent.mkdir(parents=True, exist_ok=True)
    with CLEANUP_LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"{now_iso()} {msg}\n")


def delete_item_files(item: dict, reason: str, log=print) -> None:
    """Delete an item's video file (and downloaded thumbnail). Use ONLY
    after a confirmed upload, in the 48h failure retention, or in preview."""
    vid = item["video_id"]
    removed = []
    fp = item.get("file_path")
    if fp and Path(fp).exists():
        Path(fp).unlink()
        removed.append(fp)
    if DOWNLOADS.exists():
        for cand in DOWNLOADS.glob(f"{vid}.*"):
            cand.unlink()
            removed.append(str(cand))
    for r in removed:
        log(f"[cleanup] deleted ({reason}): {r}")
        log_cleanup(f"DELETE video_id={vid} reason={reason} file={r}")


def cleanup_expired(conn: sqlite3.Connection, log=print) -> int:
    """Cleanup pass: files of failed/filtered items older than 48h, plus
    orphan files in the downloads directory older than 48h."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=FAILED_RETENTION_HOURS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM videos WHERE file_path IS NOT NULL AND downloaded_at IS NOT NULL "
        "AND downloaded_at < ? AND state IN ('failed', 'skipped', 'downloaded')",
        (cutoff,),
    ).fetchall()
    n = 0
    for row in rows:
        delete_item_files(dict(row), reason="retention-48h", log=log)
        conn.execute("UPDATE videos SET file_path = NULL WHERE video_id = ?", (row["video_id"],))
        n += 1
    if DOWNLOADS.exists():
        for f in DOWNLOADS.iterdir():
            age_h = (time.time() - f.stat().st_mtime) / 3600
            if age_h > FAILED_RETENTION_HOURS:
                f.unlink()
                log(f"[cleanup] orphan >48h deleted: {f}")
                log_cleanup(f"DELETE orphan file={f}")
                n += 1
    conn.commit()
    return n


def write_status(conn: sqlite3.Connection, extra: dict | None = None) -> dict:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    q = lambda sql, args=(): conn.execute(sql, args).fetchone()[0]  # noqa: E731
    status = {
        "published_total": q("SELECT COUNT(*) FROM videos WHERE state='published'"),
        # same rule as published_today(): published + limbo-with-URL today
        "published_today": (
            q("SELECT COUNT(*) FROM videos WHERE state='published' AND substr(published_at,1,10)=?", (today,))
            + q("SELECT COUNT(*) FROM videos WHERE state='downloaded' AND fail_reason LIKE '%rumble.com/v%' "
                "AND substr(last_attempt_at,1,10)=?", (today,))),
        "failed_total": q("SELECT COUNT(*) FROM videos WHERE state='failed'"),
        "failed_today": q(
            "SELECT COUNT(*) FROM videos WHERE state='failed' AND substr(last_attempt_at,1,10)=?", (today,)),
        "queued_new": q("SELECT COUNT(*) FROM videos WHERE state='new'"),
        "limbo_downloaded": q("SELECT COUNT(*) FROM videos WHERE state='downloaded'"),
        "disk_free_gb": round(free_gb(), 1),
        "updated_at": now_iso(),
    }
    if extra:
        status.update(extra)
    STATUS_JSON.parent.mkdir(parents=True, exist_ok=True)
    STATUS_JSON.write_text(json.dumps(status, indent=1), encoding="utf-8")
    return status
