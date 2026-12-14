#!/usr/bin/env python3
"""Rumble Mirror — session check (read-only).

Opens the persistent browser profile and reports the Rumble session
cookie's (u_s) expiry WITHOUT printing its value. The session lasts
roughly 30 days; when it expires, uploads pause and the account owner
must log in again (password via secure entry, never in chat). Run this
in the weekly supervision and warn the owner before expiry.

Exit codes: 0 = session present and valid for > 7 days;
1 = missing/expired/expiring within 7 days; 2 = could not check.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
if BASE.name == "scripts":
    BASE = BASE.parent
PROFILE = BASE / "profile"


def main() -> int:
    if not PROFILE.exists():
        print("[session] no browser profile yet — owner login has not happened")
        return 1
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[session] playwright not installed — cannot check")
        return 2
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                str(PROFILE), headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            cookies = ctx.cookies("https://rumble.com")
            ctx.close()
    except Exception as exc:
        print(f"[session] could not open profile: {exc!r}")
        return 2
    session = next((c for c in cookies if c.get("name") == "u_s"), None)
    if not session:
        print("[session] no u_s cookie — not logged in; owner login required")
        return 1
    expires = session.get("expires", -1)
    if not expires or expires < 0:
        print("[session] u_s present but session-scoped (no expiry) — verify manually")
        return 1
    expiry = datetime.fromtimestamp(expires, tz=timezone.utc)
    days = (expiry - datetime.now(timezone.utc)).days
    print(f"[session] u_s valid until {expiry.date().isoformat()} ({days} day(s) left)")
    if days <= 7:
        print("[session] WARNING: renew soon — owner login required before expiry")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
