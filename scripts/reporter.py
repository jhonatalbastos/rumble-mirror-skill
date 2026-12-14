#!/usr/bin/env python3
"""Rumble Mirror — reporter.

Reads the SQLite state (monitor + worker outcomes) and data/status.json
and writes a one-page summary to summary.txt: published with links,
failures with reasons, queue per channel, pending seed catalog, limbo
count, disk and last cleanup. Also writes data/report.json with the
same numbers in machine-readable form (the dashboard refresh reads it).

Note: this reports what the pipeline KNOWS. Rumble earnings are
account-level only — there is no per-channel revenue metric to report.
Enabled sources blocked by the authorization gate (no complete record
in config.yaml) are surfaced explicitly — they are skipped by the
monitor and refused by the worker until the record is completed.
"""
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import common

BASE = common.BASE
OUT = BASE / "summary.txt"
REPORT_JSON = BASE / "data" / "report.json"
CLEANUP_LOG = BASE / "data" / "cleanup.log"


def main() -> int:
    cfg = common.load_config()
    defaults = common.defaults(cfg)
    db_path = BASE / defaults.get("state_db", "data/seen.db")
    status_path = BASE / defaults.get("status_json", "data/status.json")

    status = {}
    if status_path.exists():
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            status = {}

    counts: dict[str, int] = {}
    queue_by_channel: list[tuple[str, int, int]] = []
    published: list[tuple] = []
    problems: list[tuple] = []
    disabled_24h = 0
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        for state, n in conn.execute("SELECT state, COUNT(*) FROM videos GROUP BY state"):
            counts[state] = n
        try:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
            disabled_24h = conn.execute(
                "SELECT COUNT(*) FROM disabled_source_events WHERE ts >= ?", (cutoff,)
            ).fetchone()[0]
        except sqlite3.OperationalError:
            disabled_24h = 0  # table exists after the first common.py connection
        for target, new_n, base_n in conn.execute(
            "SELECT target_channel, "
            "SUM(CASE WHEN state='new' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN state='seen_baseline' THEN 1 ELSE 0 END) "
            "FROM videos GROUP BY target_channel ORDER BY target_channel"
        ):
            queue_by_channel.append((target, new_n or 0, base_n or 0))
        published = conn.execute(
            "SELECT target_channel, title, rumble_url, published_at FROM videos "
            "WHERE state='published' ORDER BY published_at DESC LIMIT 20"
        ).fetchall()
        problems = conn.execute(
            "SELECT target_channel, title, state, fail_reason FROM videos "
            "WHERE state IN ('failed', 'skipped') ORDER BY last_attempt_at DESC LIMIT 15"
        ).fetchall()
        conn.close()

    auth_blocked = common.blocked_sources(cfg)

    usage = shutil.disk_usage(BASE)
    free_gb = usage.free / (1024 ** 3)
    total_gb = usage.total / (1024 ** 3)
    now = common.now_iso()

    lines = [
        "RUMBLE MIRROR — SUMMARY",
        f"Generated: {now} (UTC)",
        "",
        f"Published: total {counts.get('published', 0)}"
        f" | today (status.json): {status.get('published_today', 0)}",
        f"Definitive failures: {counts.get('failed', 0)} | filtered out: {counts.get('skipped', 0)}",
        f"Limbo (downloaded, verification pending): {counts.get('downloaded', 0)}",
        f"Items purged/aborted for disabled/unauthorized sources (last 24h): {disabled_24h}",
        f"Enabled sources BLOCKED by authorization gate: {len(auth_blocked)}",
        f"Last worker round: {status.get('last_run', '(none)')}",
        f"Disk guard tripped: {status.get('disk_guard', False)}",
        f"Disk free: {free_gb:.1f} GB of {total_gb:.1f} GB",
        "",
        "Queue per channel (new waiting | back catalog for seeding):",
    ]
    for target, new_n, base_n in queue_by_channel:
        lines.append(f"  - {target}: {new_n} new | {base_n} baseline")
    lines += ["", "Sources blocked by missing/incomplete authorization "
                  "(enabled but NOT monitored/downloaded/uploaded):"]
    if auth_blocked:
        for b in auth_blocked:
            lines.append(f"  - {b['source']} -> {b['channel']}: {'; '.join(b['problems'])}")
    else:
        lines.append("  (none — every enabled source has a complete record)")
    lines += ["", "Latest published (channel | title | link):"]
    if published:
        for target, title, url, when in published:
            lines.append(f"  - [{when}] {target} | {title} | {url}")
    else:
        lines.append("  (none yet)")
    lines += ["", "Recent failures and discards (channel | title | state | reason):"]
    if problems:
        for target, title, state, reason in problems:
            lines.append(f"  - {target} | {title} | {state} | {reason}")
    else:
        lines.append("  (none)")
    if CLEANUP_LOG.exists():
        tail = CLEANUP_LOG.read_text(encoding="utf-8").strip().splitlines()[-5:]
        lines += ["", "Latest file cleanups (rule: delete after confirmed upload / 48h):"]
        lines += [f"  {t}" for t in tail]
    if status.get("last_error"):
        lines += ["", f"Last recorded error: {status['last_error']}"]
    lines.append("")
    OUT.write_text("\n".join(lines), encoding="utf-8")

    report = {
        "generated_at": now,
        "counts_by_state": counts,
        "published_today": status.get("published_today", 0),
        "limbo_downloaded": counts.get("downloaded", 0),
        "disabled_source_events_24h": disabled_24h,
        "authorization_blocked": auth_blocked,
        "last_worker_run": status.get("last_run"),
        "disk_guard": status.get("disk_guard", False),
        "disk_free_gb": round(free_gb, 1),
        "queue_by_channel": [
            {"channel": t, "new": n, "baseline": b} for t, n, b in queue_by_channel
        ],
        "latest_published": [
            {"channel": t, "title": ti, "url": u, "published_at": w}
            for t, ti, u, w in published
        ],
        "recent_problems": [
            {"channel": t, "title": ti, "state": s, "reason": r}
            for t, ti, s, r in problems
        ],
        "last_error": status.get("last_error"),
    }
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"[reporter] summary written to {OUT} and {REPORT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
