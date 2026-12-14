#!/usr/bin/env python3
"""Rumble Mirror — uploader (Playwright, persistent browser profile).

Uploads ONE video through rumble.com/upload.php using the logged-in
session stored in <install>/profile (one-time login done by the account
owner; credentials never pass through chat or code).

Hard-won rules encoded here — do not regress them:

1. HEADED by default. Headless Chromium does not reliably resolve the
   Cloudflare Turnstile challenge on upload.php; the same Chromium headed
   under a virtual display (Xvfb) loads the form directly. Run rounds as
   `xvfb-run -a python3 worker.py`. Set RUMBLE_HEADED=0 only to debug.
2. Category by stable data-value, never by label. The upload page opens
   in the session's locale, so labels are localized ("Health & Science"
   may render in another language) while data-value never changes.
   "Finance" (plain) and "Education" do NOT exist as Rumble categories.
3. Clear floating overlays before every submit click. Rumble's support
   widget (Groove) parks an iframe over the submit buttons and intercepts
   all pointer events; the upload then dies at the last click with the
   file already 100% sent. _clear_overlays() + JS-click fallback fix it.
4. Confirmation is the content manager, not the upload page. After
   submitting, the page stays on upload.php and never exposes the video
   URL. Poll rumble.com/account/content for the exact submitted title,
   then verify the public page by its og:title (or URL slug) — never by
   the title stored in the database, because sources retitle videos.
5. "Private video" on the public page is a transient processing state
   (observed up to ~70 minutes), not a visibility problem. Never
   re-upload and never flip visibility because of it; reconcile later.
   If the manager confirmed but the public page is still processing, the
   raised error carries the URL so the daily cap counts the upload and
   the item stays in limbo for reconciliation instead of duplicating.
6. No confirmation = failure with the exact reason. Never claim
   publication without content-manager or public-page evidence.

Optional Plan B for Cloudflare challenges: a local FlareSolverr instance
(env FLARESOLVERR_URL, e.g. http://127.0.0.1:8191/v1) can supply fresh
cf_clearance. Clearance is bound to egress IP + user-agent and expires;
it only helps in the same session/egress. Headed mode is Plan A.

Usage:
  python uploader.py --inspect   # read-only: locate form fields/channels
  (the worker imports upload() directly)
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
if BASE.name == "scripts":
    BASE = BASE.parent
PROFILE = BASE / "profile"
UPLOAD_URL = "https://rumble.com/upload.php"
CONTENT_URL = "https://rumble.com/account/content"
FLARESOLVERR = os.environ.get("FLARESOLVERR_URL", "").strip()
# Headed is the proven route (see rule 1 above).
HEADED = os.environ.get("RUMBLE_HEADED", "1") != "0"

DEFAULT_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)
CHALLENGE_RE = re.compile(r"just a moment|performing security verification", re.I)
PRIVATE_RE = re.compile(r"private video|video is (still )?processing|processing\.\.\.", re.I)

# Design/preview labels -> Rumble's real category labels. "Finance"
# (plain) and "Education" do not exist as primary categories on Rumble;
# the closest real buckets are "Finance & Crypto" and "Health & Science".
CATEGORY_LABEL_MAP = {
    "Finance": "Finance & Crypto",
    "Education": "Health & Science",
    "News": "News",
    "Entertainment": "Entertainment",
}

# Stable primary-category values (the form's data-value). Labels are
# localized and change with the session language; data-value does not.
# Full observed map: Viral 1, Cooking 2, Sports 3, Gaming 4, News 5,
# Health & Science 6, Technology 7, Automotive 9, HowTo 10, Travel 11,
# Music 12, Vlogs 13, Podcasts 14, Entertainment 15, Finance & Crypto 16.
CATEGORY_VALUE_MAP = {
    "Finance": "16",        # Finance & Crypto
    "Education": "6",       # Health & Science
    "News": "5",            # News
    "Entertainment": "15",  # Entertainment
}


class UploadError(Exception):
    pass


# ------------------------------------------------- FlareSolverr (optional)
def flaresolverr_get(url: str, timeout_s: int = 90) -> dict:
    if not FLARESOLVERR:
        raise RuntimeError("FlareSolverr not configured (FLARESOLVERR_URL unset)")
    payload = json.dumps(
        {"cmd": "request.get", "url": url, "maxTimeout": timeout_s * 1000}
    ).encode()
    req = urllib.request.Request(
        FLARESOLVERR, data=payload, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout_s + 30) as resp:
        return json.loads(resp.read().decode())


def is_challenge(page) -> bool:
    try:
        title = page.title() or ""
        if CHALLENGE_RE.search(title):
            return True
        body = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 600)")
        return bool(CHALLENGE_RE.search(body or ""))
    except Exception:
        return False


def _inject_clearance(ctx, page, url: str, log=print) -> bool:
    """Fetch fresh cf_clearance from FlareSolverr for `url` and inject it."""
    if not FLARESOLVERR:
        return False
    try:
        sol = flaresolverr_get(url)
    except Exception as exc:
        log(f"[uploader] FlareSolverr failed for {url}: {exc!r}")
        return False
    cookies = [
        {"name": c["name"], "value": c["value"], "domain": ".rumble.com", "path": "/"}
        for c in sol.get("solution", {}).get("cookies", [])
        if c.get("name") == "cf_clearance"
    ]
    if not cookies:
        log("[uploader] FlareSolverr returned no cf_clearance")
        return False
    ctx.add_cookies(cookies)
    return True


def open_upload_page(ctx, page, log=print):
    """Open upload.php. Headed mode normally loads the form directly; if
    Cloudflare challenges anyway, try fresh FlareSolverr clearance
    (same egress + consistent UA), max 3 attempts with backoff."""
    page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3000)
    if not is_challenge(page):
        return page
    for attempt, backoff in enumerate((0, 30, 60), start=1):
        if backoff:
            log(f"[uploader] Cloudflare challenge: waiting {backoff}s (attempt {attempt}/3)")
            time.sleep(backoff)
        log(f"[uploader] fetching clearance via FlareSolverr (attempt {attempt}/3)")
        if not _inject_clearance(ctx, page, UPLOAD_URL, log=log):
            continue
        page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        if not is_challenge(page):
            log("[uploader] clearance accepted; form accessible")
            return page
    raise UploadError(
        "Cloudflare challenge not resolved on upload.php "
        "(headed mode is Plan A — check Xvfb; FlareSolverr is Plan B)"
    )


def channel_value(rumble_channel_url: str) -> str:
    m = re.search(r"c-(\d+)", rumble_channel_url or "")
    return m.group(1) if m else ""


def _launch(p):
    return p.chromium.launch_persistent_context(
        str(PROFILE), headless=not HEADED, user_agent=DEFAULT_UA,
        args=["--disable-blink-features=AutomationControlled"],
    )


# ------------------------------------------------------------ inspect (dry)
def inspect_form(log=print) -> dict:
    """Read-only: confirm the form fields are locatable and every channel
    in config.yaml appears as a selectable radio."""
    import yaml

    cfg = yaml.safe_load((BASE / "config.yaml").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        ctx = _launch(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        open_upload_page(ctx, page, log=log)
        checks = {
            "file_input (#Filedata)": page.locator("#Filedata").count() > 0,
            "title (#title)": page.locator("#title").count() > 0,
            "description (#description)": page.locator("#description").count() > 0,
            "tags (#tags)": page.locator("#tags").count() > 0,
            "category (primary-category)": page.locator("input[name=primary-category]").count() > 0,
            "thumbnail (#customThumb)": page.locator("#customThumb").count() > 0,
            "submit (#submitForm)": page.locator("#submitForm").count() > 0,
        }
        channels = {}
        for ch in cfg.get("channels", []):
            val = channel_value(ch.get("rumble_channel", ""))
            found = (
                page.locator(f"input[name=channelId][value='{val}']").count() > 0
                if val else False
            )
            channels[ch["name"]] = {"radio_value": val, "found": found}
        result = {
            "url": page.url,
            "title": page.title(),
            "fields": checks,
            "channels": channels,
            "all_fields_ok": all(checks.values()),
            "all_channels_ok": all(c["found"] for c in channels.values()),
        }
        ctx.close()
    return result


# ------------------------------------------------------------------ upload
def _wait_upload_complete(page, timeout_s: int = 1800, log=print) -> None:
    """Wait for the form's chunked file upload to reach 100%.

    "No % text + button enabled" is ALSO the state before the first
    progress event — treating it as done submits step 1 with no file
    registered ("Please select or drag a video"). So: (a) require an
    ACTIVITY SIGNAL (some % or the hidden video[] slot filled) within
    90s, else a named error; (b) finish only at 100% (or video[] filled
    after activity was seen)."""
    deadline = time.time() + timeout_s
    activity_deadline = time.time() + 90
    seen_activity = False
    last = ""
    while time.time() < deadline:
        state = page.evaluate(
            r"""() => {
              const txt = (document.body.innerText || '');
              const m = txt.match(/(\d{1,3})%/g);
              const btn = document.querySelector('#submitForm');
              const vid = document.querySelector('input[id="video[]"]');
              const fi = document.querySelector('#Filedata');
              return {pct: m ? m[m.length - 1] : '', disabled: btn ? !!btn.disabled : null,
                      hasForm2: !!document.querySelector('#submitForm2'),
                      video_slot: vid ? (vid.value || '') : '',
                      files: fi && fi.files ? fi.files.length : 0};
            }"""
        )
        sig = f"{state['pct']}|{state['disabled']}|{state['video_slot']}"
        if sig != last:
            log(f"[uploader] progress: {state}")
            last = sig
        if state["pct"] or state["video_slot"]:
            seen_activity = True
        if state["pct"] == "100%" or (seen_activity and state["video_slot"]):
            log(f"[uploader] file upload complete (pct={state['pct']!r}, "
                f"video_slot={'filled' if state['video_slot'] else 'empty'})")
            return
        if not seen_activity and time.time() > activity_deadline:
            raise UploadError(
                f"file upload never started: no progress signal in 90s "
                f"after attaching (last state: {state})"
            )
        time.sleep(5)
    raise UploadError(f"timeout of {timeout_s}s waiting for the file upload to finish")


def _set_category(page, category: str, log=print) -> None:
    """Select the category in Rumble's select-search widget and CONFIRM
    in-page: the hidden #category_primary must take the clicked option's
    data-value (!= '0'). No confirmation = UploadError — never submit
    with a doubtful category."""
    if not category:
        return
    label = CATEGORY_LABEL_MAP.get(category, category)
    box = page.locator("input[name=primary-category]")
    box.click()
    page.wait_for_timeout(600)
    container = page.locator(
        ".select-container", has=page.locator("input[name=primary-category]")
    )
    # Select by data-value (stable across locales). Fallback: English
    # label, only if the value is not in the map.
    value = CATEGORY_VALUE_MAP.get(category)
    opt = (container.locator(f'.select-option[data-value="{value}"]')
           if value else container.locator("xpath=/.//*[false()]"))
    if opt.count() == 0:
        opt = container.locator(f'.select-option[data-label="{label}"]')
    if opt.count() == 0:
        raise UploadError(
            f"category '{category}': Rumble label '{label}'"
            f" (data-value={value}) not in the option list"
        )
    expected = opt.first.get_attribute("data-value")
    try:
        opt.first.click(timeout=5000)
    except Exception:
        # filtered/hidden options: type the label to filter, click again
        box.press_sequentially(label, delay=40)
        page.wait_for_timeout(900)
        opt.first.click(timeout=5000)
    deadline = time.time() + 15
    hidden = ""
    input_val = ""
    while time.time() < deadline:
        st = page.evaluate(
            """() => { const h = document.querySelector('#category_primary');
              const i = document.querySelector('input[name=primary-category]');
              return {hidden: h ? h.value : '', input: i ? i.value : ''}; }"""
        )
        hidden, input_val = st["hidden"], st["input"]
        if hidden and hidden != "0":
            break
        page.wait_for_timeout(500)
    log(f"[uploader] category '{category}' -> Rumble label '{label}' "
        f"(data-value={expected}): hidden={hidden!r} input={input_val!r}")
    if not hidden or hidden == "0" or (expected and hidden != expected):
        raise UploadError(
            f"category '{label}' not confirmed in the form "
            f"(hidden={hidden!r}, expected data-value={expected!r})"
        )


def _select_channel(page, value: str, log=print) -> None:
    ok = page.evaluate(
        """(val) => {
          const r = document.querySelector(`input[name=channelId][value="${val}"]`);
          if (!r) return false;
          r.checked = true;
          r.dispatchEvent(new Event('change', {bubbles: true}));
          r.dispatchEvent(new Event('click', {bubbles: true}));
          const lbl = document.querySelector(`label[for="${r.id}"]`);
          if (lbl) lbl.click();
          return document.querySelector(`input[name=channelId][value="${val}"]`).checked;
        }""",
        value,
    )
    log(f"[uploader] channel (radio value={value}) selected: {ok}")
    if not ok:
        raise UploadError(f"channel radio value={value} not found/not checked")


# ------------------------------------------------------- submit steps 1 & 2
def _form_state(page) -> dict:
    return page.evaluate(
        r"""() => {
          const vis = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
          const g = (s) => document.querySelector(s);
          const errs = Array.from(document.querySelectorAll('.error'))
            .filter(e => vis(e) && (e.innerText || '').trim())
            .map(e => (e.innerText || '').trim().slice(0, 140));
          return {
            url: location.href,
            step1_present: !!g('#submitForm'),
            step2_visible: vis(g('#submitForm2')),
            crights_present: !!g('#crights'),
            cterms_present: !!g('#cterms'),
            rights_val: g('#rights') ? g('#rights').value : null,
            terms_val: g('#terms') ? g('#terms').value : null,
            errors: errs,
          };
        }"""
    )


def _clear_overlays(page, log=print) -> None:
    """Remove floating third-party widgets (Groove support) that cover the
    upload form's buttons and intercept clicks. Removing the widget
    before each submit click fixes it without touching the form."""
    try:
        removed = page.evaluate(
            """() => {
              let n = 0;
              document.querySelectorAll(
                '#groove-container, [id*="groove" i], iframe[src*="groovehq"], iframe[title*="support platform"]'
              ).forEach(el => { el.remove(); n++; });
              return n;
            }"""
        )
        if removed:
            log(f"[uploader] overlays removed before click: {removed}")
    except Exception as e:
        log(f"[uploader] warning: could not clear overlays: {e}")


def _click_submit(page, selector, log=print) -> None:
    """Click a submit button, clearing overlays first; if the normal
    click is still intercepted, click via JS (DOM click is immune to
    overlays — no hit-test at the button's coordinates), then forced."""
    _clear_overlays(page, log)
    try:
        page.click(selector, timeout=10000)
        return
    except Exception:
        log(f"[uploader] normal click on {selector} failed; trying JS click")
    try:
        clicked = page.evaluate(
            "(sel) => { const el = document.querySelector(sel); "
            "if (!el) return false; el.click(); return true; }",
            selector,
        )
        if clicked:
            return
        log(f"[uploader] JS click on {selector}: element not found; trying force")
    except Exception as e:
        log(f"[uploader] JS click on {selector} failed ({e}); trying force")
    _clear_overlays(page, log)
    page.click(selector, force=True, timeout=10000)


def _submit_step1(page, log=print) -> None:
    """Click #submitForm and WAIT (polling with log) for the step-2 form
    to become visible — no fixed sleep, no single check. A fixed wait +
    one visibility check once skipped the whole step silently when
    step 2 was not yet visible. Form validation errors are the exact
    failure reason."""
    log("[uploader] sub-step 1.1: clicking #submitForm (Upload)")
    _click_submit(page, "#submitForm", log)
    deadline = time.time() + 180
    last_sig = ""
    last_state = None
    while time.time() < deadline:
        page.wait_for_timeout(2500)
        st = _form_state(page)
        last_state = st
        sig = json.dumps(st, sort_keys=True)
        if sig != last_sig:
            log(f"[uploader] sub-step 1.2: post-click state: {st}")
            last_sig = sig
        if st["errors"]:
            raise UploadError(f"form rejected step 1: {st['errors']}")
        if st["step2_visible"]:
            log("[uploader] sub-step 1.3: step-2 form visible — advancing")
            return
    raise UploadError(
        f"step 2 did not appear within 180s of the step-1 click "
        f"(last state: {last_state})"
    )


def _submit_step2(page, log=print) -> None:
    """Check the rights/terms boxes ONE BY ONE (verifying `checked` after
    each strategy) and click #submitForm2, verifying the transition away
    from the form. Every sub-step is logged: a future failure names the
    exact sub-step.

    License note: this confirms rights/terms for the "Rumble Player"
    option (60% of net player ad revenue, all rights retained). The
    worker's authorization gate has already established the rights
    basis for this source before upload. Never select Video Management
    / syndication options."""
    for cid in ("#crights", "#cterms"):
        loc = page.locator(cid)
        if loc.count() == 0:
            raise UploadError(f"step 2: checkbox {cid} not found in the form")
        checked = page.evaluate(
            "(sel) => { const el = document.querySelector(sel); return el ? !!el.checked : null; }",
            cid,
        )
        strategy = None
        if not checked:
            # strategy 1: REAL click on the label (what a user does; the
            # input is usually visually hidden behind a custom label)
            hit_label = page.evaluate(
                """(sel) => { const el = document.querySelector(sel);
                  if (!el || !el.id) return false;
                  const lbl = document.querySelector(`label[for="${el.id}"]`);
                  if (lbl) { lbl.click(); return true; } return false; }""",
                cid,
            )
            if hit_label:
                page.wait_for_timeout(400)
                checked = page.evaluate(
                    "(sel) => { const el = document.querySelector(sel); return el ? !!el.checked : null; }",
                    cid,
                )
                strategy = "label-click" if checked else None
        if not checked:
            # strategy 2: Playwright check() on the input itself
            try:
                loc.first.check(timeout=5000)
                strategy = "playwright-check"
            except Exception:
                pass
            checked = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); return el ? !!el.checked : null; }",
                cid,
            )
            if not checked:
                strategy = None
        if not checked:
            # strategy 3: JS directly — checked=true + change/input, with
            # NO click afterwards (a later click on label/input would
            # UNCHECK the box)
            page.evaluate(
                """(sel) => { const el = document.querySelector(sel);
                  if (el) { el.checked = true;
                    ['change', 'input'].forEach(t => el.dispatchEvent(new Event(t, {bubbles: true}))); } }""",
                cid,
            )
            page.wait_for_timeout(300)
            checked = page.evaluate(
                "(sel) => { const el = document.querySelector(sel); return el ? !!el.checked : null; }",
                cid,
            )
            strategy = "js-checked" if checked else None
        st = _form_state(page)
        log(f"[uploader] sub-step 2.1: {cid} checked={checked} via={strategy} "
            f"(hidden rights={st['rights_val']!r} terms={st['terms_val']!r})")
        if not checked:
            raise UploadError(f"step 2: checkbox {cid} would not stay checked")
    log("[uploader] sub-step 2.2: clicking #submitForm2 (Submit)")
    _click_submit(page, "#submitForm2", log)
    deadline = time.time() + 120
    last_sig = ""
    last_state = None
    success_re = re.compile(
        r"video (was )?uploaded|upload complete|successfully|is (now )?processing|"
        r"your video has been|video published", re.I)
    while time.time() < deadline:
        page.wait_for_timeout(2500)
        st = _form_state(page)
        last_state = st
        sig = json.dumps(st, sort_keys=True)
        if sig != last_sig:
            log(f"[uploader] sub-step 2.3: post-submit2 state: {st}")
            last_sig = sig
        if st["errors"]:
            raise UploadError(f"form rejected step 2: {st['errors']}")
        body = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 4000)")
        if (not st["step2_visible"]) or ("upload.php" not in st["url"]) or success_re.search(body or ""):
            log("[uploader] sub-step 2.4: post-step-2 transition observed "
                f"(url={st['url']}, step2_visible={st['step2_visible']})")
            return
    raise UploadError(
        f"step 2 submitted with no transition observed in 120s (last state: {last_state})"
    )


