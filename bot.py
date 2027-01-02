"""SportsHub - a free all-sports Telegram bot: live scores, fixtures, results, tables, news, transfer gossip,
team alerts and sports games. Python standard library only, no API keys.
Required environment variable: BOT_TOKEN
Optional: DB_PATH (where followed teams and your time zone are saved), BOT_NAME, CONTACT
"""
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import games
import news
import sports
from common import UTC, DataError, ToolError, esc, parse_tz, split_message

logging.basicConfig(
    level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
)

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
DB_PATH = os.environ.get("DB_PATH", "sportshub.db")
BOT_NAME = os.environ.get("BOT_NAME", "SportsHub")
CONTACT = os.environ.get("CONTACT", "").strip()
POLL_SECONDS = 60

STATE = {}      # user_id -> {"mode": ..., game state}; memory only
TZ_CACHE = {}   # user_id -> (tzinfo, label)
PENDING = {}    # user_id -> {team_id: name} from the latest team search
DATA_ERROR = "⚠️ I couldn't load that right now. Please try again in a minute."


# =====================================================================
#  TELEGRAM API
# =====================================================================
def api(method, **params):
    req = urllib.request.Request(
        "https://api.telegram.org/bot%s/%s" % (TOKEN, method),
        data=json.dumps(params).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8")).get("result")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        if "message is not modified" not in body:
            logging.error("Telegram error %s on %s: %s", e.code, method, body[:200])
        return None


def btn(text, data):
    return {"text": text, "callback_data": data}


def markup(rows):
    return {"inline_keyboard": rows}


HOME = [btn("🏠 Menu", "home")]


def send(chat_id, text, kb=None, html_mode=True):
    params = {"chat_id": chat_id, "text": text[:4096], "link_preview_options": {"is_disabled": True}}
    if kb:
        params["reply_markup"] = kb
    if html_mode:
        params["parse_mode"] = "HTML"
    return api("sendMessage", **params)


def show(chat_id, mid, text, kb=None):
    """Edit a menu message in place when possible, otherwise send a new one."""
    if mid:
        params = {"chat_id": chat_id, "message_id": mid, "text": text[:4096], "parse_mode": "HTML",
                  "link_preview_options": {"is_disabled": True}}
        if kb:
            params["reply_markup"] = kb
        api("editMessageText", **params)
    else:
        send(chat_id, text, kb)


def send_plain_long(chat_id, text, kb=None):
    parts = split_message(text)
    for i, part in enumerate(parts):
        send(chat_id, part, kb if i == len(parts) - 1 else None, html_mode=False)


def grid(buttons, per_row=2):
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def user_state(uid):
    return STATE.setdefault(uid, {})


# =====================================================================
#  STORAGE (only: your time zone and the teams you choose to follow)
# =====================================================================
def db():
    return sqlite3.connect(DB_PATH)


def init_db():
    folder = os.path.dirname(DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    con = db()
    try:
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS prefs (user_id INTEGER PRIMARY KEY, tz TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS follows (user_id INTEGER, team_id TEXT, team_name TEXT, "
                        "PRIMARY KEY (user_id, team_id))")
    finally:
        con.close()


def user_tz(uid):
    if uid not in TZ_CACHE:
        con = db()
        try:
            row = con.execute("SELECT tz FROM prefs WHERE user_id=?", (uid,)).fetchone()
        finally:
            con.close()
        try:
            TZ_CACHE[uid] = parse_tz(row[0]) if row and row[0] else (UTC, "UTC")
        except ToolError:
            TZ_CACHE[uid] = (UTC, "UTC")
    return TZ_CACHE[uid]


def set_tz(uid, text):
    TZ_CACHE[uid] = parse_tz(text)  # raises ToolError if invalid
    con = db()
    try:
        with con:
            con.execute("INSERT OR REPLACE INTO prefs (user_id, tz) VALUES (?, ?)", (uid, text.strip()[:60]))
    finally:
        con.close()
    return TZ_CACHE[uid]


def add_follow(uid, team_id, name):
    con = db()
    try:
        with con:
            con.execute("INSERT OR REPLACE INTO follows VALUES (?, ?, ?)", (uid, team_id, name))
    finally:
        con.close()


def remove_follow(uid, team_id):
    con = db()
    try:
        with con:
            con.execute("DELETE FROM follows WHERE user_id=? AND team_id=?", (uid, team_id))
    finally:
        con.close()


def get_follows(uid):
    con = db()
    try:
        return con.execute("SELECT team_id, team_name FROM follows WHERE user_id=? ORDER BY team_name", (uid,)).fetchall()
    finally:
        con.close()


def followers_by_team():
    con = db()
    try:
        rows = con.execute("SELECT team_id, user_id FROM follows").fetchall()
    finally:
        con.close()
    out = defaultdict(list)
    for team_id, uid in rows:
        out[team_id].append(uid)
    return out


# =====================================================================
#  MENUS + TEXTS
# =====================================================================
def welcome_text():
    return """אם הגעתם לכאן תהיו בטוחים שהגעתם לתחנה האחרונה שלכם לעולמי עולמים ❤️‍🔥

תכירו את הקבוע החדש שלכם 💚!

5G מתנה בקנייה ראשונית 

להזמנות ומענה לחצו 👇

 https://t.me/hamama1283

 https://t.me/hamama1283

 https://t.me/hamama1283"""


MAIN_KB = markup([
    [btn("🔴 Live now", "sp:live"), btn("📋 Today", "sp:today")],
    [btn("📅 Fixtures", "sp:fixtures"), btn("✅ Results", "sp:results")],
    [btn("📊 Tables", "sp:table"), btn("📰 News & transfers", "m:news")],
    [btn("⭐ My teams", "m:teams"), btn("🎮 Games", "m:games")],
    [btn("⚙️ Time zone", "m:tz"), btn("ℹ️ Help", "m:help")],
])
GAMES_KB = markup([
    [btn("🧠 Sports trivia", "g:trivia"), btn("🕵️ Guess the athlete", "g:athlete")],
    [btn("🥅 Penalty shootout", "g:pk"), btn("🔤 Hangman", "g:hang")],
    [btn("🎲 Sports dice", "g:dice")],
    HOME,
])


def news_kb():
    return markup(grid([btn(label, "nw:" + k) for k, (label, _) in news.TOPICS.items()]) + [HOME])


def league_kb(action):
    rows = grid([btn("%s %s" % (v[3], v[2]), "lg:%s:%s" % (action, k)) for k, v in sports.LEAGUES.items()])
    return markup(rows + [HOME])


HELP_TEXT = (
    "ℹ️ <b>%s - what I can do</b>\n\n"
    "🔴 <b>Live scores</b> and today's matches across football, basketball, NFL, baseball and hockey\n"
    "📅 <b>Fixtures</b>, ✅ <b>results</b> and 📊 <b>league tables</b>\n"
    "📰 <b>Sports news</b> (football, cricket, F1, tennis, rugby, golf, boxing, athletics) and 🔁 <b>transfer gossip</b>\n"
    "⭐ <b>Team alerts</b> - follow a team to get kick-off, goal and full-time messages\n"
    "🎮 <b>Games</b> - trivia, guess the athlete, penalty shootout, hangman, dice\n\n"
    "<b>Shortcuts</b>\n/scores  /live  /fixtures pl  /results laliga  /table ucl  /news  /transfers\n"
    "/team arsenal  /follow chelsea  /myteams  /tz Lagos  /trivia  /athlete  /penalty  /hangman  /dice\n\n"
    "Leagues: pl, laliga, bundesliga, seriea, ligue1, ucl, uel, mls, nba, nfl, mlb, nhl\n\n"
    "Other: /privacy  /about  /status  /cancel" % esc(BOT_NAME)
)
PRIVACY_TEXT = (
    "🔒 <b>Privacy</b>\n\n"
    "• The only things saved are what you choose to set: your time zone, and the teams you follow for alerts "
    "(stored with your Telegram user ID so I can message you). Remove a team any time with /myteams.\n"
    "• Game progress and searches are kept in memory only and disappear when the bot restarts.\n"
    "• No accounts, no analytics, nothing sold or shared. I don't write your messages to my logs.\n"
    "• Alerts are opt-in: I only message you about teams you follow.\n"
    "• To fetch scores and news I ask public data services; I never send them your messages or identity.\n"
    "• Telegram stores your chat as usual. Please don't send passwords or other secrets to any bot."
)


# =====================================================================
#  SPORTS + NEWS
# =====================================================================
def do_sports(chat_id, uid, action, key=None):
    tz, label = user_tz(uid)
    api("sendChatAction", chat_id=chat_id, action="typing")
    try:
        if action in ("live", "today"):
            text = sports.scores_text(tz, label, key, live_only=(action == "live"))
            send_plain_long(chat_id, text, markup([[btn("🔄 Refresh", "sp:" + action)], HOME]))
        elif action in ("fixtures", "results"):
            fn = sports.fixtures_text if action == "fixtures" else sports.results_text
            send_plain_long(chat_id, fn(tz, label, key), markup([[btn("⬅️ Leagues", "sp:" + action)], HOME]))
        elif action == "table":
            blocks = sports.table_blocks(key)
            for i, block in enumerate(blocks):
                send(chat_id, block, markup([[btn("⬅️ Leagues", "sp:table")], HOME]) if i == len(blocks) - 1 else None)
    except DataError as e:
        logging.warning("Sports %s failed: %s", action, e)
        send(chat_id, DATA_ERROR, markup([HOME]))


def do_news(chat_id, topic):
    api("sendChatAction", chat_id=chat_id, action="typing")
    try:
        send(chat_id, news.news_html(topic), markup([[btn("⬅️ Topics", "m:news")], HOME]))
    except DataError as e:
        logging.warning("News %s failed: %s", topic, e)
        send(chat_id, DATA_ERROR, markup([HOME]))


def league_arg(chat_id, arg):
    key = sports.find_league(arg)
    if not key:
        send(chat_id, "I don't know the league '%s'. Leagues: %s" % (esc(arg[:30]), ", ".join(sports.LEAGUES)), markup([HOME]))
    return key


# =====================================================================
#  TEAMS: search, follow, alerts
# =====================================================================
def team_prompt(chat_id, uid, mid):
    user_state(uid)["mode"] = "team"
    show(chat_id, mid, "⭐ <b>Find a team</b>\n\nType a team name, like <code>Arsenal</code>, <code>Real Madrid</code> "
                       "or <code>Lakers</code>.\n\nI search teams with matches in the last week or next two weeks.",
         markup([[btn("⬅️ My teams", "m:teams")], HOME]))


def show_team(chat_id, uid, team_id, name, events, tz):
    followed = any(t == team_id for t, _ in get_follows(uid))
    PENDING.setdefault(uid, {})[team_id] = name
    row = [btn("🔕 Unfollow", "uf:" + team_id)] if followed else [btn("🔔 Follow for alerts", "fw:" + team_id)]
    send_plain_long(chat_id, sports.team_summary(events, tz, team_id, name), markup([row, [btn("⬅️ My teams", "m:teams")], HOME]))


def team_search(chat_id, uid, query):
    tz, _ = user_tz(uid)
    api("sendChatAction", chat_id=chat_id, action="typing")
    events, all_failed = sports.fetch_window(tz)
    if all_failed:
        send(chat_id, DATA_ERROR, markup([HOME]))
        return
    found = sports.find_teams(events, query)
    if not found:
        send(chat_id, "I couldn't find a team matching '%s' with matches in the last week or next two weeks. "
                      "Try another spelling." % esc(query[:40]), markup([[btn("⬅️ My teams", "m:teams")], HOME]))
    elif len(found) == 1:
        show_team(chat_id, uid, found[0][0], found[0][1], events, tz)
    else:
        PENDING[uid] = dict(found[:8])
        send(chat_id, "Which team do you mean?", markup([[btn(n, "tm:" + i)] for i, n in found[:8]] + [HOME]))


def resolve_team(uid, team_id, tz):
    events, _ = sports.fetch_window(tz)
    name = (PENDING.get(uid) or {}).get(team_id) or sports.team_name(events, team_id)
    return name, events


def show_myteams(chat_id, mid, uid):
    follows = get_follows(uid)
    rows = []
    for team_id, name in follows[:10]:
        rows.append([btn("⭐ " + name[:30], "tm:" + team_id), btn("🔕", "uf:" + team_id)])
    rows.append([btn("🔍 Find a team", "ft")])
    rows.append(HOME)
    text = ("⭐ <b>My teams</b>\n\nYou follow %d team%s. I'll message you at kick-off, for goals and at full time.\n"
            "Tap a team to see its matches, or 🔕 to unfollow." % (len(follows), "" if len(follows) == 1 else "s")
            if follows else
            "⭐ <b>My teams</b>\n\nYou aren't following any teams yet. Find a team and tap 🔔 Follow to get kick-off, "
            "goal and full-time alerts.")
    show(chat_id, mid, text, markup(rows))


ALERT_STATE = {}


def check_alerts():
    followers = followers_by_team()
    if not followers:
        return
    today = datetime.now(UTC).date()
    data = sports.fetch_many(list(sports.LEAGUES), today - timedelta(days=1), today + timedelta(days=1))
    if len(ALERT_STATE) > 5000:
        ALERT_STATE.clear()
    for evs in data.values():
        for ev in evs or []:
            ids = [t for t in (ev["home_id"], ev["away_id"]) if t in followers]
            if not ids:
                continue
            cur = (ev["state"], ev["hs"] or "0", ev["as"] or "0")
            prev = ALERT_STATE.get(ev["id"])
            ALERT_STATE[ev["id"]] = cur
            if prev is None or prev == cur:
                continue
            h, a = ev["home"], ev["away"]
            score = "%s %s-%s %s" % (h, cur[1], cur[2], a)
            msg = None
            if prev[0] == "pre" and cur[0] == "in":
                msg = "🟢 Kick-off: %s vs %s" % (h, a)
            elif cur[0] == "post" and prev[0] != "post":
                msg = "🏁 Full time: %s" % score
            elif cur[0] == "in" and (prev[1], prev[2]) != (cur[1], cur[2]):
                msg = "⚽ GOAL! %s  (%s)" % (score, ev["live"])
            if msg:
                for tid in ids:
                    for uid in followers[tid]:
                        send(uid, msg, html_mode=False)


def poll_loop():
    while True:
        try:
            check_alerts()
        except Exception:
            logging.exception("Alert check failed")
        time.sleep(POLL_SECONDS)


# =====================================================================
#  GAMES
# =====================================================================
def trivia_menu(chat_id, mid):
    rows = grid([btn(label, "tv:" + k) for k, (label, _) in games.TRIVIA.items()] + [btn("🎲 Mixed", "tv:mixed")])
    show(chat_id, mid, "🧠 <b>Sports trivia</b>\n\n5 questions per round. Pick a category:",
         markup(rows + [[btn("⬅️ Games", "m:games")], HOME]))


def trivia_view(chat_id, mid, uid):
    t = user_state(uid)["trivia"]
    q = t["qs"][t["i"]]
    rows = [[btn("%s. %s" % ("ABCD"[j], opt), "ta:%d" % j)] for j, opt in enumerate(q["opts"])]
    show(chat_id, mid, "🧠 <b>Sports trivia - %s</b>\nQuestion %d of %d\n\n%s" % (
        esc(t["label"]), t["i"] + 1, len(t["qs"]), esc(q["q"])), markup(rows + [HOME]))


def trivia_answer(chat_id, mid, uid, choice):
    t = user_state(uid).get("trivia")
    if not t or t["answered"] or not 0 <= choice < 4:
        return
    q = t["qs"][t["i"]]
    t["answered"] = True
    right = choice == q["answer"]
    t["score"] += 1 if right else 0
    last = t["i"] == len(t["qs"]) - 1
    verdict = "✅ <b>Correct!</b>" if right else "❌ <b>Not quite.</b> The answer is <b>%s</b>." % esc(q["opts"][q["answer"]])
    show(chat_id, mid, "🧠 <b>Sports trivia - %s</b>\nQuestion %d of %d\n\n%s\n\n%s\n\nScore: %d" % (
        esc(t["label"]), t["i"] + 1, len(t["qs"]), esc(q["q"]), verdict, t["score"]),
         markup([[btn("🏁 See my score" if last else "Next question ➡️", "tn")], HOME]))


def trivia_next(chat_id, mid, uid):
    t = user_state(uid).get("trivia")
    if not t or not t["answered"]:
        return
    t["i"] += 1
    t["answered"] = False
    if t["i"] >= len(t["qs"]):
        total = len(t["qs"])
        show(chat_id, mid, "🏁 <b>Trivia finished!</b>\n\nYou scored <b>%d / %d</b>\n%s" % (
            t["score"], total, games.trivia_verdict(t["score"], total)),
             markup([[btn("🔄 Play again", "g:trivia")], [btn("⬅️ Games", "m:games")], HOME]))
        user_state(uid).pop("trivia", None)
    else:
        trivia_view(chat_id, mid, uid)


def athlete_kb():
    return markup([[btn("💡 Next clue", "ac"), btn("🏳️ Give up", "ag")], HOME])


def start_athlete(chat_id, mid, uid):
    st = user_state(uid)
    st["mode"] = "athlete"
    st["athlete"] = games.new_athlete()
    show(chat_id, mid, "🕵️ <b>Guess the athlete</b>\n\nClue 1: %s\n\nType your guess!" % esc(st["athlete"]["a"][3][0]), athlete_kb())


def athlete_input(chat_id, uid, text):
    st = user_state(uid)
    g = st.get("athlete")
    if not g:
        st["mode"] = None
        return
    if games.athlete_check(g, text):
        name, _, sport, clues = g["a"]
        st["mode"] = None
        st.pop("athlete")
        send(chat_id, "✅ <b>Yes, it's %s!</b> (%s)\nYou needed %d clue%s." % (
            esc(name), esc(sport), g["shown"], "" if g["shown"] == 1 else "s"),
             markup([[btn("🔄 Another athlete", "g:athlete")], [btn("⬅️ Games", "m:games")], HOME]))
    else:
        send(chat_id, "❌ Not quite - try again or tap 💡 Next clue.", athlete_kb())


def athlete_clue(chat_id, uid, give_up=False):
    st = user_state(uid)
    g = st.get("athlete")
    if not g:
        return
    name, _, sport, clues = g["a"]
    if give_up or g["shown"] >= len(clues):
        st["mode"] = None
        st.pop("athlete")
        send(chat_id, "🏳️ It was <b>%s</b> (%s)." % (esc(name), esc(sport)),
             markup([[btn("🔄 Another athlete", "g:athlete")], [btn("⬅️ Games", "m:games")], HOME]))
    else:
        g["shown"] += 1
        send(chat_id, "Clue %d: %s" % (g["shown"], esc(clues[g["shown"] - 1])), athlete_kb())


def pk_view(chat_id, mid, uid, note=""):
    g = user_state(uid)["pk"]
    hist = " ".join(g["hist"]) or "-"
    if g["over"]:
        show(chat_id, mid, "🥅 <b>Penalty shootout - final</b>\n\n%sKicks: %s\n\nYou scored <b>%d / %d</b>\n%s" % (
            note, hist, g["score"], games.PK_ROUNDS, games.penalty_verdict(g["score"])),
             markup([[btn("🔄 Shoot again", "g:pk")], [btn("⬅️ Games", "m:games")], HOME]))
        return
    rows = [[btn(label, "pk:" + k) for k, label in games.PK_DIRS.items()], HOME]
    show(chat_id, mid, "🥅 <b>Penalty shootout</b>\n\n%sKick %d of %d  |  Score: %d\nKicks: %s\n\nWhere do you shoot?" % (
        note, g["round"] + 1, games.PK_ROUNDS, g["score"], hist), markup(rows))


def pk_shoot(chat_id, mid, uid, direction):
    g = user_state(uid).get("pk")
    if not g or g["over"] or direction not in games.PK_DIRS:
        return
    outcome, keeper = games.penalty_kick(g, direction)
    g["hist"].append({"goal": "⚽", "saved": "🧤", "wide": "😬"}[outcome])
    note = {"goal": "⚽ <b>GOAL!</b> The keeper dived %s.\n\n" % games.PK_DIRS[keeper].split(" ", 1)[1].lower(),
            "saved": "🧤 <b>Saved!</b> The keeper guessed right.\n\n",
            "wide": "😬 <b>Wide!</b> You missed the target.\n\n"}[outcome]
    pk_view(chat_id, mid, uid, note)


def start_hangman(chat_id, mid, uid):
    user_state(uid)["hang"] = games.new_hangman()
    hang_view(chat_id, mid, uid)


def hang_view(chat_id, mid, uid):
    h = user_state(uid)["hang"]
    status = games.hangman_status(h)
    wrong = sorted(l for l in h["guessed"] if l not in h["word"])
    text = "🔤 <b>Sports hangman</b> - %s\n\n<pre>%s</pre>\n<code>%s</code>\n\nWrong letters: %s  (%d/%d)" % (
        esc(h["cat"]), games.HANG_ART[h["wrong"]], games.hangman_masked(h, reveal=(status != "playing")),
        " ".join(l.upper() for l in wrong) or "-", h["wrong"], games.MAX_WRONG)
    if status == "playing":
        letters = [btn(c.upper(), "hm:" + c) for c in "abcdefghijklmnopqrstuvwxyz" if c not in h["guessed"]]
        show(chat_id, mid, text + "\n\nPick a letter:", markup(grid(letters, 7) + [HOME]))
    else:
        text += "\n\n🎉 <b>You won!</b>" if status == "won" else "\n\n💀 <b>Game over.</b> The word was <b>%s</b>." % esc(h["word"].upper())
        show(chat_id, mid, text, markup([[btn("🔄 Play again", "g:hang")], [btn("⬅️ Games", "m:games")], HOME]))


DICE = {"foot": "⚽", "ball": "🏀", "dart": "🎯", "bowl": "🎳"}


def dice_kb():
    return markup([[btn(e, "dc:" + k) for k, e in DICE.items()], [btn("⬅️ Games", "m:games"), HOME[0]]])


def start_game(chat_id, mid, uid, game):
    st = user_state(uid)
    st["mode"] = None
    if game == "trivia":
        trivia_menu(chat_id, mid)
    elif game == "athlete":
        start_athlete(chat_id, mid, uid)
    elif game == "pk":
        st["pk"] = games.new_penalties()
        st["pk"]["hist"] = []
        pk_view(chat_id, mid, uid)
    elif game == "hang":
        start_hangman(chat_id, mid, uid)
    elif game == "dice":
        show(chat_id, mid, "🎲 <b>Sports dice</b>\n\nTap a ball to throw it:", dice_kb())


# =====================================================================
#  STATUS + COMMANDS
# =====================================================================
def do_status(chat_id):
    api("sendChatAction", chat_id=chat_id, action="typing")
    today = datetime.now(UTC).date()

    def scores():
        evs = sports.fetch_events("pl", today - timedelta(days=3), today + timedelta(days=3))
        if evs is None:
            raise RuntimeError("request failed")
        return "%d Premier League matches in a 7-day window" % len(evs)

    checks = [
        ("Scores (ESPN)", scores),
        ("League tables (ESPN)", lambda: "%d table(s)" % len(sports.table_blocks("pl"))),
        ("Sports news (BBC)", lambda: "%d headlines" % len(news.headlines("sport", 50)[1])),
        ("Transfer gossip (BBC)", lambda: "%d items" % len(news.headlines("transfers", 50)[1])),
    ]
    lines = ["🔧 <b>Feed status</b>", ""]
    for name, fn in checks:
        try:
            lines.append("✅ %s: %s" % (esc(name), esc(fn())))
        except Exception as e:
            lines.append("❌ %s: %s" % (esc(name), esc(str(e)[:80])))
    send(chat_id, "\n".join(lines), markup([HOME]))


def on_command(chat_id, uid, cmd, arg):
    st = user_state(uid)
    if cmd in ("start", "menu"):
        st["mode"] = None
        send(chat_id, welcome_text() if cmd == "start" else "👇 Pick something:", MAIN_KB)
    elif cmd in ("help", "tools"):
        send(chat_id, HELP_TEXT, MAIN_KB)
    elif cmd == "privacy":
        send(chat_id, PRIVACY_TEXT, markup([HOME]))
    elif cmd == "about":
        text = "%s - a free all-sports bot: scores, fixtures, results, tables, news, team alerts and games." % esc(BOT_NAME)
        send(chat_id, text + ("\nContact: %s" % esc(CONTACT) if CONTACT else ""), markup([HOME]))
    elif cmd == "cancel":
        st.clear()
        send(chat_id, "Okay, cancelled. 👇 Pick something:", MAIN_KB)
    elif cmd == "status":
        do_status(chat_id)
    elif cmd in ("scores", "today", "live"):
        key = league_arg(chat_id, arg) if arg else None
        if not arg or key:
            do_sports(chat_id, uid, "live" if cmd == "live" else "today", key)
    elif cmd in ("fixtures", "results", "table", "standings"):
        action = "table" if cmd == "standings" else cmd
        if not arg:
            send(chat_id, "Choose a league:", league_kb(action))
        else:
            key = league_arg(chat_id, arg)
            if key:
                do_sports(chat_id, uid, action, key)
    elif cmd in ("news", "transfers", "transfer"):
        topic = "transfers" if cmd != "news" else (news.find_topic(arg) if arg else None)
        if topic:
            do_news(chat_id, topic)
        else:
            send(chat_id, "📰 <b>Choose a topic:</b>", news_kb())
    elif cmd in ("team", "follow"):
        if arg:
            team_search(chat_id, uid, arg)
        else:
            team_prompt(chat_id, uid, None)
    elif cmd == "myteams":
        show_myteams(chat_id, None, uid)
    elif cmd in ("tz", "timezone"):
        if arg:
            try:
                tz, label = set_tz(uid, arg)
                send(chat_id, "✅ Time zone set to <b>%s</b>. It's %s there now." % (
                    esc(label), datetime.now(UTC).astimezone(tz).strftime("%H:%M")), markup([HOME]))
            except ToolError as e:
                send(chat_id, "⚠️ %s" % esc(e), markup([HOME]))
        else:
            start_tz(chat_id, uid, None)
    elif cmd == "games":
        send(chat_id, "🎮 <b>Games</b>", GAMES_KB)
    elif cmd in ("trivia", "athlete", "penalty", "pk", "hangman", "dice"):
        start_game(chat_id, None, uid, {"penalty": "pk", "hangman": "hang"}.get(cmd, cmd))


def start_tz(chat_id, uid, mid):
    user_state(uid)["mode"] = "tz"
    _, label = user_tz(uid)
    show(chat_id, mid, "⚙️ <b>Time zone</b>\n\nYour time zone: <b>%s</b>\n\nSend your city or UTC offset to change it, "
                       "for example <code>Lagos</code>, <code>London</code> or <code>+1</code>. "
                       "It's used for kick-off times." % esc(label), markup([HOME]))


# =====================================================================
#  CALLBACKS + MESSAGES
# =====================================================================
def on_callback(cb):
    api("answerCallbackQuery", callback_query_id=cb["id"])
    data = cb.get("data", "")
    message = cb.get("message")
    if not message or data == "noop":
        return
    chat_id = message["chat"]["id"]
    mid = message["message_id"]
    uid = cb["from"]["id"]
    kind, _, arg = data.partition(":")
    st = user_state(uid)

    if data == "home":
        st["mode"] = None
        show(chat_id, mid, "👇 <b>Pick something:</b>", MAIN_KB)
    elif kind == "m":
        st["mode"] = None
        if arg == "news":
            show(chat_id, mid, "📰 <b>News &amp; transfers</b>\n\nChoose a topic:", news_kb())
        elif arg == "teams":
            show_myteams(chat_id, mid, uid)
        elif arg == "games":
            show(chat_id, mid, "🎮 <b>Games</b>\n\nPick a game:", GAMES_KB)
        elif arg == "tz":
            start_tz(chat_id, uid, mid)
        elif arg == "help":
            show(chat_id, mid, HELP_TEXT, MAIN_KB)
    elif kind == "sp":
        if arg in ("live", "today"):
            do_sports(chat_id, uid, arg)
        elif arg in ("fixtures", "results", "table"):
            show(chat_id, mid, "%s - choose a league:" % {"fixtures": "📅 Fixtures", "results": "✅ Results",
                                                          "table": "📊 Tables"}[arg], league_kb(arg))
    elif kind == "lg":
        action, _, key = arg.partition(":")
        if action in ("fixtures", "results", "table") and key in sports.LEAGUES:
            do_sports(chat_id, uid, action, key)
    elif kind == "nw" and arg in news.TOPICS:
        do_news(chat_id, arg)
    elif data == "ft":
        team_prompt(chat_id, uid, mid)
    elif kind == "tm" and arg:
        tz, _ = user_tz(uid)
        name, events = resolve_team(uid, arg, tz)
        if name:
            show_team(chat_id, uid, arg, name, events, tz)
        else:
            send(chat_id, "I couldn't find that team any more. Search again.", markup([[btn("🔍 Find a team", "ft")], HOME]))
    elif kind == "fw" and arg:
        tz, _ = user_tz(uid)
        name, _ = resolve_team(uid, arg, tz)
        if not name:
            send(chat_id, "I couldn't find that team any more. Search again.", markup([[btn("🔍 Find a team", "ft")], HOME]))
            return
        if len(get_follows(uid)) >= 10:
            send(chat_id, "You can follow up to 10 teams. Unfollow one in ⭐ My teams first.", markup([HOME]))
            return
        add_follow(uid, arg, name)
        send(chat_id, "🔔 You're now following <b>%s</b>. I'll message you at kick-off, for goals and at full time.\n\n"
                      "See your teams with /myteams." % esc(name), markup([[btn("⭐ My teams", "m:teams")], HOME]))
    elif kind == "uf" and arg:
        remove_follow(uid, arg)
        if message.get("text", "").startswith("⭐ My teams"):
            show_myteams(chat_id, mid, uid)
        else:
            send(chat_id, "🔕 Unfollowed. You won't get alerts for that team anymore.",
                 markup([[btn("⭐ My teams", "m:teams")], HOME]))
    elif kind == "g":
        start_game(chat_id, mid, uid, arg)
    elif kind == "tv" and (arg in games.TRIVIA or arg == "mixed"):
        st["trivia"] = games.new_trivia(arg)
        trivia_view(chat_id, mid, uid)
    elif kind == "ta" and arg.isdigit():
        trivia_answer(chat_id, mid, uid, int(arg))
    elif data == "tn":
        trivia_next(chat_id, mid, uid)
    elif data == "ac":
        athlete_clue(chat_id, uid)
    elif data == "ag":
        athlete_clue(chat_id, uid, give_up=True)
    elif kind == "pk":
        pk_shoot(chat_id, mid, uid, arg)
    elif kind == "hm" and len(arg) == 1 and arg.isalpha() and st.get("hang"):
        h = st["hang"]
        if games.hangman_status(h) == "playing":
            games.hangman_guess(h, arg.lower())
            hang_view(chat_id, mid, uid)
    elif kind == "dc" and arg in DICE:
        api("sendDice", chat_id=chat_id, emoji=DICE[arg], reply_markup=dice_kb())


def on_message(msg):
    if "from" not in msg or msg["from"].get("is_bot"):
        return
    chat = msg["chat"]
    chat_id = chat["id"]
    uid = msg["from"]["id"]
    private = chat.get("type") == "private"
    text = (msg.get("text") or "").strip()
    if text.startswith("/"):
        parts = text.split(None, 1)
        cmd = parts[0][1:].split("@")[0].lower()
        on_command(chat_id, uid, cmd, parts[1].strip() if len(parts) > 1 else "")
        return
    if not private:
        return  # in groups only commands are handled
    if not text:
        send(chat_id, "I work with text messages. 👇 Pick something:", MAIN_KB)
        return
    mode = user_state(uid).get("mode")
    if mode == "athlete":
        athlete_input(chat_id, uid, text)
    elif mode == "team":
        team_search(chat_id, uid, text)
    elif mode == "tz":
        try:
            tz, label = set_tz(uid, text)
            user_state(uid)["mode"] = None
            send(chat_id, "✅ Time zone set to <b>%s</b>. It's %s there now." % (
                esc(label), datetime.now(UTC).astimezone(tz).strftime("%H:%M")), markup([HOME]))
        except ToolError as e:
            send(chat_id, "⚠️ %s" % esc(e), markup([HOME]))
    else:
        send(chat_id, "👇 Pick something:", MAIN_KB)


USER_LOCKS = defaultdict(threading.Lock)


def handle_update(update):
    try:
        if "message" in update:
            uid = update["message"].get("from", {}).get("id", 0)
            with USER_LOCKS[uid]:
                on_message(update["message"])
        elif "callback_query" in update:
            uid = update["callback_query"]["from"]["id"]
            with USER_LOCKS[uid]:
                on_callback(update["callback_query"])
    except Exception:
        logging.exception("Error while handling update")


DESCRIPTION = ("⚽ Stay updated with live scores, fixtures, results, league tables, sports news and transfer gossip. "
               "Follow your team for goal alerts, and play sports trivia, hangman and penalty shootouts. 🏆\n\n"
               "Free and simple. Tap Start!")
SHORT_DESCRIPTION = "Live scores, fixtures, tables, sports news, team alerts & sports games. ⚽🏀🏈"
COMMANDS = [
    ("menu", "Open the main menu"), ("scores", "Today's matches and live scores"), ("live", "Matches in play now"),
    ("fixtures", "Upcoming matches"), ("results", "Latest results"), ("table", "League tables"),
    ("news", "Sports news"), ("transfers", "Transfer gossip"), ("team", "Find a team"),
    ("myteams", "Teams you follow"), ("trivia", "Sports trivia"), ("athlete", "Guess the athlete"),
    ("penalty", "Penalty shootout"), ("hangman", "Sports hangman"), ("dice", "Sports dice"),
    ("tz", "Set your time zone"), ("help", "What I can do"), ("privacy", "How your data is handled"),
]


def main():
    logging.info("%s starting (standard library only, no pip needed)", BOT_NAME)
    if not TOKEN:
        sys.exit("Set the BOT_TOKEN environment variable first.")
    init_db()
    api("deleteWebhook")
    me = api("getMe")
    if me:
        logging.info("Logged in as @%s", me.get("username"))
    else:
        logging.error("Could not log in. Check that BOT_TOKEN is correct.")
    api("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS])
    api("setMyDescription", description=DESCRIPTION)
    api("setMyShortDescription", short_description=SHORT_DESCRIPTION)
    threading.Thread(target=poll_loop, daemon=True).start()
    logging.info("%s is running...", BOT_NAME)

    pool = ThreadPoolExecutor(max_workers=8)
    offset = None
    while True:
        params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        try:
            updates = api("getUpdates", **params)
        except Exception as e:
            logging.error("Network error: %s", e)
            time.sleep(5)
            continue
        if updates is None:
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            pool.submit(handle_update, update)


if __name__ == "__main__":
    main()
