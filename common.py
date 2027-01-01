"""Shared helpers for SportsHub (standard library only)."""
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones

UTC = timezone.utc
FETCH_POOL = ThreadPoolExecutor(max_workers=8)


class DataError(Exception):
    """A public data feed could not be loaded."""


class ToolError(Exception):
    """The user typed something we can't use; the message is shown to them."""


def esc(value):
    return html.escape(str(value), quote=False)


def split_message(text, limit=4000):
    """Split long text into Telegram-sized parts, preferring line breaks."""
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    parts.append(text)
    return parts


_CACHE = {}
_CACHE_LOCK = threading.Lock()


def cached(url, params=None, ttl=60, kind="json"):
    """GET a URL, remembering the answer for `ttl` seconds. kind is "json" or "raw" (bytes)."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(url)
    if hit and hit[0] > now:
        return hit[1]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SportsHub bot)"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()
        value = body if kind == "raw" else json.loads(body.decode("utf-8"))
    except Exception as e:
        raise DataError("fetch failed: %s" % e)
    with _CACHE_LOCK:
        if len(_CACHE) > 500:
            _CACHE.clear()
        _CACHE[url] = (now + ttl, value)
    return value


_OFFSET = re.compile(r"^(?:utc|gmt)?\s*([+-])\s*(\d{1,2})(?::?([0-5]\d))?$")


def parse_tz(text):
    """Turn "Lagos", "Europe/London", "+1" or "UTC+5:30" into (tzinfo, label)."""
    raw = (text or "").strip()[:60]
    low = raw.lower()
    if low in ("utc", "gmt"):
        return UTC, "UTC"
    m = _OFFSET.match(low)
    if m:
        sign, hours, minutes = m.group(1), int(m.group(2)), int(m.group(3) or 0)
        delta = timedelta(hours=hours, minutes=minutes)
        if delta <= timedelta(hours=14):
            label = "UTC%s%d" % (sign, hours) + (":%02d" % minutes if minutes else "")
            return timezone(-delta if sign == "-" else delta), label
    elif low:
        wanted = low.replace(" ", "_")
        for name in sorted(available_timezones()):
            if wanted in (name.lower(), name.split("/")[-1].lower()):
                return ZoneInfo(name), name
    raise ToolError("I don't know that time zone. Try a city like Lagos or London, or an offset like +1.")