# ------------------------------------------- confirmation (content manager)
def _manager_find(page, title: str):
    return page.evaluate(
        """(title) => {
          const a = Array.from(document.querySelectorAll('h2.video-title a'))
            .find(x => (x.innerText || '').trim() === title);
          return a ? a.href : null;
        }""",
        title,
    )


def confirm_via_manager(ctx, title: str, timeout_s: int = 600, log=print) -> str:
    """HARD confirmation: find the video by its EXACT submitted title in
    the account content manager, polling with a bound (listing can lag
    while processing). Returns the canonical video URL (no .html).
    No listing within the bound = UploadError with the exact reason."""
    page = ctx.new_page()
    try:
        deadline = time.time() + timeout_s
        attempt = 0
        while time.time() < deadline:
            attempt += 1
            href = None
            try:
                page.goto(CONTENT_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(3500)
                if is_challenge(page):
                    log("[uploader] confirmation: manager challenged; injecting clearance")
                    if _inject_clearance(ctx, page, CONTENT_URL, log=log):
                        page.goto(CONTENT_URL, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(3500)
                href = _manager_find(page, title)
            except Exception as exc:
                log(f"[uploader] confirmation: attempt {attempt} errored: {exc!r}")
            if href:
                url = href[:-5] if href.endswith(".html") else href
                log(f"[uploader] manager confirmation: '{title}' -> {url} "
                    f"(attempt {attempt})")
                return url
            log(f"[uploader] confirmation: attempt {attempt} — "
                f"'{title[:50]}' not listed yet; waiting 20s")
            time.sleep(20)
        raise UploadError(
            f"confirmation failed: '{title}' did not appear in the content "
            f"manager within {timeout_s}s"
        )
    finally:
        try:
            page.close()
        except Exception:
            pass


def _og_title(html: str) -> str:
    m = re.search(
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']*)["\']', html, re.I)
    if not m:
        m = re.search(
            r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+property=["\']og:title["\']', html, re.I)
    return m.group(1) if m else ""


def _slug_words(url: str) -> str:
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    slug = re.sub(r"^v[0-9A-Za-z]+-", "", slug)
    return slug.replace("-", " ").lower()


def _verify_video(url: str, expected_title: str, log=print,
                  channel_name: str | None = None, attempts: int = 8) -> bool:
    """Confirm the public video page opens with the expected title (and
    destination channel name, when given). Verification reads the page's
    og:title — or the URL slug as fallback — NEVER the title stored in
    the database (sources retitle their videos after the fact).

    Polling: a freshly published video is still processing and the
    public page may be incomplete ("Private video" is a transient
    processing state, up to ~70 minutes) on the first reads, so this
    retries `attempts` times at 30s intervals before declaring failure.
    A challenged page is retried via FlareSolverr when configured."""
    def _check(html: str) -> bool:
        og = _og_title(html)
        title_ok = (
            expected_title[:40].lower() in og.lower()
            or expected_title[:40].lower() in html.lower()
            or _slug_words(url)[:30] in expected_title.lower()
        )
        if not title_ok:
            return False
        if channel_name and channel_name.lower() not in html.lower():
            log(f"[uploader] verification: title ok, but channel '{channel_name}' "
                f"not on the page yet")
            return False
        return True

    def _once() -> bool:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                html = resp.read().decode("utf-8", "ignore")
            if _check(html):
                return True
            if PRIVATE_RE.search(html):
                log("[uploader] verification: page shows processing/private "
                    "(transient) — will keep polling, never re-upload")
                return False
            if CHALLENGE_RE.search(html):
                raise RuntimeError("page challenged")
            return False
        except Exception as exc:
            log(f"[uploader] direct verification failed ({exc!r}); trying FlareSolverr")
            try:
                sol = flaresolverr_get(url)
                html = sol.get("solution", {}).get("response", "")
                return _check(html)
            except Exception as exc2:
                log(f"[uploader] FlareSolverr verification failed: {exc2!r}")
                return False

    for i in range(1, attempts + 1):
        if _once():
            if i > 1:
                log(f"[uploader] verification OK on attempt {i} (page was still processing)")
            return True
        if i < attempts:
            log(f"[uploader] verification: attempt {i}/{attempts} not confirming yet; waiting 30s")
            time.sleep(30)
    return False


def upload(video_path: Path, thumb_path: Path | None, meta: dict, log=print) -> dict:
    """Run the full upload. Returns {'rumble_url': ...} on CONFIRMED
    success (content manager + public page); raises UploadError with the
    exact reason on failure. If the manager confirmed but the public
    page is still processing, the error message carries the URL so the
    caller records it (cap counting + limbo reconciliation) instead of
    ever re-uploading a duplicate."""
    value = channel_value(meta.get("rumble_channel_url", ""))
    if not value:
        raise UploadError("config has no numeric Rumble channel id for the destination")
    rumble_url = None
    with sync_playwright() as p:
        ctx = _launch(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            open_upload_page(ctx, page, log=log)
            if "login" in page.url or "auth.rumble.com" in page.url:
                raise UploadError(
                    f"session not authenticated (redirected to {page.url}) — "
                    f"the owner must log in again; pause and report"
                )
            page.set_input_files("#Filedata", str(video_path))
            log(f"[uploader] file attached: {video_path.name}")
            page.fill("#title", meta["title"])
            page.fill("#description", meta["description"])
            page.fill("#tags", ", ".join(meta["tags"]))
            _set_category(page, meta.get("category", ""), log=log)
            _select_channel(page, value, log=log)
            if thumb_path and Path(thumb_path).exists():
                page.set_input_files("#customThumb", str(thumb_path))
                log("[uploader] thumbnail attached")
            _wait_upload_complete(page, log=log)
            _submit_step1(page, log=log)
            _submit_step2(page, log=log)
            rumble_url = confirm_via_manager(ctx, meta["title"], log=log)
            log(f"[uploader] URL confirmed by the manager: {rumble_url}")
        finally:
            ctx.close()
    if not _verify_video(rumble_url, meta["title"], log=log,
                         channel_name=meta.get("channel_name")):
        raise UploadError(
            f"verification pending: {rumble_url} confirmed by the content "
            f"manager but the public page did not open with the expected "
            f"title/channel yet (processing can take ~70 min) — reconcile "
            f"later, do NOT re-upload"
        )
    log("[uploader] verification OK: video live with the expected title and channel")
    return {"rumble_url": rumble_url}


if __name__ == "__main__":
    if "--inspect" in sys.argv:
        print(json.dumps(inspect_form(), indent=1, ensure_ascii=False))
        sys.exit(0)
    print("usage: uploader.py --inspect  (uploads are driven by worker.py)")
    sys.exit(2)
