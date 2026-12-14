#!/usr/bin/env python3
"""Rumble Mirror — worker.

Authorization gate first: only sources with a complete authorization
record in config.yaml (own channel / documented creator authorization
covering republication + monetization on Rumble / commercial-reuse
license) are ever selected, downloaded or uploaded. The gate is
asserted before download and again before upload against fresh config;
a source whose record is missing or incomplete is refused with the
exact reason logged. See common.authorization_problems.

Processes the monitor's queue respecting: per-channel daily cap (the cap
counts every upload that generated a Rumble URL — see
common.published_today), hard filters (no Shorts, no unfinished
lives/premieres, per-channel minimum duration), evergreen back-catalog
seeding, the disk guard (>= 10 GB free to download) and the cleanup
rule: the video file is DELETED immediately after the upload is
CONFIRMED (URL captured, verified, recorded in SQLite); failures keep
files at most 48h (cleanup pass at the start of every round).

Downloads go through Cloudflare WARP in proxy mode when enabled in
config (defaults.use_warp). If WARP cannot connect, the round pauses
and reports — never improvise another egress workaround, and never use
residential proxies or fake viewers (fraud).

Uploads run headed under a virtual display (see uploader.py rule 1):
  xvfb-run -a python3 worker.py

Usage:
  python worker.py                          # normal round (publishes)
  python worker.py --preview "Channel Name" [--count 2]
      # download + validate + print the exact prepared post(s), upload
      # NOTHING, delete the files, and store the metadata under
      # data/previews/ so the validation upload is byte-identical to
      # what the owner approved
  python worker.py --upload-next "Channel Name" [--count 2]
      # validation uploads for ONE channel (works while the channel is
      # still enabled: false in config); uses the stored preview
      # metadata when present and refuses to upload on any mismatch
"""
import json
import subprocess
import sys
from pathlib import Path

import common
import uploader

BASE = common.BASE
CFG: dict = {}


