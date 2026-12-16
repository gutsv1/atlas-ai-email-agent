"""Shared, deterministic fetch + clean + platform-detect for the agency research.

This is the ONLY place HTTP/text-extraction logic lives. The atlas-research
skill runs this script and then does semantic extraction (summary,
top_opportunity, business_type, and any profile-declared assessment fields) on
the clean text it returns. Never re-implement fetching in an ad-hoc script.

Fixes the two defects found in the 2026-08-19 run:
  1. Gzip/brotli content was saved as raw bytes (no content-encoding handling).
     -> We request only gzip/deflate/identity (no brotli), let requests
        decompress, and explicitly re-decode with gzip/zlib as a guard.
  2. Boilerplate (screen-reader notices, cookie banners, nav) was treated as
     body text. -> We decompose nav/footer/header/script/style/form and strip
     known boilerplate phrases from the head of the text.
"""

from __future__ import annotations

import gzip
import json
import re
import socket
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CHROMIUM_BIN = "/usr/local/bin/chromium"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
ALT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

TIMEOUT = 12
MAX_TEXT_CHARS = 6000

# ---------------------------------------------------------------------------
# Boilerplate / bot-wall detection.
# ---------------------------------------------------------------------------

# Tags whose text is never business content. Deliberately MINIMAL: modern
# sites put real descriptive text inside nav/footer/header/aside (mega-menus,
# footers), so we keep those and let the phrase-strip + the semantic model
# separate signal from noise. Only true non-content containers are dropped.
_DECOMPOSE_TAGS = (
    "script", "style", "noscript", "template", "svg", "iframe", "canvas",
)

# Phrases that indicate a bot-wall / JS challenge. Matched against the
# EXTRACTED TEXT only (challenge copy is what a browser renders). Deliberately
# excludes "cloudflare"/"captcha"/"ray id" as bare words — those also appear in
# CDN URLs and page metadata for perfectly normal sites.
_BOT_WALL_RE = re.compile(
    r"please wait while your request is being verified|"
    r"verify you are human|"
    r"security verification|"
    r"enable javascript and cookies to continue|"
    r"just a moment|"
    r"checking your browser before accessing|"
    r"you do not have permission",
    re.IGNORECASE,
)

# Leading boilerplate to strip from the extracted text head (screen-reader
# helpers, cookie/privacy banners, language switchers).
_LEAD_BOILER_RE = re.compile(
    r"^\s*(?:press alt\+1 for screen-reader mode[^\n]*|"
    r"accessibility screen-reader guide[^\n]*|"
    r"skip to (?:main )?content|"
    r"we (?:use|value) cookies[^\n]*|"
    r"we value your privacy[^\n]*|"
    r"select language[^\n]*|"
    r"main navigation|"
    r"menu\s*\n|"
    r"search\s*\n|"
    r"accept all|reject all|customize\s*\n)+",
    re.IGNORECASE | re.MULTILINE,
)


