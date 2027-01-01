"""Sports news for SportsHub: BBC Sport RSS feeds (no API key)."""
import email.utils
import html
import xml.etree.ElementTree as ET
from collections import OrderedDict
from datetime import datetime

from common import UTC, DataError, cached, esc

BBC = "https://feeds.bbci.co.uk/"
TOPICS = OrderedDict([
    ("sport", ("🏆 Top sport", "sport/rss.xml")),
    ("football", ("⚽ Football", "sport/football/rss.xml")),
    ("transfers", ("🔁 Transfer gossip", "sport/football/gossip/rss.xml")),
    ("cricket", ("🏏 Cricket", "sport/cricket/rss.xml")),
    ("f1", ("🏎 Formula 1", "sport/formula1/rss.xml")),
    ("tennis", ("🎾 Tennis", "sport/tennis/rss.xml")),
    ("rugby", ("🏉 Rugby Union", "sport/rugby-union/rss.xml")),
    ("golf", ("⛳ Golf", "sport/golf/rss.xml")),
    ("boxing", ("🥊 Boxing", "sport/boxing/rss.xml")),
    ("athletics", ("🏃 Athletics", "sport/athletics/rss.xml")),
])
ALIASES = {"soccer": "football", "formula1": "f1", "formulaone": "f1", "transfer": "transfers", "gossip": "transfers",
           "rugbyunion": "rugby", "top": "sport"}


def find_topic(text):
    t = "".join(c for c in text.lower() if c.isalnum())
    t = ALIASES.get(t, t)
    return t if t in TOPICS else None


def _ago(dt):
    if not dt:
        return ""
    secs = (datetime.now(UTC) - dt).total_seconds()
    if secs < 0 or secs > 14 * 86400:
        return dt.strftime("%d %b")
    if secs < 3600:
        return "%d min ago" % max(1, int(secs // 60))
    if secs < 86400:
        return "%d h ago" % int(secs // 3600)
    return "%d d ago" % int(secs // 86400)


def parse_rss(raw):
    items = []
    for it in ET.fromstring(raw).iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        dt = None
        if pub:
            try:
                dt = email.utils.parsedate_to_datetime(pub).astimezone(UTC)
            except Exception:
                dt = None
        if title and link:
            items.append((title, link, dt))
    return items


def headlines(topic, count=8):
    label, path = TOPICS[topic]
    try:
        items = parse_rss(cached(BBC + path, None, ttl=300, kind="raw"))
    except ET.ParseError:
        raise DataError("bad feed")
    return label, items[:count]


def news_html(topic):
    label, items = headlines(topic)
    if not items:
        return "No news found for %s right now." % esc(label)
    lines = ["📰 <b>%s</b>\n" % esc(label)]
    for n, (title, link, dt) in enumerate(items, 1):
        when = _ago(dt)
        lines.append('%d. <a href="%s">%s</a>%s' % (n, html.escape(link, quote=True), esc(title),
                                                   ("  <i>%s</i>" % when) if when else ""))
    if topic == "transfers":
        lines.append("\n<i>Gossip and rumours - not confirmed deals.</i>")
    lines.append("\nSource: BBC Sport")
    return "\n".join(lines)
