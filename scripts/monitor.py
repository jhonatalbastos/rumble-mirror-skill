#!/usr/bin/env python3
"""Rumble Mirror — source monitor.

Reads the public RSS feed of every ELIGIBLE source in config.yaml
(enabled AND with a complete authorization record — see the gate in
common.py), records unseen videos in SQLite and prints a summary.
Downloads NOTHING. An enabled source without a complete authorization
record is BLOCKED: its feed is not even read, and the log says why.

First-round rule per source: everything already in the feed is recorded
as state='seen_baseline', so the back catalog does not flood the queue.
Evergreen channels later seed from that baseline one video per day;
news channels ignore it and publish fresh releases only. On later
rounds, a new video enters as state='new' (the worker's queue).
"""
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import common

BASE = common.BASE
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def fetch_feed(url: str, user_agent: str) -> list[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    root = ET.fromstring(raw)
    items = []
    for entry in root.findall("atom:entry", NS):
        vid_el = entry.find("yt:videoId", NS)
        if vid_el is None or not vid_el.text:
            continue
        title_el = entry.find("atom:title", NS)
        pub_el = entry.find("atom:published", NS)
        link_el = entry.find("atom:link[@rel='alternate']", NS)
        items.append(
            {
                "video_id": vid_el.text.strip(),
                "title": (title_el.text or "").strip() if title_el is not None else "",
                "published": (pub_el.text or "").strip() if pub_el is not None else "",
                "url": link_el.get("href") if link_el is not None else
                       f"https://www.youtube.com/watch?v={vid_el.text.strip()}",
            }
        )
    return items


def main() -> int:
    cfg = common.load_config()
    defaults = common.defaults(cfg)
    feed_tpl = defaults.get(
        "feed_url_template",
        "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}",
    )
    ua = defaults.get("user_agent", "rumble-mirror-monitor/1.0")

    conn = common.connect_db(cfg)
    now = common.now_iso()
    total_new = 0
    print(f"[monitor] round {now}")
    for channel in cfg.get("channels", []):
        target = channel.get("name", "?")
        for src in channel.get("sources", []):
            if not src.get("enabled"):
                continue
            name = src.get("name", "?")
            problems = common.authorization_problems(src)
            if problems:
                print(f"  - {name} -> {target}: BLOCKED by authorization gate "
                      f"({'; '.join(problems)}) — feed not read, nothing queued")
                continue
            yt_id = (src.get("youtube_channel_id") or "").strip()
            if not yt_id:
                print(f"  - {name} -> {target}: SKIPPED (no youtube_channel_id)")
                continue
            try:
                items = fetch_feed(feed_tpl.format(channel_id=yt_id), ua)
            except Exception as exc:  # network/parse error: report and move on
                print(f"  - {name} -> {target}: FEED ERROR: {exc!r}")
                continue
            seen_count = conn.execute(
                "SELECT COUNT(*) FROM videos WHERE source_yt_id = ?", (yt_id,)
            ).fetchone()[0]
            baseline = seen_count == 0
            inserted = 0
            for it in items:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO videos "
                    "(video_id, source_name, source_yt_id, target_channel, title, "
                    " published, url, state, first_seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        it["video_id"], name, yt_id, target, it["title"],
                        it["published"], it["url"],
                        "seen_baseline" if baseline else "new", now,
                    ),
                )
                inserted += cur.rowcount
            conn.commit()
            newest = items[0]["title"] if items else "(empty feed)"
            mode = "BASELINE" if baseline else "incremental"
            print(
                f"  - {name} -> {target}: feed={len(items)} new={inserted} "
                f"({mode}) | newest: {newest}"
            )
            total_new += inserted if not baseline else 0
    print(f"[monitor] done: {total_new} new video(s) queued this round")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