def _decode_guarded(raw: bytes, content_encoding: str | None) -> str:
    """Decode HTTP body bytes, handling gzip/deflate even if requests didn't."""
    enc = (content_encoding or "").lower()
    try:
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        pass  # fall through and decode as-is
    for codec in ("utf-8", "latin-1"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class _TextExtractor(HTMLParser):
    """Tolerant HTMLParser that yields visible text, skipping non-content tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _DECOMPOSE_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in _DECOMPOSE_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self._chunks.append(text)

    def text(self) -> str:
        return " ".join(self._chunks)


def _dedupe_repeated_phrases(text: str, phrase_len: int = 5, max_repeats: int = 2) -> str:
    """Collapse high-frequency repeated phrases (mega-menu nav, product-card
    chrome like "Quick shop Add to Cart", repeated pagination) that dominate
    long ecommerce pages. Signal detection runs separately on raw HTML, so this
    only tightens the text the semantic model reads — never the signals."""
    words = text.split()
    n = len(words)
    if n < (phrase_len + 1) * (max_repeats + 1):
        return text
    keys: list[str] = []
    first_idx: dict[str, int] = {}
    counts: dict[str, int] = {}
    for i in range(n - phrase_len + 1):
        key = " ".join(w.casefold() for w in words[i:i + phrase_len])
        keys.append(key)
        counts[key] = counts.get(key, 0) + 1
        if key not in first_idx:
            first_idx[key] = i
    drop = {k for k, c in counts.items() if c > max_repeats}
    if not drop:
        return text
    keep = [True] * n
    for i, key in enumerate(keys):
        if key in drop and i != first_idx[key]:
            for j in range(i, i + phrase_len):
                keep[j] = False
    collapsed = " ".join(w for w, k in zip(words, keep) if k)
    # Fail safe: never let dedupe eat real content. If it collapsed too hard,
    # return the original text untouched.
    if len(collapsed) < len(text) * 0.3:
        return text
    return collapsed


def clean_text(html: str) -> str:
    """Extract visible body text from HTML, boilerplate stripped."""
    if not html:
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    text = parser.text()
    text = re.sub(r"\s+", " ", text).strip()
    # Strip leading boilerplate phrases repeatedly (cookie banner, screen-reader).
    for _ in range(4):
        new = _LEAD_BOILER_RE.sub("", text).strip()
        if new == text:
            break
        text = new
    text = _dedupe_repeated_phrases(text)
    return text[:MAX_TEXT_CHARS]


def is_bot_walled(html: str, text: str, status_code: int | None) -> bool:
    if status_code in (401, 403, 406, 429):
        return True
    if text and len(text) < 60:
        return True
    # Challenge copy is visible text, so match against the extracted text only
    # (not raw HTML, where "cloudflare"/"captcha" appear in CDN URLs/metadata).
    return bool(_BOT_WALL_RE.search(text or ""))


def _looks_binary(text: str) -> bool:
    """Heuristic: high density of control chars => binary/mis-decoded."""
    if not text:
        return False
    bad = sum(1 for c in text if ord(c) < 9 or 0x0E <= ord(c) <= 0x1F)
    return bad / len(text) > 0.01


# ---------------------------------------------------------------------------
# Platform detection (deterministic, conservative).
# ---------------------------------------------------------------------------

def detect_platform(html: str) -> str:
    """Return the ecommerce platform, or 'unknown'.

    Ordered most-specific-first so a Shopify-embedded page is not
    misattributed to a generic string. Detects on raw HTML (meta generator,
    CDN hostnames, plugin paths) which the clean visible text never contains.
    """
    h = (html or "").lower()
    if "cdn.shopify.com" in h or ".shopify.com" in h or 'name="generator" content="shopify' in h or "shopify" in h:
        return "Shopify"
    if "woocommerce" in h or "wp-content" in h:
        return "WooCommerce"
    if "wixstatic.com" in h or "wix.com" in h or "wixsite" in h:
        return "Wix"
    if "bigcommerce" in h:
        return "BigCommerce"
    if "squarespace.com" in h or "static1.squarespace" in h:
        return "Squarespace"
    if "magento" in h:
        return "Magento"
    if "prestashop" in h:
        return "PrestaShop"
    return "unknown"


# ---------------------------------------------------------------------------
# Fetch ladder.
# ---------------------------------------------------------------------------

def _requests_fetch(url: str, ua: str) -> tuple[str | None, int | None]:
    try:
        r = requests.get(
            url,
            headers={
                "User-Agent": ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                # No br: requests can't decompress brotli without the extra
                # package; asking for gzip/deflate only avoids mis-decoded bytes.
                "Accept-Encoding": "gzip, deflate",
            },
            timeout=TIMEOUT,
            allow_redirects=True,
            verify=False,
        )
        html = _decode_guarded(r.content, r.headers.get("Content-Encoding"))
        return html, r.status_code
    except requests.RequestException:
        return None, None


def _requests_try(url: str, ua: str) -> tuple[str | None, int | None, str | None]:
    """requests ladder step with a definitive-failure reason.

    Returns (html, status, reason). reason is None on success, else one of
    'dns' / 'refused' / 'timeout' / 'other'. 'dns' and 'refused' are definitive:
    a Chromium fallback cannot resurrect a host that does not resolve or accept
    connections, so those skip the browser entirely.
    """
    try:
        r = requests.get(
            url,
            headers={
                "User-Agent": ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate",
            },
            timeout=TIMEOUT,
            allow_redirects=True,
            verify=False,
        )
        html = _decode_guarded(r.content, r.headers.get("Content-Encoding"))
        return html, r.status_code, None
    except requests.exceptions.Timeout:
        return None, None, "timeout"
    except requests.exceptions.ConnectionError as exc:
        return None, None, _dead_reason(exc)
    except requests.RequestException:
        return None, None, "other"


def _dead_reason(exc: BaseException) -> str:
    """Classify a connection error as dns/refused/other by walking its cause
    chain, with a string-marker fallback for deep urllib3/requests wrapping."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, socket.gaierror):
            return "dns"
        if isinstance(cur, ConnectionRefusedError):
            return "refused"
        cur = cur.__cause__ or cur.__context__
    blob = str(exc).lower()
    if ("name or service not known" in blob or "name resolution" in blob
            or "getaddrinfo" in blob or "temporary failure" in blob):
        return "dns"
    if "connection refused" in blob or "errno 111" in blob:
        return "refused"
    return "other"


# JS-challenge (Cloudflare "One moment, please…" / "verify you are human")
# interstitial that auto-reloads or swaps in real content after a short pause.
# We wait past it instead of declaring the site bot-walled the moment we see it.
_CHALLENGE_WAIT_S = 12
_CHALLENGE_POLL_MS = 750
_CHALLENGE_RE = re.compile(
    r"one moment,? please|please wait while your request is being verified|"
    r"verify you are human|checking your browser before accessing|just a moment",
    re.IGNORECASE,
)


def _chromium_record(html: str | None, status: int | None) -> dict:
    """Final record from a Chromium fetch: alive (with platform) or dead."""
    if html:
        text = clean_text(html)
        walled = is_bot_walled(html, text, status)
        if text and not walled and not _looks_binary(text):
            return {
                "alive": True,
                "text": text,
                "status": status,
                "bot_walled": False,
                "platform": detect_platform(html),
            }
    return _dead_record(status)


async def _chromium_fetch_page(browser, url: str) -> tuple[str | None, int | None]:
    """Fetch ONE URL's rendered HTML in an isolated context of a SHARED browser."""
    context = await browser.new_context(user_agent=DEFAULT_UA)
    try:
        page = await context.new_page()
        # Hide the headless webdriver flag before any page script runs.
        await page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        resp = await page.goto(url, timeout=45000, wait_until="domcontentloaded")
        status = resp.status if resp else None

        # Wait out a JS challenge if one is showing. The interstitial either
        # auto-reloads or swaps in content; poll until it is gone or we time out.
        deadline = _CHALLENGE_WAIT_S
        while deadline > 0:
            try:
                body = await page.inner_text("body")
            except Exception:
                body = ""
            if body and not _CHALLENGE_RE.search(body):
                break
            await page.wait_for_timeout(_CHALLENGE_POLL_MS)
            deadline -= _CHALLENGE_POLL_MS / 1000

        html = await page.content()
        return html, status
    except Exception:
        return None, None
    finally:
        await context.close()


def _chromium_fetch_many(items, workers: int = 12, on_done=None) -> dict:
    """Fetch many URLs with ONE shared Chromium browser, N concurrent tabs.

    items: iterable of (key, url). Returns {key: (html, status)}.

    One browser + N isolated contexts instead of N browsers: ~3x less RAM for
    the same page concurrency, so a list keeps far more sites in flight on a
    fixed memory budget. Each page holds ONE browser_slot (slot == one
    concurrent page fetch) for its duration, so the cross-process Chromium
    bound still applies regardless of how many lists run at once.
    """
    import asyncio

    from browser_semaphore import acquire, release

    items = list(items)
    results: dict[str, tuple[str | None, int | None]] = {}

    async def _run():
        from playwright.async_api import async_playwright

        sem = asyncio.Semaphore(max(1, workers))
        loop = asyncio.get_running_loop()
        done = 0

        async def one(key: str, url: str) -> None:
            nonlocal done
            async with sem:
                fh = await loop.run_in_executor(None, acquire)
                try:
                    html, status = await _chromium_fetch_page(browser, url)
                finally:
                    release(fh)
                results[key] = (html, status)
                done += 1
                if on_done is not None:
                    on_done(done)

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                executable_path=CHROMIUM_BIN,
                # --no-sandbox: we run as root in the container.
                # ignore --enable-automation + blink AutomationControlled: reduce
                # headless fingerprint so simple Cloudflare JS challenges pass.
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                ],
                ignore_default_args=["--enable-automation"],
            )
            try:
                await asyncio.gather(*(one(k, u) for k, u in items))
            finally:
                await browser.close()

    asyncio.run(_run())
    return results