def log(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------ yt-dlp
def _ytdlp_base() -> list[str]:
    cmd = [common.ytdlp_path()]
    if common.warp_enabled(CFG):
        cmd += ["--proxy", common.warp_proxy(CFG)]
    deno = common.deno_path()
    if deno:
        cmd += ["--js-runtimes", f"deno:{deno}"]
    cmd += ["--no-playlist", "--no-warnings"]
    return cmd


def yt_extract(video_id: str) -> dict:
    url = f"https://www.youtube.com/watch?v={video_id}"
    proc = subprocess.run(
        _ytdlp_base() + ["--dump-single-json", url],
        capture_output=True, text=True, timeout=300,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(f"yt-dlp extract failed: {tail[-1] if tail else 'no output'}")
    return json.loads(proc.stdout)


def yt_download(video_id: str) -> Path:
    common.DOWNLOADS.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={video_id}"
    proc = subprocess.run(
        _ytdlp_base() + [
            "-f", "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
            "--merge-output-format", "mkv",
            "--write-thumbnail", "--convert-thumbnails", "jpg",
            "-o", str(common.DOWNLOADS / "%(id)s.%(ext)s"),
            url,
        ],
        capture_output=True, text=True, timeout=3600,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(f"yt-dlp download failed: {tail[-1] if tail else 'no output'}")
    for ext in ("mkv", "mp4", "webm"):
        cand = common.DOWNLOADS / f"{video_id}.{ext}"
        if cand.exists():
            return cand
    raise RuntimeError("download finished but no video file was found")


def ffprobe_info(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {(proc.stderr or '').strip()[:200]}")
    data = json.loads(proc.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    fps = 0.0
    rate = v.get("avg_frame_rate") or "0/1"
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except Exception:
        fps = 0.0
    return {
        "duration": float(data.get("format", {}).get("duration") or 0),
        "width": v.get("width"), "height": v.get("height"),
        "fps": round(fps, 2),
        "size_bytes": path.stat().st_size,
    }


def check_filters(channel: dict, yt_meta: dict) -> str | None:
    """Discard reason, or None when the item passes the hard filters."""
    live_status = yt_meta.get("live_status")
    if yt_meta.get("is_live") or live_status in ("is_live", "is_upcoming"):
        return f"unfinished live/premiere (live_status={live_status})"
    duration = int(yt_meta.get("duration") or 0)
    if 0 < duration < 180:
        return f"too short / Short ({duration}s < 180s)"
    min_d = int(channel.get("min_duration_sec") or 0)
    if duration and duration < min_d:
        return f"duration {duration}s below the channel minimum ({min_d}s)"
    return None


# ----------------------------------------------------------------- preview
def _preview_path(video_id: str) -> Path:
    return common.PREVIEWS / f"{video_id}.json"


def preview(channel_name: str, count: int = 1) -> int:
    """Prepare `count` exact posts for owner approval. Uploads nothing,
    deletes every downloaded file, and stores each post's metadata under
    data/previews/<video_id>.json for the byte-identical validation
    upload. Filtered items are marked 'skipped' and the preview advances
    (some source feeds interleave many Shorts — up to 15 items examined
    per requested post). An extraction failure (e.g. bot-check even via
    WARP) is recorded with its exact error; two extraction failures
    abort the preview."""
    global CFG
    CFG = common.load_config()
    channel = common.channel_by_name(CFG, channel_name)
    if not channel:
        log(f"[preview] channel not found in config: {channel_name!r}")
        return 2
    conn = common.connect_db(CFG)
    common.log_blocked_sources(CFG, log=log)
    common.purge_disabled_sources(conn, CFG, log=log)
    if not common.select_next(conn, channel):
        log(f"[preview] no queued/seed item for {channel_name}")
        return 0
    if common.free_gb() < common.DISK_MIN_FREE_GB:
        log(f"[preview] DISK GUARD: {common.free_gb():.1f} GB free < {common.DISK_MIN_FREE_GB} GB — download aborted")
        return 1
    if not common.warp_connect(CFG, log):
        log("[preview] WARP did not connect — aborting (pause and report)")
        return 1
    try:
        tried: list[str] = []
        extract_failures = 0
        prepared = 0
        examined = 0
        while prepared < count and examined < 15 * count:
            item = common.select_next(conn, channel, exclude_ids=tried)
            if not item:
                log("[preview] no other eligible item to try")
                break
            examined += 1
            kind = "SEED (back catalog)" if item["seed"] else "RELEASE (queue)"
            log(f"[preview] channel: {channel_name} | type: {kind}")
            log(f"[preview] source: {item['source_name']} | video_id: {item['video_id']}")
            log(f"[preview] original title: {item['title']}")
            try:
                meta_yt = yt_extract(item["video_id"])
            except Exception as exc:
                err = f"extract: {exc}"
                log(f"[preview] EXTRACT ERROR on {item['video_id']}: {err}")
                conn.execute(
                    "UPDATE videos SET attempts = COALESCE(attempts, 0) + 1, "
                    "last_attempt_at = ?, fail_reason = ? WHERE video_id = ?",
                    (common.now_iso(), err, item["video_id"]),
                )
                conn.commit()
                tried.append(item["video_id"])
                extract_failures += 1
                if extract_failures >= 2:
                    log("[preview] extraction failed twice — preview aborted")
                    return 1
                continue
            reason = check_filters(channel, meta_yt)
            if reason:
                log(f"[preview] item DISCARDED by filters: {reason} — marking skipped and advancing")
                conn.execute(
                    "UPDATE videos SET state = 'skipped', attempts = COALESCE(attempts, 0) + 1, "
                    "last_attempt_at = ?, fail_reason = ? WHERE video_id = ?",
                    (common.now_iso(), reason, item["video_id"]),
                )
                conn.commit()
                tried.append(item["video_id"])
                continue
            video = yt_download(item["video_id"])
            info = ffprobe_info(video)
            thumb = common.DOWNLOADS / f"{item['video_id']}.jpg"
            meta = common.build_metadata(channel, item, meta_yt)
            common.PREVIEWS.mkdir(parents=True, exist_ok=True)
            _preview_path(item["video_id"]).write_text(
                json.dumps({"video_id": item["video_id"], "channel": channel_name,
                            "source_name": item["source_name"], "metadata": meta},
                           indent=1, ensure_ascii=False),
                encoding="utf-8",
            )
            print("\n================ PREPARED POST (PREVIEW — NOTHING UPLOADED) ================")
            print(f"Destination   : {meta['channel_name']} ({meta['rumble_channel_url']})")
            print(f"Source        : {item['source_name']} (YouTube {item['video_id']})")
            print(f"Title         : {meta['title']}")
            print(f"Category      : {meta['category']}   License: {meta['license']}")
            print(f"Tags          : {', '.join(meta['tags'])}")
            print(f"Duration      : {info['duration']:.0f}s | {info['width']}x{info['height']} | {info['fps']} fps")
            print(f"File          : {video.name} ({info['size_bytes'] / 1e6:.1f} MB) | thumbnail: {'yes' if thumb.exists() else 'no'}")
            print("Description   :")
            print(meta["description"])
            print("============================================================================\n")
            # preview uploads nothing: delete what was downloaded
            common.delete_item_files(item, reason="preview-no-upload", log=log)
            tried.append(item["video_id"])
            prepared += 1
        if prepared < count:
            log(f"[preview] only {prepared}/{count} post(s) could be prepared")
            return 1
        return 0
    finally:
        common.warp_disconnect(CFG, log)


# ------------------------------------------------------------- normal round
def _abort_ineligible_source(conn, channel: dict, item: dict) -> str:
    """Abort the item because its source is not eligible (disabled, absent
    from config, or blocked by the authorization gate): mark 'skipped'
    with the recorded reason and log the event."""
    vid = item["video_id"]
    reason = (common.source_block_reason(channel, item.get("source_name"))
              or f"source not eligible: {item.get('source_name')}")
    conn.execute(
        "UPDATE videos SET state = 'skipped', fail_reason = ? WHERE video_id = ?",
        (reason, vid),
    )
    common.record_disabled_event(conn, channel["name"], item.get("source_name"),
                                 vid, "skipped")
    conn.commit()
    log(f"[worker] {vid}: ABORTED — {reason}")
    return "skipped"


def _approved_metadata(item: dict, channel: dict, meta_yt: dict) -> dict:
    """Metadata for the upload. When a stored preview exists for this
    item, the upload uses EXACTLY the approved preview metadata
    (byte-identical) and refuses to proceed if a rebuild disagrees —
    divergence means something changed since approval; stop and report
    instead of uploading unapproved text."""
    meta = common.build_metadata(channel, item, meta_yt)
    path = _preview_path(item["video_id"])
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
        approved = stored.get("metadata", {})
        for field in ("title", "description", "tags", "category"):
            if approved.get(field) != meta.get(field):
                raise RuntimeError(
                    f"preview metadata mismatch on {field} for {item['video_id']} — "
                    f"refusing to upload unapproved metadata; regenerate the preview "
                    f"and get fresh approval"
                )
        log(f"[worker] {item['video_id']}: metadata byte-identical to the approved preview")
        return approved
    return meta


def process_item(conn, channel: dict, item: dict) -> str:
    """Process one item through to publication or discard. Returns the
    outcome: published / failed / skipped / retry.

    State discipline: a failure BEFORE download returns the item to its
    queue state (retry next round, 'failed' after 2 attempts). A failure
    AFTER download leaves the item in 'downloaded' (limbo) — it may
    already be live with verification pending, so it is never reselected
    or re-uploaded; it is reconciled against the content manager /
    public page. The fail_reason carries the Rumble URL when one was
    generated, so the daily cap counts it."""
    vid = item["video_id"]
    # ASSERT 1 (before extract/download): source must be eligible —
    # enabled AND with a complete authorization record.
    if not common.source_eligible(channel, item.get("source_name")):
        return _abort_ineligible_source(conn, channel, item)
    attempts = int(item.get("attempts") or 0) + 1
    conn.execute(
        "UPDATE videos SET attempts = ?, last_attempt_at = ?, seed = ? WHERE video_id = ?",
        (attempts, common.now_iso(), int(item.get("seed") or 0), vid),
    )
    conn.commit()

    def fail(reason: str) -> str:
        final = attempts >= 2
        state = "failed" if final else item["state"]
        conn.execute(
            "UPDATE videos SET state = ?, fail_reason = ? WHERE video_id = ?",
            (state, reason, vid),
        )
        conn.commit()
        log(f"[worker] {vid}: {reason} -> state={state} (attempt {attempts})")
        return "failed" if final else "retry"

    try:
        meta_yt = yt_extract(vid)
    except Exception as exc:
        return fail(f"extract: {exc}")
    reason = check_filters(channel, meta_yt)
    if reason:
        conn.execute(
            "UPDATE videos SET state = 'skipped', fail_reason = ? WHERE video_id = ?",
            (reason, vid),
        )
        conn.commit()
        log(f"[worker] {vid}: discarded — {reason}")
        return "skipped"
    try:
        video = yt_download(vid)
        info = ffprobe_info(video)
    except Exception as exc:
        return fail(f"download/validation: {exc}")
    conn.execute(
        "UPDATE videos SET state = 'downloaded', duration_sec = ?, width = ?, height = ?, "
        "fps = ?, file_path = ?, downloaded_at = ? WHERE video_id = ?",
        (int(info["duration"]), info["width"], info["height"], info["fps"],
         str(video), common.now_iso(), vid),
    )
    conn.commit()
    item = dict(conn.execute("SELECT * FROM videos WHERE video_id = ?", (vid,)).fetchone())
    # ASSERT 2 (before upload): re-check the source against FRESH config —
    # if it was disabled or its authorization record was removed after the
    # download, the item does not go up at all (the file is retained and
    # leaves in the 48h cleanup).
    fresh_channel = common.channel_by_name(common.load_config(), channel["name"]) or channel
    if not common.source_eligible(fresh_channel, item.get("source_name")):
        return _abort_ineligible_source(conn, fresh_channel, item)
    try:
        meta = _approved_metadata(item, channel, meta_yt)
    except Exception as exc:
        return fail(f"metadata: {exc}")
    thumb = common.DOWNLOADS / f"{vid}.jpg"
    try:
        result = uploader.upload(video, thumb if thumb.exists() else None, meta, log=log)
    except Exception as exc:
        return fail(f"upload: {exc}")
    conn.execute(
        "UPDATE videos SET state = 'published', rumble_url = ?, published_at = ?, "
        "fail_reason = NULL WHERE video_id = ?",
        (result["rumble_url"], common.now_iso(), vid),
    )
    conn.commit()
    log(f"[worker] {vid}: PUBLISHED -> {result['rumble_url']}")
    # CLEANUP RULE: confirmed upload => delete the file immediately.
    item = dict(conn.execute("SELECT * FROM videos WHERE video_id = ?", (vid,)).fetchone())
    common.delete_item_files(item, reason="upload-confirmed", log=log)
    conn.execute("UPDATE videos SET file_path = NULL WHERE video_id = ?", (vid,))
    conn.commit()
    return "published"


def _run_channel(conn, channel: dict, cap: int) -> tuple[str | None, bool]:
    """Upload up to `cap` items for one channel. Returns (last_error,
    disk_guard). WARP is connected lazily by the caller via CFG state."""
    done = common.published_today(conn, channel["name"])
    log(f"[worker] {channel['name']}: uploaded today={done}/{cap}")
    last_error = None
    while done < cap:
        item = common.select_next(conn, channel)
        if not item:
            log(f"[worker] {channel['name']}: queue/seed empty")
            break
        if common.free_gb() < common.DISK_MIN_FREE_GB:
            last_error = (
                f"disk guard: {common.free_gb():.1f} GB free "
                f"< {common.DISK_MIN_FREE_GB} GB — downloads skipped"
            )
            log(f"[worker] {last_error}")
            return last_error, True
        if not _ensure_warp():
            return "WARP did not connect — round aborted (pause and report)", False
        outcome = process_item(conn, channel, item)
        if outcome == "published":
            done += 1
        elif outcome == "failed":
            row = conn.execute(
                "SELECT fail_reason FROM videos WHERE video_id = ?",
                (item["video_id"],),
            ).fetchone()
            if row:
                last_error = f"{item['video_id']}: {row[0]}"
            # move on to the next item (this one left the queue)
        elif outcome == "skipped":
            pass  # left the queue; move on
        else:  # 'retry': item stays queued — do not insist this round
            break
    return last_error, False


_WARP_ON = False


def _ensure_warp() -> bool:
    global _WARP_ON
    if _WARP_ON:
        return True
    if not common.warp_connect(CFG, log):
        return False
    _WARP_ON = True
    return True


def run() -> int:
    """Normal round: every enabled channel up to its daily cap. Channels
    with enabled: false are in validation mode and are skipped."""
    global CFG, _WARP_ON
    CFG = common.load_config()
    conn = common.connect_db(CFG)
    log(f"[worker] round {common.now_iso()}")
    common.log_blocked_sources(CFG, log=log)
    purged = common.purge_disabled_sources(conn, CFG, log=log)
    if purged:
        log(f"[worker] disabled-source purge: "
            f"{sum(purged.values())} item(s) removed from the DB")
    removed = common.cleanup_expired(conn, log=log)
    if removed:
        log(f"[worker] 48h cleanup: {removed} file(s) removed")
    last_error = None
    disk_guard = False
    try:
        for channel in CFG.get("channels", []):
            if channel.get("enabled") is False:
                log(f"[worker] {channel['name']}: channel disabled in config (validation mode) — round skipped")
                continue
            cap = int(channel.get("daily_cap") or 0)
            err, guard = _run_channel(conn, channel, cap)
            if err:
                last_error = err
            if guard:
                disk_guard = True
                break
            if err and "WARP" in err:
                break
    finally:
        if _WARP_ON:
            common.warp_disconnect(CFG, log)
            _WARP_ON = False
    status = common.write_status(
        conn, {"last_run": common.now_iso(), "last_error": last_error, "disk_guard": disk_guard}
    )
    log(f"[worker] done: {status}")
    return 0


def upload_next(channel_name: str, count: int = 2) -> int:
    """Validation uploads for ONE channel, even while it is still
    enabled: false. Uploads the next `count` eligible items (the ones
    previewed and approved), confirming each publication. Only after
    these pass does the owner flip the channel to enabled: true."""
    global CFG, _WARP_ON
    CFG = common.load_config()
    channel = common.channel_by_name(CFG, channel_name)
    if not channel:
        log(f"[validate] channel not found in config: {channel_name!r}")
        return 2
    conn = common.connect_db(CFG)
    common.log_blocked_sources(CFG, log=log)
    common.purge_disabled_sources(conn, CFG, log=log)
    # Validation target: `count` uploads in this run, on top of whatever
    # already went up today (cap counting includes them afterwards).
    already = common.published_today(conn, channel_name)
    try:
        err, guard = _run_channel(conn, channel, already + count)
    finally:
        if _WARP_ON:
            common.warp_disconnect(CFG, log)
            _WARP_ON = False
    done = common.published_today(conn, channel_name)
    log(f"[validate] {channel_name}: uploaded today={done} (target {already + count})"
        + (f" | last error: {err}" if err else ""))
    return 0 if done >= already + count else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    count = 2
    if "--count" in args:
        i = args.index("--count")
        count = int(args[i + 1])
        del args[i:i + 2]
    if len(args) >= 2 and args[0] == "--preview":
        sys.exit(preview(args[1], count=count))
    if len(args) >= 2 and args[0] == "--upload-next":
        sys.exit(upload_next(args[1], count=count))
    sys.exit(run())