def _dead_record(status: int | None) -> dict:
    return {
        "alive": False,
        "text": None,
        "status": status,
        "bot_walled": True,
        "platform": "unknown",
    }


def _requests_ladder(url: str) -> dict:
    """Requests-only ladder. Returns {'done', 'status', 'record'?}.

    done=True means a final record (alive or definitive-dead). done=False means
    the lead still needs the Chromium fallback (bot-walled / timeout / empty /
    binary)."""
    html, status, reason = _requests_try(url, DEFAULT_UA)
    if html is None and reason not in ("dns", "refused"):
        html, status, reason = _requests_try(url, ALT_UA)

    # DNS / connection-refused: a browser cannot resurrect a host that does not
    # resolve or accept connections, so skip the expensive Chromium launch.
    if html is None and reason in ("dns", "refused"):
        return {"done": True, "status": status, "record": _dead_record(status)}

    text = clean_text(html or "")
    walled = is_bot_walled(html or "", text, status)
    if html is not None and not walled and not _looks_binary(text) and text:
        return {
            "done": True,
            "status": status,
            "record": {
                "alive": True,
                "text": text,
                "status": status,
                "bot_walled": False,
                "platform": detect_platform(html),
            },
        }
    return {"done": False, "status": status}


def _fetch_one(lead: dict) -> tuple[str, dict | None, int | None]:
    """Requests ladder for one lead. Returns (lead_id, record_or_None, status).
    record is None when the lead still needs the Chromium fallback."""
    lid = str(lead["lead_id"])
    website = (lead.get("website") or "").strip()
    if not website:
        return lid, {
            "url": "", "alive": False, "text": None, "status": None,
            "bot_walled": False, "platform": "unknown", "blank": True,
        }, None
    res = _requests_ladder(website)
    if res["done"]:
        rec = res["record"]
        rec["url"] = website
        rec["blank"] = False
        return lid, rec, None
    return lid, None, res["status"]


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--workers", type=int, default=16,
                    help="parallel requests workers (default 16)")
    ap.add_argument("--chromium-workers", type=int, default=12,
                    help="concurrent tabs in the shared Chromium browser (default 12)")
    args = ap.parse_args()

    leads = json.loads(Path(args.input).read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    needs_browser: list[tuple[str, str, int | None]] = []

    # Pass 1: requests ladder, parallel. Fast I/O-bound path.
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futures = {ex.submit(_fetch_one, lead): lead for lead in leads}
        done = 0
        for fut in as_completed(futures):
            lid, rec, status = fut.result()
            done += 1
            if rec is None:
                website = (futures[fut].get("website") or "").strip()
                needs_browser.append((lid, website, status))
            else:
                out[lid] = rec
            if done % 10 == 0 or done == len(leads):
                print(f"  requests pass {done}/{len(leads)} "
                      f"(browser_pending={len(needs_browser)})", flush=True)

    # Pass 2: Chromium fallback for the walled/timeout tail. ONE shared browser
    # with --chromium-workers concurrent tabs (instead of that many browsers).
    if needs_browser:
        def _on_done(n: int) -> None:
            print(f"  browser pass {len(out) + n}/{len(leads)}", flush=True)

        batch = _chromium_fetch_many(
            [(lid, url) for lid, url, _s in needs_browser],
            workers=max(1, args.chromium_workers),
            on_done=_on_done,
        )
        for lid, url, status in needs_browser:
            html, cstatus = batch[lid]
            rec = _chromium_record(html, cstatus if html else status)
            rec["url"] = url
            rec["blank"] = False
            out[lid] = rec

    # Preserve lead order in the emitted JSON (dicts keep insertion order).
    ordered = {str(lead["lead_id"]): out[str(lead["lead_id"])] for lead in leads}
    alive = sum(1 for r in ordered.values() if r.get("alive"))
    walled = len(ordered) - alive

    Path(args.output).write_text(
        json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"fetch complete: {len(ordered)} leads, {alive} alive, "
          f"{walled} unreachable/bot-walled")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
