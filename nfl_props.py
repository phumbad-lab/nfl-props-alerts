"""
NFL volume-prop alerts (DraftKings + FanDuel).

A few hours before each game, pulls the books' ALTERNATE player lines (receptions, receiving
yards, rushing yards, rush attempts, passing yards, kicking points) from The Odds API, checks each
"X+" line against the player's real game logs (last season + this season, from nflverse), and sends
a Telegram message with the legs whose hit rate beats the price. Every alerted leg is logged to
picks.csv and graded from the box scores once nflverse posts them.

Nothing is ever bet automatically. The alert only tells you what the numbers say.

How a leg is judged (kept simple on purpose, see README):
  needs  = the win rate the price requires (e.g. -300 needs 75%)
  hits   = how often the player cleared that number, e.g. 25 of 26 games
  est    = (hits + PRIOR_GAMES x needs) / (games + PRIOR_GAMES)
           i.e. the player's record, pulled toward the book's price as if he'd also played
           PRIOR_GAMES games exactly at the price. Short records barely move it; long ones do.
  edge   = est - needs. A leg alerts when edge >= EDGE and the price is in your range.

Environment variables (secrets/variables in the GitHub repo):
  ODDS_API_KEY        The Odds API key (required)
  TELEGRAM_BOT_TOKEN  Telegram bot token (same bot as the NHL alerts is fine)
  TELEGRAM_CHAT_ID    Your Telegram chat id
  TELEGRAM_SILENT     "true" = send without sound (default false)
  TEAMS               Optional filter, e.g. "DET,CHI" or "Lions,Bears". Empty = every game.
  BOOKS               Default "draftkings,fanduel"
  MORNING_HOUR        On game days, the whole day's anchors go out at this hour ET (default 7);
                      results also wait until this hour, so nothing pings overnight
  PRICE_MIN           Anchors: shortest price, at the better of the two books (default -500)
  PRICE_MAX           Anchors: longest price (default -150)
  ANCHOR_HIT_MIN      Anchors: the player's record must be at least this % (default 85)
  EDGE                Minimum edge in percentage points (default 5)
  PRIOR_GAMES         How hard a record is pulled toward the price (default 10)
  MIN_GAMES           Fewest games a player needs to be judged (default 6)
  MAX_LEGS            Most anchors listed per batch (default 0 = all)
  MIN_CREDITS         Warn when Odds API credits drop below this (default 1000)
  TICKETS             Auto tickets per batch of kickoffs (default 0 = off), no player on two
  TICKET_MIN          Shortest ticket payout, e.g. -200 or +100 (default any)
  LEG_HIT_MIN         Ticket legs need a record of at least this % (default 90)
  TICKET_LEG_MIN      Shortest price a ticket leg may have (default -800)
  TICKET_MAX          Longest ticket payout (default +300)
  FUN_MIN             A fun ticket paying at least this, e.g. 300 (default 0 = off)
  FUN_PRICE_MAX       Longest single-leg price allowed on the fun ticket (default +200)
  CHECK_MINUTES       Line re-checks start this long before kickoff (default 75)
  TOP_ONLY            "true" (default) = only each team's starting QB, lead RB, top three pass
                      catchers and kicker (by use over the team's last 3 games)
  FORCE               "true" = alert the matching games now, even if far off or already sent
  TEST_PUSH           "true" = send a test message and stop
"""

import csv
import html
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from itertools import combinations
from zoneinfo import ZoneInfo

# ---------- settings ----------

API = "https://api.the-odds-api.com/v4"
SPORT = "americanfootball_nfl"
LOCAL_TZ = ZoneInfo("America/New_York")
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "state.json")
PICKS_FILE = os.path.join(HERE, "picks.csv")
TICKETS_FILE = os.path.join(HERE, "tickets.csv")
NICKNAMES_FILE = os.path.join(HERE, "nicknames.csv")
DATA_DIR = os.getenv("DATA_DIR", "").strip()  # local copies of the nflverse files (testing only)


def env(name, default):
    v = os.getenv(name, "")
    return v.strip() if v and v.strip() else default


ODDS_API_KEY = env("ODDS_API_KEY", "")
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = env("TELEGRAM_CHAT_ID", "")
SILENT = env("TELEGRAM_SILENT", "false").lower() in ("1", "true", "yes")
TEAMS = [t.strip().lower() for t in env("TEAMS", "").split(",") if t.strip()]
BOOKS = [b.strip().lower() for b in env("BOOKS", "draftkings,fanduel").split(",") if b.strip()]
MORNING_HOUR = int(env("MORNING_HOUR", "7"))  # game days: the day's anchors go out at this hour ET
PRICE_MIN = int(env("PRICE_MIN", "-500"))  # anchors: shortest price (at the better book); -400 until Dec 13
PRICE_MAX = int(env("PRICE_MAX", "-150"))  # anchors: longest price
ANCHOR_HIT_MIN = float(env("ANCHOR_HIT_MIN", "85")) / 100  # anchors: his record must be this or better
EDGE = float(env("EDGE", "5")) / 100
PRIOR_GAMES = float(env("PRIOR_GAMES", "10"))
MIN_GAMES = int(env("MIN_GAMES", "6"))
MAX_LEGS = int(env("MAX_LEGS", "0"))
MIN_CREDITS = int(env("MIN_CREDITS", "1000"))
TICKETS = int(env("TICKETS", "0"))  # owner Nov 29: he builds his own tickets from the anchors
_tmin = env("TICKET_MIN", "any").lower()
TICKET_MIN = None if _tmin in ("any", "none", "") else int(_tmin.lstrip("+"))  # None = any payout
LEG_HIT_MIN = float(env("LEG_HIT_MIN", "90")) / 100  # ticket legs: his record must be at least this
TICKET_LEG_MIN = int(env("TICKET_LEG_MIN", "-800"))  # shortest price a ticket leg may have
TICKET_MAX = int(env("TICKET_MAX", "300").lstrip("+"))
FUN_MIN = int(env("FUN_MIN", "0").lstrip("+"))
FUN_PRICE_MAX = int(env("FUN_PRICE_MAX", "200").lstrip("+"))
FUN_BOOK = env("FUN_BOOK", "").lower()  # e.g. "draftkings": fun ticket from that book only
TOP_ONLY = env("TOP_ONLY", "true").lower() in ("1", "true", "yes")
INJURY_CONFIRM = timedelta(minutes=10)  # a new listing must hold this long (ESPN's feed blinks)
INJURY_CLEAR = timedelta(minutes=30)    # and must be gone this long before he counts as off it
CHECK_MINUTES = int(env("CHECK_MINUTES", "75"))  # final check starts this long before a batch
BATCH_MINUTES = 90  # kickoffs this close together are one batch (1 PM, 4 PM, night)
FORCE = env("FORCE", "false").lower() in ("1", "true", "yes")
TEST_PUSH = env("TEST_PUSH", "false").lower() in ("1", "true", "yes")

BIG_DOG = 7  # a team getting this many points or more is a "big underdog"
GRADE_AFTER_HOURS = 5  # try grading a game this long after kickoff

BOOK_SHORT = {"draftkings": "DK", "fanduel": "FD"}

# Odds API market -> (stat key, words for the alert)
MARKETS = {
    "player_receptions_alternate": ("receptions", "catches"),
    "player_reception_yds_alternate": ("receiving_yards", "rec yds"),
    "player_rush_yds_alternate": ("rushing_yards", "rush yds"),
    "player_rush_attempts_alternate": ("carries", "carries"),
    "player_pass_yds_alternate": ("passing_yards", "pass yds"),
    "player_kicking_points_alternate": ("kicking_points", "kicking pts"),
}
STAT_WORDS = dict(MARKETS.values())
# Legs that dry up when a team is a big underdog (2025-26 logs: QB 175+ 74% -> 52%).
BIG_DOG_STATS = {"passing_yards", "rushing_yards", "carries"}

TEAM_ABBR = {
    "arizona cardinals": "ARI", "atlanta falcons": "ATL", "baltimore ravens": "BAL",
    "buffalo bills": "BUF", "carolina panthers": "CAR", "chicago bears": "CHI",
    "cincinnati bengals": "CIN", "cleveland browns": "CLE", "dallas cowboys": "DAL",
    "denver broncos": "DEN", "detroit lions": "DET", "green bay packers": "GB",
    "houston texans": "HOU", "indianapolis colts": "IND", "jacksonville jaguars": "JAX",
    "kansas city chiefs": "KC", "las vegas raiders": "LV", "los angeles chargers": "LAC",
    "los angeles rams": "LA", "miami dolphins": "MIA", "minnesota vikings": "MIN",
    "new england patriots": "NE", "new orleans saints": "NO", "new york giants": "NYG",
    "new york jets": "NYJ", "philadelphia eagles": "PHI", "pittsburgh steelers": "PIT",
    "san francisco 49ers": "SF", "seattle seahawks": "SEA", "tampa bay buccaneers": "TB",
    "tennessee titans": "TEN", "washington commanders": "WAS",
}


def show_team(abbr):
    return "LAR" if abbr == "LA" else abbr


PICK_FIELDS = ["date", "kickoff", "event_id", "game_id", "game", "player", "player_id", "team",
               "stat", "threshold", "book", "price", "needs", "hits", "games", "season_hits",
               "season_games", "l5_hits", "est", "edge", "flags", "actual", "result", "skip",
               "odds_name", "batch", "fd_price", "dk_price"]
TICKET_FIELDS = ["date", "batch", "kickoff", "ticket", "book", "price", "win_est", "legs",
                 "actuals", "result"]


# ---------- small helpers ----------

def iso(dt_obj):
    return dt_obj.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def fmt_time(commence, now):
    local = parse_iso(commence).astimezone(LOCAL_TZ)
    t = local.strftime("%-I:%M%p")
    return t if local.date() == now.astimezone(LOCAL_TZ).date() else local.strftime("%a ") + t


def needs(price):
    """Win rate a price requires to break even: -300 -> 0.75, +120 -> 0.4545."""
    return -price / (-price + 100) if price < 0 else 100 / (price + 100)


def decimal(price):
    return 1 + (100 / -price if price < 0 else price / 100)


def american(dec):
    if dec >= 2:
        return f"+{round((dec - 1) * 100)}"
    return f"{round(-100 / (dec - 1))}"


def pct(x):
    return f"{round(100 * x)}%"


def name_key(name):
    """'D.J. Moore' / 'DJ Moore' -> 'djmoore'; drops Jr./Sr./II/III/IV."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", plain)
    return re.sub(r"[^a-z]", "", plain)


def last_name(name):
    parts = [p for p in (name or "").split() if name_key(p) not in ("", "jr", "sr", "ii", "iii", "iv", "v")]
    return parts[-1] if parts else name


UL, UL_END = "\x01", "\x02"
LINK, LINK_MID, LINK_END = "\x03", "\x04", "\x05"


def ul(label):
    return f"{UL}{label}{UL_END}"


def link(label, url):
    """A word you can tap to open that bet on your DK/FD slip. No url = plain word."""
    return f"{LINK}{url}{LINK_MID}{label}{LINK_END}" if url else label


def plain(text):
    text = re.sub(f"{LINK}[^{LINK_MID}]*{LINK_MID}", "", text).replace(LINK_END, "")
    return text.replace(UL, "").replace(UL_END, "")


def to_html(text):
    body = html.escape(text, quote=False).replace(UL, "<u>").replace(UL_END, "</u>")
    return re.sub(f"{LINK}([^{LINK_MID}]*){LINK_MID}([^{LINK_END}]*){LINK_END}",
                  r'<a href="\1">\2</a>', body)


# ---------- Telegram ----------

TG_LIMIT = 4000  # Telegram allows 4,096 characters, counted after the links are written out


def send_push(text):
    """Send to Telegram. A message longer than Telegram's limit is split between lines, never
    cut mid-link (Dec 6: a 19-anchor Sunday list was cut inside a link and rejected)."""
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print(f"[dry run, no Telegram keys]\n{plain(text)}\n")
        return
    rich = UL in text or LINK in text
    size = (lambda t: len(to_html(t))) if rich else len
    if size(text) > TG_LIMIT:
        # Keep an anchor's price line ("   FD … · DK …") with its name line.
        blocks = []
        for line in text.split("\n"):
            if blocks and line.startswith("   "):
                blocks[-1] += "\n" + line
            else:
                blocks.append(line)
        part = ""
        for line in blocks:
            candidate = f"{part}\n{line}" if part else line
            if part and size(candidate) > TG_LIMIT:
                send_push(part)
                part = line
            else:
                part = candidate
        if part:
            send_push(part)
        return
    fields = {"chat_id": TELEGRAM_CHAT_ID, "text": to_html(text) if rich else text,
              "disable_notification": "true" if SILENT else "false",
              "disable_web_page_preview": "true"}
    if rich:
        fields["parse_mode"] = "HTML"
    req = urllib.request.Request(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                                 data=urllib.parse.urlencode(fields).encode("utf-8"))
    for wait in (2, 5, None):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                if not result.get("ok"):
                    print(f"Telegram error: {result}")
                return
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:300]
            if e.code in (401, 403):
                sys.exit(f"Telegram rejected the bot ({e.code}). Check TELEGRAM_BOT_TOKEN and "
                         f"TELEGRAM_CHAT_ID. {detail}")
            # Anything else: report it and carry on, so one bad message can't stop the run
            # (and the run's progress still gets saved).
            print(f"Telegram rejected a message ({e.code}): {detail}")
            if rich:
                print("Retrying as plain text.")
                send_push(plain(text))
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if wait is None:
                print(f"Telegram unreachable ({e}); message not sent.")
                return
            time.sleep(wait)


# ---------- The Odds API ----------

class OddsDown(Exception):
    """The Odds API kept failing after retries."""


def api_get(path, params):
    """GET from The Odds API. Returns (data, remaining_credits or None)."""
    params = dict(params, apiKey=ODDS_API_KEY)
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "nfl-props-alerts/1.0"})
    for wait in (2, 5, None):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                remaining = resp.headers.get("x-requests-remaining")
                data = json.loads(resp.read().decode("utf-8"))
                return data, (int(float(remaining)) if remaining not in (None, "") else None)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")[:300]
            if e.code == 401:
                sys.exit(f"The Odds API rejected the key (401). Check the ODDS_API_KEY secret. {body}")
            if e.code == 404:
                return None, None
            if e.code == 422:
                print(f"Odds API says a request was invalid (422): {body}")
                return None, None
            if e.code == 429:
                print("Rate limited by The Odds API (429); will try again next run.")
                return None, None
            if e.code < 500 or wait is None:
                raise OddsDown(f"HTTP {e.code} {body}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if wait is None:
                raise OddsDown(str(e)) from e
        time.sleep(wait)


def extract_legs(event_odds):
    """Every 'X+' over line on the board:
    {(player, stat, threshold): {book: {"price": p, "link": url}}}"""
    out = {}
    for bm in (event_odds or {}).get("bookmakers", []):
        book = bm.get("key")
        if book not in BOOKS:
            continue
        for market in bm.get("markets", []):
            stat = MARKETS.get(market.get("key"), (None,))[0]
            if not stat:
                continue
            for o in market.get("outcomes", []):
                if (o.get("name") or "").lower() != "over" or o.get("point") is None:
                    continue
                price = o.get("price")
                if price is None:
                    continue
                threshold = math.floor(float(o["point"])) + 1  # over 29.5 -> 30+
                key = (o.get("description") or "Unknown", stat, threshold)
                out.setdefault(key, {})[book] = {"price": int(round(price)), "link": o.get("link")}
    return out


# ---------- nflverse game logs ----------

def season_of(dt_obj):
    local = dt_obj.astimezone(LOCAL_TZ)
    return local.year if local.month >= 3 else local.year - 1


def fetch_csv(url, local_name):
    if DATA_DIR and os.path.exists(os.path.join(DATA_DIR, local_name)):
        with open(os.path.join(DATA_DIR, local_name), newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    req = urllib.request.Request(url, headers={"User-Agent": "nfl-props-alerts/1.0"})
    for wait in (3, 10, None):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                text = resp.read().decode("utf-8")
            return list(csv.DictReader(io.StringIO(text)))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            if wait is None:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            if wait is None:
                raise
        time.sleep(wait)


def num(v):
    try:
        return float(v) if v not in (None, "", "NA") else 0.0
    except ValueError:
        return 0.0


def per_game(games, season, col):
    this = [num(g.get(col)) for g in games if g["_season"] == season]
    pool = this if len(this) >= 3 else [num(g.get(col)) for g in games]
    return sum(pool) / len(pool) if pool else 0.0


class Logs:
    """Regular-season player game logs for last season + this season."""

    def __init__(self, season):
        self.season = season
        self.rows = []
        for yr in (season - 1, season):
            self.rows += [r for r in fetch_csv(
                f"https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{yr}.csv",
                f"stats_player_week_{yr}.csv") if r.get("season_type") == "REG"]
        for r in self.rows:
            r["kicking_points"] = 3 * num(r.get("fg_made")) + num(r.get("pat_made"))
            r["_season"] = int(r["season"])
            r["_week"] = int(r["week"])
        self.rows.sort(key=lambda r: (r["_season"], r["_week"]))
        self.by_player = {}
        for r in self.rows:
            self.by_player.setdefault(r["player_id"], []).append(r)
        self.games_with_stats = {r["game_id"] for r in self.rows}
        # name -> player ids (current team decided by the latest game)
        self.names = {}
        for pid, games in self.by_player.items():
            self.names.setdefault(name_key(games[-1].get("player_display_name")), []).append(pid)
        self.nicknames = {}
        if os.path.exists(NICKNAMES_FILE):
            with open(NICKNAMES_FILE, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row.get("odds_name") and row.get("nflverse_name"):
                        self.nicknames[name_key(row["odds_name"])] = name_key(row["nflverse_name"])

    def find(self, odds_name, teams):
        key = name_key(odds_name)
        ids = self.names.get(key) or self.names.get(self.nicknames.get(key, ""), [])
        if not ids:
            return None
        # Only players whose latest game was for one of tonight's teams (a player traded this
        # week shows up as "not matched" until he plays for his new team).
        on_team = [p for p in ids if self.by_player[p][-1]["team"] in teams]
        return on_team[0] if on_team else None

    def record(self, pid, stat, threshold):
        games = self.by_player.get(pid, [])
        vals = [num(g[stat]) for g in games]
        this = [num(g[stat]) for g in games if g["_season"] == self.season]
        return {
            "hits": sum(v >= threshold for v in vals), "games": len(vals),
            "season_hits": sum(v >= threshold for v in this), "season_games": len(this),
            "l5_hits": sum(v >= threshold for v in vals[-5:]), "l5_games": len(vals[-5:]),
            "avg": sum(vals) / len(vals) if vals else 0.0,
            "season_avg": sum(this) / len(this) if this else 0.0,
            "position": games[-1].get("position", "") if games else "",
            # usage per game: this season (3+ games), else last season + this
            "targets_pg": per_game(games, self.season, "targets"),
            "carries_pg": per_game(games, self.season, "carries"),
            "team": games[-1]["team"] if games else "",
            "name": games[-1].get("player_display_name") if games else "",
        }


def load_schedule():
    return fetch_csv("https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv",
                     "games.csv")


def find_game(schedule, home, away, commence):
    day = parse_iso(commence).astimezone(LOCAL_TZ).date().isoformat()
    for g in schedule:
        if g.get("home_team") == home and g.get("away_team") == away and g.get("gameday") == day:
            return g
    return None


ESPN_INJURIES = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries"
ESPN_FEED_MIN = 60  # a smaller feed is almost surely a bad fetch


def espn_injuries():
    """{team: {name_key: status}} from ESPN's NFL injury report (unofficial, free), or None if it
    couldn't be read. Anyone on it (Questionable, Doubtful, Out, IR...) counts as listed."""
    try:
        req = urllib.request.Request(ESPN_INJURIES, headers={"User-Agent": "nfl-props-alerts/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            feed = json.loads(resp.read().decode("utf-8")).get("injuries", [])
    except Exception as e:
        print(f"Couldn't load ESPN injuries ({e}); using nflverse's report only.")
        return None
    if sum(len(t.get("injuries", [])) for t in feed) < ESPN_FEED_MIN:
        print("ESPN injury feed looks incomplete; using nflverse's report only.")
        return None
    out = {}
    for team in feed:
        ab = TEAM_ABBR.get((team.get("displayName") or "").lower())
        if not ab:
            continue
        for inj in team.get("injuries", []):
            ath = inj.get("athlete") or {}
            status = (inj.get("status") or "").strip()
            if not status or status.lower() == "active":
                continue
            name = ath.get("displayName") or f"{ath.get('firstName', '')} {ath.get('lastName', '')}"
            out.setdefault(ab, {})[name_key(name)] = status
    print(f"ESPN injuries: {sum(len(v) for v in out.values())} players listed on {len(out)} teams")
    return out


def injury_book(state, now):
    """ESPN's list, with blinks smoothed out (NHL lesson: its caches disagree, so players flicker
    on and off). A new listing counts once it's been seen in fetches at least INJURY_CONFIRM
    apart; a player counts as off the list only after INJURY_CLEAR without being seen in a good
    fetch. Fetched every run (free)."""
    book = state.setdefault("injury_book", {})  # "TEAM|namekey" -> {status, first, last}
    feed = espn_injuries()
    if feed is not None:
        seeding = "injury_fetch" not in state  # very first look: nothing is news
        for team, players in feed.items():
            for key, status in players.items():
                k = f"{team}|{key}"
                if k not in book:
                    book[k] = {"first": iso(now - INJURY_CONFIRM) if seeding else iso(now)}
                book[k].update(status=status, last=iso(now))
        state["injury_fetch"] = iso(now)
    good = parse_iso(state["injury_fetch"]) if state.get("injury_fetch") else None
    out = {}
    for k, v in list(book.items()):
        gone_for = (good - parse_iso(v["last"])) if good else timedelta(0)
        if gone_for >= INJURY_CLEAR:
            del book[k]  # off the list for good
            continue
        # confirmed = seen in good fetches at least INJURY_CONFIRM apart (one blink isn't enough)
        if parse_iso(v["last"]) - parse_iso(v["first"]) >= INJURY_CONFIRM:
            team, key = k.split("|", 1)
            out.setdefault(team, {})[key] = v["status"]
    return out


def nflverse_injuries(season, week):
    """{player_id: status} from nflverse's weekly report (can lag a day)."""
    rows = fetch_csv(f"https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.csv",
                     f"injuries_{season}.csv")
    out = {}
    for r in rows:
        if str(r.get("week")) == str(week) and r.get("game_type", "REG") == "REG" and r.get("report_status"):
            out[r.get("gsis_id")] = r["report_status"]
    return out


class Injuries:
    """Who's listed hurt, from ESPN (fresh) plus nflverse (backup)."""

    def __init__(self, espn, nflverse_by_id):
        self.espn = espn or {}
        self.nv = nflverse_by_id or {}

    def status(self, pid, name, team):
        return self.espn.get(team, {}).get(name_key(name)) or self.nv.get(pid, "")


def key_players(logs, team):
    """The team's current starting QB (most attempts in its latest game), top receiver (most
    targets over its last 3 games) and top running back (most carries over its last 3 games)."""
    rows = [r for r in logs.rows if r["team"] == team and r["_season"] == logs.season]
    weeks = sorted({r["_week"] for r in rows})
    if not weeks:
        return []
    last, last3 = weeks[-1], set(weeks[-3:])
    out = []
    qbs = [r for r in rows if r["_week"] == last and r.get("position") == "QB"]
    if qbs:
        q = max(qbs, key=lambda r: num(r.get("attempts")))
        if num(q.get("attempts")) >= 10:
            out.append((q["player_id"], q["player_display_name"], "QB"))
    for pos, col, role in ((("WR", "TE"), "targets", "WR1"), (("RB",), "carries", "RB1")):
        tot = {}
        for r in rows:
            if r["_week"] in last3 and r.get("position") in pos:
                tot.setdefault((r["player_id"], r["player_display_name"]), 0.0)
                tot[(r["player_id"], r["player_display_name"])] += num(r.get(col))
        if tot:
            (pid, name), _ = max(tot.items(), key=lambda kv: kv[1])
            out.append((pid, name, role))
    return out


def top_players(logs, team):
    """Owner Nov 29 ("I like top players to play and hit… not secondary or third"): the team's
    starting QB, lead RB, top three pass catchers (WR/TE by targets) and kicker, by use over the
    team's last 3 games. Backtest (2026, ~80% lines from each player's own history): pass
    catchers ranked 1-3 hit 2-4 pts under their history, 4th or lower 13 pts under (n=677);
    RB1 4 under, RB2 7, RB3 8, RB4+ 15."""
    rows = [r for r in logs.rows if r["team"] == team and r["_season"] == logs.season]
    weeks = sorted({r["_week"] for r in rows})
    last3 = set(weeks[-3:])
    out = set()
    for pos, col, n in ((("QB",), "attempts", 1), (("RB",), "carries", 1),
                        (("WR", "TE"), "targets", 3), (("K",), "fg_att", 1)):
        tot = {}
        for r in rows:
            if r["_week"] in last3 and r.get("position") in pos:
                tot[r["player_id"]] = tot.get(r["player_id"], 0.0) + num(r.get(col)) + (
                    num(r.get("pat_att")) if col == "fg_att" else 0)
        out |= set(sorted(tot, key=lambda k: -tot[k])[:n])
    return out


def blocked_teams(logs, teams, injuries):
    """{team: 'QB'/'WR1'/'RB1'} for teams with a key player listed hurt (owner Nov 29: skip that
    team's legs, since its game logs come from games with him)."""
    out = {}
    for t in teams:
        for pid, name, role in key_players(logs, t):
            if injuries.status(pid, name, t):
                out.setdefault(t, role)
    return out


# ---------- picking legs ----------

def judge(legs, logs, teams, spread_for, injuries, blocked, tops=None):
    """Score every line on the board; return the ones worth alerting, best first, the ticket
    pool, the players we couldn't match, and the legs skipped for injuries (kept for grading)."""
    best = {}  # (player_id, stat) -> best leg for that player/stat
    skipped = {}  # same, for legs that would have alerted but were skipped
    pool = []  # every book's price that beats the estimate, for building tickets
    unmatched = set()
    for (odds_name, stat, threshold), books in legs.items():
        pid = logs.find(odds_name, teams)
        if not pid:
            unmatched.add(odds_name)
            continue
        rec = logs.record(pid, stat, threshold)
        status = injuries.status(pid, rec["name"], rec["team"])
        skip = ("player listed " + status.lower()) if status else (
            f"{blocked[rec['team']]} listed hurt" if rec["team"] in blocked else "")
        if not skip and tops is not None and pid not in tops:
            skip = "not a top player"
        if rec["games"] < MIN_GAMES:
            continue
        # best price across the books (the longest one pays more)
        book, info = max(books.items(), key=lambda kv: kv[1]["price"])
        price = info["price"]
        need = needs(price)
        est = (rec["hits"] + PRIOR_GAMES * need) / (rec["games"] + PRIOR_GAMES)
        edge = est - need
        flags = []
        team = rec["team"]
        if stat in BIG_DOG_STATS and spread_for.get(team) is not None and spread_for[team] <= -BIG_DOG:
            flags.append("⚠️ big underdog")
        # Ticket pool: the same estimate against each book's own price.
        for b, v in books.items():
            if not skip and min(PRICE_MIN, TICKET_LEG_MIN) <= v["price"] <= FUN_PRICE_MAX \
                    and est - needs(v["price"]) >= EDGE:
                pool.append(dict(rec, player_id=pid, stat=stat, threshold=threshold, book=b,
                                 price=v["price"], link=v.get("link"), needs=needs(v["price"]),
                                 est=est, edge=est - needs(v["price"]), flags=flags,
                                 odds_name=odds_name))
        if not (PRICE_MIN <= price <= PRICE_MAX):
            continue  # the edge test for anchors happens in anchors_from(), with the honest estimate
        leg = dict(rec, player_id=pid, stat=stat, threshold=threshold, book=book, price=price,
                   link=info.get("link"), needs=need, est=est, edge=edge, flags=flags,
                   other={b: v["price"] for b, v in books.items() if b != book}, skip=skip,
                   books=books, odds_name=odds_name)
        k = (pid, stat, threshold)  # every qualifying line; anchors_from() keeps one per player
        target = skipped if skip else best
        if k not in target or leg["edge"] > target[k]["edge"]:
            target[k] = leg
    ranked = sorted(best.values(), key=lambda l: (-l["edge"], -l["est"]))
    return ranked, unmatched, pool, sorted(skipped.values(), key=lambda l: -l["edge"])


def leg_title(leg):
    words = STAT_WORDS[leg["stat"]]
    return f"{last_name(leg['name'])} ({show_team(leg['team'])}) {leg['threshold']}+ {words}"


def leg_lines(leg):
    short = BOOK_SHORT.get(leg["book"], leg["book"])
    price = f"{leg['price']:+d}"
    first = f"{leg_title(leg)} · {link(f'{short} {price}', leg['link'])}"
    if leg["flags"]:
        first += " " + " ".join(leg["flags"])
    second = (f"   {leg['hits']}/{leg['games']} · this yr {leg['season_hits']}/{leg['season_games']}"
              f" · L5 {leg['l5_hits']}/{leg['l5_games']} · {pct(leg['est'])} vs needs {pct(leg['needs'])}")
    return first + "\n" + second


def best_ticket(cands, n_games, lo, hi, used, sizes=(2, 3)):
    """Highest-win-chance ticket (sizes = how many legs) from one book, paying between lo and hi
    (decimal odds), with no player already on another ticket. Legs come from different games
    unless the batch is a single game."""
    best = None
    by_book = {}
    for leg in cands:
        if leg["player_id"] not in used:
            by_book.setdefault(leg["book"], []).append(leg)
    for book, legs in by_book.items():
        legs = sorted(legs, key=lambda l: -l["est"])[:40 if max(sizes) <= 3 else 25]
        for size in sizes:
            if 1 < n_games < size:
                continue
            for combo in combinations(legs, size):
                if len({l["player_id"] for l in combo}) < size:
                    continue
                if n_games > 1 and len({l["game"] for l in combo}) < size:
                    continue
                dec = math.prod(decimal(l["price"]) for l in combo)
                if not (lo <= dec <= hi):
                    continue
                win = math.prod(l["est"] for l in combo)
                key = (win, sum(l["edge"] for l in combo))
                if best is None or key > best[0]:
                    best = (key, book, combo, dec, win)
    return best


def build_tickets(pool, n_games):
    """TICKETS regular tickets (+TICKET_MIN to +TICKET_MAX), then one fun ticket (FUN_MIN+).
    No player appears on two tickets, so one miss only sinks one ticket."""
    used, out = set(), []
    # Owner Nov 29: ticket legs should be near-locks (record 90%+), 2-3 legs, any payout.
    regular = [l for l in pool if TICKET_LEG_MIN <= l["price"] <= PRICE_MAX
               and l["games"] and l["hits"] / l["games"] >= LEG_HIT_MIN]
    lo = decimal(TICKET_MIN) if TICKET_MIN is not None else 1.0
    for _ in range(TICKETS):
        t = best_ticket(regular, n_games, lo, decimal(TICKET_MAX) + 0.2, used)
        if not t:
            break
        out.append(("regular",) + t[1:])
        used |= {l["player_id"] for l in t[2]}
    if FUN_MIN > 0:
        # Owner Nov 29: the fun ticket has 3 legs minimum (up to 4).
        fun = [l for l in pool if l["price"] >= -500 and (not FUN_BOOK or l["book"] == FUN_BOOK)]
        print(f"Fun ticket pool: {len(fun)} legs")
        for l in sorted(fun, key=lambda l: -l["est"])[:15]:
            print(f"  {l['name']} {l['threshold']}+ {l['stat']} {l['book']} {l['price']} "
                  f"rec {l['hits']}/{l['games']} est {l['est']:.2f} needs {l['needs']:.2f}")
        t = best_ticket(fun, n_games, decimal(FUN_MIN), 1e9, used, sizes=(3, 4))
        if t:
            out.append(("fun",) + t[1:])
            print("Fun ticket:", [(l["name"], l["threshold"], l["stat"], l["price"]) for l in t[2]],
                  f"pays {american(t[3])} wins {t[4]:.2f}")
        else:
            print("No fun ticket fits.")
    return out


def multi_link(book, legs):
    """One link that puts every leg on the slip (FanDuel and DraftKings both take several)."""
    urls = [l.get("link") for l in legs]
    if not all(urls):
        return None
    if book == "fanduel":
        params = []
        for i, u in enumerate(urls):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
            if not (q.get("marketId") and q.get("selectionId")):
                return None
            params += [(f"marketId[{i}]", q["marketId"][0]), (f"selectionId[{i}]", q["selectionId"][0])]
        return "https://sportsbook.fanduel.com/addToBetslip?" + urllib.parse.urlencode(params)
    if book == "draftkings":
        outs = []
        for u in urls:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
            if not q.get("outcomes"):
                return None
            outs.append(q["outcomes"][0])
        return "https://sportsbook.draftkings.com/?outcomes=" + urllib.parse.quote("+".join(outs), safe="+")
    return None


def ticket_message(batch_label, n, kind, book, legs, dec, win, n_games):
    short = BOOK_SHORT.get(book, book)
    name = "Fun ticket 🎲" if kind == "fun" else f"Ticket {n}"
    lines = [f"{batch_label} · {ul(name)} · {short} · pays about {american(dec)} · wins about {pct(win)}"]
    for l in legs:
        lines.append(f"• {link(leg_title(l), l.get('link'))} {l['price']:+d}"
                     + (" " + " ".join(l["flags"]) if l["flags"] else ""))
    all_url = multi_link(book, legs)
    if all_url:
        lines.append(link("➕ Add all to slip", all_url))
    if n_games == 1:
        lines.append("Same game: the book prices it as a same-game parlay, so it pays less than this.")
    return "\n".join(lines)


# What anchor-like lines really hit (Dec 8 backtest, 2026 wk 5-13, top players, record ≥85%,
# line ≤55% of his season average): receptions 87.7% (n=269), receiving yds 83.1% (438),
# rushing yds 84.6% (162), kicking pts 87.3% (110); carries (22) and passing yds (12) too few
# to trust, so they use the overall 85.5% (n=1,013). A raw record overstates this by ~5-7 pts.
CALIBRATED = {"receptions": 0.877, "receiving_yards": 0.831, "rushing_yards": 0.846,
              "kicking_points": 0.873, "carries": 0.855, "passing_yards": 0.855}
CUSHION = float(env("CUSHION", "55")) / 100  # line must be ≤ this share of his season average
# With the honest estimate, a 2-point edge is enough: replaying the first 28 anchors, cushion +
# edge ≥2 kept 14 (11-3); edge ≥5 kept only 5.
ANCHOR_EDGE = float(env("ANCHOR_EDGE", "0")) / 100
# Dec 13 (owner: "Yes show me fairly priced legs"): edge 0 = the honest estimate only has to
# match the price. Legs under a 2-pt edge are tagged "fair price" in the list.
FAIR_TAG_EDGE = 0.02
# Dec 8 (owner: "I want high consistency"): anchor types that hit too rarely in the backtest even
# with the cushion: TE receiving yds 80.7% (n=114), RB receiving yds 76.0% (50), QB rushing yds
# 71.4% (42). Kept: RB carries 95.5%, RB rush yds 89.2%, WR catches 88.8%, K 87.3%, TE catches
# 86.8%, RB catches 86.6%, WR rec yds 85.4%; QB pass yds (n=12) kept and watched.
DROPPED_TYPES = {("TE", "receiving_yards"), ("RB", "receiving_yards"), ("QB", "rushing_yards")}
# Dec 13 (owner: "I want guys that always get the ball"; Kupp at 3.4 targets/g was a Seattle
# top-3 option). Backtest with the cushion: WR/TE under 5 targets/g hit 81.6% (n=38) vs 87.5% at
# 5+ (n=464); RB catches under 3 targets/g 75% (8) vs 88-90% at 3+; RBs under 10 carries/g 80% (5).
MIN_TARGETS = float(env("MIN_TARGETS", "5"))       # WR/TE anchors
MIN_RB_TARGETS = float(env("MIN_RB_TARGETS", "3"))  # RB catches anchors
MIN_CARRIES = float(env("MIN_CARRIES", "10"))       # RB rushing yards / carries anchors


def anchor_reason(l):
    """Why a leg isn't an anchor ('' = it is), checked in the same order as anchors_from()."""
    if not l["games"] or l["hits"] / l["games"] < ANCHOR_HIT_MIN:
        return "record under 85%"
    if (l.get("position"), l["stat"]) in DROPPED_TYPES:
        return "dropped type"
    pos = l.get("position")
    if pos in ("WR", "TE") and l.get("targets_pg", 0) < MIN_TARGETS:
        return "under 5 targets/g"
    if pos == "RB" and l["stat"] == "receptions" and l.get("targets_pg", 0) < MIN_RB_TARGETS:
        return "RB under 3 targets/g"
    if pos == "RB" and l["stat"] in ("rushing_yards", "carries") and l.get("carries_pg", 0) < MIN_CARRIES:
        return "RB under 10 carries/g"
    avg = l["season_avg"] if l["season_games"] >= 3 else l["avg"]
    if not avg or l["threshold"] > CUSHION * avg:
        return "line over 55% of avg"
    if not (PRICE_MIN <= l["price"] <= PRICE_MAX):
        return "price shorter than -500" if l["price"] < PRICE_MIN else "price longer than -150"
    cal = CALIBRATED.get(l["stat"], 0.855)
    est = (cal * l["games"] + PRIOR_GAMES * l["needs"]) / (l["games"] + PRIOR_GAMES)
    if est - l["needs"] < ANCHOR_EDGE:
        return "price too short for its real chance"
    return ""


def diagnose(now):
    """Manual run (input diagnose): for TEAMS' next game, every top-player line on the board and
    the first anchor rule it fails. Log only."""
    events, _ = api_get(f"/sports/{SPORT}/events", {"dateFormat": "iso"})
    season = season_of(now)
    logs = Logs(season)
    schedule = load_schedule()
    seen = set()
    for ev in sorted(events or [], key=lambda e: e["commence_time"]):
        if parse_iso(ev["commence_time"]) <= now or not wanted(ev["home_team"], ev["away_team"]):
            continue
        pair = frozenset((ev["home_team"], ev["away_team"]))
        if pair & seen:
            continue
        seen |= pair
        home = TEAM_ABBR.get(ev["home_team"].lower(), ev["home_team"])
        away = TEAM_ABBR.get(ev["away_team"].lower(), ev["away_team"])
        data, _ = api_get(f"/sports/{SPORT}/events/{ev['id']}/odds", {
            "bookmakers": ",".join(BOOKS), "markets": ",".join(MARKETS), "oddsFormat": "american",
            "dateFormat": "iso", "includeLinks": "true"})
        legs = extract_legs(data)
        tops = top_players(logs, home) | top_players(logs, away)
        reasons, rows = {}, []
        for (odds_name, stat, thr), books in legs.items():
            pid = logs.find(odds_name, {home, away})
            if not pid:
                reasons["not matched"] = reasons.get("not matched", 0) + 1
                continue
            rec = logs.record(pid, stat, thr)
            if pid not in tops:
                why = "not a top player"
            elif rec["games"] < MIN_GAMES:
                why = "too few games"
            else:
                book, info = max(books.items(), key=lambda kv: kv[1]["price"])
                leg = dict(rec, stat=stat, threshold=thr, price=info["price"], needs=needs(info["price"]))
                why = anchor_reason(leg) or "ANCHOR"
                avg = rec["season_avg"] if rec["season_games"] >= 3 else rec["avg"]
                rows.append((why, rec["name"], thr, stat, info["price"], f"{rec['hits']}/{rec['games']}",
                             f"line {thr / avg:.0%} of avg" if avg else "",
                             f"FD {(books.get('fanduel') or {}).get('price', '-')}",
                             f"DK {(books.get('draftkings') or {}).get('price', '-')}"))
            reasons[why] = reasons.get(why, 0) + 1
        print(f"== {away}@{home}: {len(legs)} lines")
        for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print(f"   {v:4}  {k}")
        print("   Top-player lines, closest to qualifying (record 85%+):")
        for r in sorted(rows, key=lambda r: r[0]):
            if r[0] not in ("record under 85%",) or r[3] in ("carries", "kicking_points"):
                print("    ", r)


def what_if(now, at):
    """Manual run (input whatif_at = ISO time): rebuild TEAMS' anchors from the Odds API's saved
    pre-game snapshot at that time (historical endpoints, ~10 credits per market per game) with
    today's rules. Log only."""
    hist, _ = api_get(f"/historical/sports/{SPORT}/events", {"date": at, "dateFormat": "iso"})
    events = (hist or {}).get("data", [])
    season = season_of(now)
    logs = Logs(season)
    schedule = load_schedule()
    espn = espn_injuries()
    nv = {}
    for ev in sorted(events, key=lambda e: e["commence_time"]):
        if not wanted(ev["home_team"], ev["away_team"]) or parse_iso(ev["commence_time"]) <= parse_iso(at):
            continue
        home = TEAM_ABBR.get(ev["home_team"].lower(), ev["home_team"])
        away = TEAM_ABBR.get(ev["away_team"].lower(), ev["away_team"])
        snap, left = api_get(f"/historical/sports/{SPORT}/events/{ev['id']}/odds", {
            "date": at, "bookmakers": ",".join(BOOKS), "markets": ",".join(MARKETS),
            "oddsFormat": "american", "dateFormat": "iso", "includeLinks": "true"})
        legs = extract_legs((snap or {}).get("data"))
        game = find_game(schedule, home, away, ev["commence_time"]) or {}
        week = game.get("week")
        if week not in nv:
            nv[week] = nflverse_injuries(season, week) if week else {}
        injuries = Injuries(espn, nv[week])
        blocked = blocked_teams(logs, (home, away), injuries)
        tops = top_players(logs, home) | top_players(logs, away)
        ranked, _, _, _ = judge(legs, logs, {home, away}, {}, injuries, blocked, tops)
        anchors = anchors_from(ranked)
        print(f"== {away}@{home} at {at}: {len(legs)} lines, {len(anchors)} anchors, blocked {sorted(blocked)} (credits left {left})")
        for i, l in enumerate(anchors):
            print("   " + plain(anchor_lines(i + 1, l)).replace("\n", " | "))


def anchors_from(legs):
    """Owner Nov 29 ("keep the bar high for anchors"): record ≥ ANCHOR_HIT_MIN, price between
    PRICE_MIN and PRICE_MAX at the better book, still EDGE under our estimate. One per player
    (his best chance), best chance first.
    Dec 8 (anchors 18-10 vs 85% expected; owner approved): the line must be ≤ CUSHION (55%) of
    his season average, and the estimate uses CALIBRATED (what such lines really hit) pulled
    toward the price, instead of his raw record."""
    best = {}
    for l in legs:
        if not l["games"] or l["hits"] / l["games"] < ANCHOR_HIT_MIN:
            continue
        if (l.get("position"), l["stat"]) in DROPPED_TYPES:
            continue
        pos = l.get("position")
        if pos in ("WR", "TE") and l.get("targets_pg", 0) < MIN_TARGETS:
            continue
        if pos == "RB" and l["stat"] == "receptions" and l.get("targets_pg", 0) < MIN_RB_TARGETS:
            continue
        if pos == "RB" and l["stat"] in ("rushing_yards", "carries") and l.get("carries_pg", 0) < MIN_CARRIES:
            continue
        avg = l["season_avg"] if l["season_games"] >= 3 else l["avg"]
        if not avg or l["threshold"] > CUSHION * avg:
            continue
        cal = CALIBRATED.get(l["stat"], 0.855)
        l = dict(l, est=(cal * l["games"] + PRIOR_GAMES * l["needs"]) / (l["games"] + PRIOR_GAMES))
        l["edge"] = l["est"] - l["needs"]
        if not (PRICE_MIN <= l["price"] <= PRICE_MAX) or l["edge"] < ANCHOR_EDGE:
            continue
        if l["player_id"] not in best or (l["est"], l["edge"]) > (best[l["player_id"]]["est"], best[l["player_id"]]["edge"]):
            best[l["player_id"]] = l
    return sorted(best.values(), key=lambda l: (-l["est"], -l["edge"]))


def all_links(legs):
    """Dec 13 (owner): under each kickoff time, 'DK All - FD All', each a link that loads every
    anchor in that slot into that book's betslip. Same format as his shots bot (Dec 12):
    DK joins outcome ids with '+' (?outcomes=id1+id2), FD numbers the pairs
    (addToBetslip?marketId[0]=…&selectionId[0]=…). A leg with no link at that book is left out."""
    dk, fd = [], []
    for l in legs:
        books = l.get("books") or {}
        u = (books.get("draftkings") or {}).get("link") or ""
        out = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("outcomes")
        if out:
            dk.append(urllib.parse.quote(out[0], safe=""))
        q = urllib.parse.parse_qs(urllib.parse.urlparse((books.get("fanduel") or {}).get("link") or "").query)
        if q.get("marketId") and q.get("selectionId"):
            fd.append((q["marketId"][0], q["selectionId"][0]))
    bits = []
    if dk:
        bits.append(link("DK All", "https://sportsbook.draftkings.com/?outcomes=" + "+".join(dk)))
    if fd:
        pairs = "&".join(f"marketId[{i}]={m}&selectionId[{i}]={sel}" for i, (m, sel) in enumerate(fd))
        bits.append(link("FD All", "https://sportsbook.fanduel.com/addToBetslip?" + pairs))
    return " - ".join(bits)


def anchor_lines(i, l):
    flags = (" " + " ".join(l["flags"])) if l["flags"] else ""
    if l.get("edge", 1) < FAIR_TAG_EDGE:
        flags += " · fair price"
    first = (f"{i}. {leg_title(l)} · {l['hits']}/{l['games']} · this yr {l['season_hits']}/{l['season_games']}"
             f" · L5 {l['l5_hits']}/{l['l5_games']} · {pct(l['est'])}{flags}")
    prices = []
    for b in ("fanduel", "draftkings"):
        info = l["books"].get(b)
        if b in BOOKS and info:
            prices.append(link(f"{BOOK_SHORT[b]} {info['price']:+d}", info.get("link")))
    return first + "\n   " + " · ".join(prices)


def leg_problem(l, logs, injuries, board):
    """Why an anchor/ticket leg is no longer safe, or None. board = extract_legs() for its game."""
    status = injuries.status(l["player_id"], l["name"], l["team"])
    if status:
        return f"listed {status.lower()}"
    if blocked_teams(logs, (l["team"],), injuries):
        return f"a key {show_team(l['team'])} player is listed hurt"
    if board is not None and l.get("odds_name") and not any(
            k[0] == l["odds_name"] and k[1] == l["stat"] for k in board):
        return "line pulled, he may be out"
    return None


def watch_anchors(state, picks, now, logs_cache, espn):
    """Owner Nov 29: after the morning list, tell him when an anchor changes. Every run until
    each game kicks off: injury lists (free) for the player and his team's key players. From
    CHECK_MINUTES before a batch's first kickoff (inactives come ~90 min before): also re-pull
    the anchors' lines (books pull props for players who won't play). Only ❌ messages."""
    live = [p for p in picks if not p.get("result") and not p.get("skip") and p.get("batch")
            and now < parse_iso(p["kickoff"])]
    if not live:
        return
    logs = logs_cache()
    season = season_of(now)
    nv, boards = {}, {}
    checks = state.setdefault("anchor_checks", {})
    dropped = state.setdefault("anchor_dropped", {})  # "event|player|stat" -> reason (already told)

    def name(r):
        return f"{last_name(r['player'])} ({show_team(r['team'])}) {r['threshold']}+ {STAT_WORDS[r['stat']]}"

    def key(r):
        return f"{r['event_id']}|{r['player_id']}|{r['stat']}"

    by_batch = {}
    for r in live:
        by_batch.setdefault(r["batch"], []).append(r)
    for batch, rows in sorted(by_batch.items()):
        in_window = now >= parse_iso(batch) - timedelta(minutes=CHECK_MINUTES)
        markets = {}
        for r in rows:
            markets.setdefault(r["event_id"], set()).add(next(k for k, v in MARKETS.items() if v[0] == r["stat"]))
        newly = []
        for r in rows:
            if key(r) in dropped:
                continue
            board = None
            if in_window:
                if r["event_id"] not in boards:
                    data, _ = api_get(f"/sports/{SPORT}/events/{r['event_id']}/odds", {
                        "bookmakers": ",".join(BOOKS), "markets": ",".join(sorted(markets[r["event_id"]])),
                        "oddsFormat": "american", "dateFormat": "iso"})
                    boards[r["event_id"]] = extract_legs(data) if data else None
                board = boards[r["event_id"]]
            week = r["game_id"].split("_")[1] if r.get("game_id", "").count("_") >= 3 else None
            if week not in nv:
                nv[week] = nflverse_injuries(season, int(week)) if week else {}
            leg = {"player_id": r["player_id"], "name": r["player"], "team": r["team"],
                   "stat": r["stat"], "odds_name": r.get("odds_name")}
            why = leg_problem(leg, logs, Injuries(espn, nv[week]), board)
            if why:
                newly.append((r, why))
                dropped[key(r)] = why
        # Owner Nov 29: no ✅ confirmations, only a ❌ when an anchor goes bad.
        label = fmt_time(batch, now)
        for r, why in newly:
            send_push(f"❌ {label} anchor {name(r)}: {why}. Swap it out, or cash out if it's on a ticket.")
    cutoff = iso(now - timedelta(days=3))
    state["anchor_checks"] = {k: v for k, v in checks.items() if k >= cutoff}
    live_keys = {key(r) for r in live}
    state["anchor_dropped"] = {k: v for k, v in dropped.items() if k in live_keys}


def final_check(state, tickets, now, logs_cache, espn):
    """About CHECK_MINUTES before each batch: re-pull the ticket legs' lines and the injury
    report. Only a ❌ when a ticket goes bad; nothing when all is well."""
    pending = {}
    for t in tickets:
        if t.get("result"):
            continue
        ko = parse_iso(t["kickoff"])
        if ko - timedelta(minutes=CHECK_MINUTES) <= now < ko:
            pending.setdefault(t["kickoff"], []).append(t)
    if not pending:
        return
    logs = logs_cache()
    nv = {}
    season = season_of(now)
    boards = {}  # event_id -> extract_legs()

    def board(event_id, markets):
        if event_id not in boards:
            data, _ = api_get(f"/sports/{SPORT}/events/{event_id}/odds", {
                "bookmakers": ",".join(BOOKS), "markets": ",".join(sorted(markets)),
                "oddsFormat": "american", "dateFormat": "iso"})
            boards[event_id] = extract_legs(data) if data else None
        return boards[event_id]

    checks = state.setdefault("checks", {})
    for kickoff, ts in sorted(pending.items()):
        markets_by_event = {}
        for t in ts:
            for l in ticket_legs(t):
                mk = next(k for k, v in MARKETS.items() if v[0] == l["stat"])
                markets_by_event.setdefault(l.get("event_id"), set()).add(mk)
        rec = checks.setdefault(kickoff, {"sent": False, "bad": []})
        if rec["sent"]:
            ts = [t for t in ts if t["ticket"] not in rec["bad"]]  # already ❌: stop spending credits
            if not ts:
                continue
        verdicts = {}
        for t in ts:
            book = {v: k for k, v in BOOK_SHORT.items()}.get(t["book"], t["book"])
            problems = []
            for l in ticket_legs(t):
                week = next((g["_week"] for g in logs.by_player.get(l["player_id"], []) if g["_season"] == season), None)
                if week not in nv:
                    nv[week] = nflverse_injuries(season, week) if week else {}
                inj = Injuries(espn, nv[week])
                status = inj.status(l["player_id"], l["name"], l["team"])
                if status:
                    problems.append(f"{last_name(l['name'])} ({show_team(l['team'])}) listed {status.lower()}")
                    continue
                if blocked_teams(logs, (l["team"],), inj):
                    problems.append(f"a key {show_team(l['team'])} player is listed hurt")
                    continue
                if l.get("event_id") and l.get("odds_name"):
                    b = board(l["event_id"], markets_by_event[l["event_id"]])
                    # Pulled = the book has no line at all left for him in that stat (an alt
                    # number moving or disappearing alone doesn't count).
                    if b is not None and not any(k[0] == l["odds_name"] and k[1] == l["stat"] and book in v
                                                 for k, v in b.items()):
                        problems.append(f"{last_name(l['name'])} ({show_team(l['team'])}) line pulled, he may be out")
            verdicts[t["ticket"]] = problems
        # Owner Nov 30: only a ❌ when something's wrong, never an "all good".
        label = fmt_time(kickoff, now)
        for t in ts:
            probs = verdicts[t["ticket"]]
            if probs and t["ticket"] not in rec["bad"]:
                name = "Fun ticket" if t["ticket"] == "fun" else f"Ticket {t['ticket'][1:]}"
                send_push(f"❌ {label} {name} ({t['book']} {t['price']}): {'; '.join(probs)}. "
                          f"Skip it, or cash out if you're in.")
                rec["bad"].append(t["ticket"])
        rec["sent"] = True
    cutoff = iso(now - timedelta(days=3))
    state["checks"] = {k: v for k, v in checks.items() if k >= cutoff}


def batches(games):
    """Group games whose kickoffs are within BATCH_MINUTES of the batch's first game."""
    out = []
    for g in sorted(games, key=lambda g: g["kickoff"]):
        if out and parse_iso(g["kickoff"]) - parse_iso(out[-1][0]["kickoff"]) <= timedelta(minutes=BATCH_MINUTES):
            out[-1].append(g)
        else:
            out.append([g])
    return out


# ---------- state + picks log ----------

def load_state():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    state.setdefault("alerted", {})
    state.setdefault("results_sent", [])
    state.setdefault("low_credit_warned", False)
    return state


def save_state(state):
    cutoff = iso(datetime.now(timezone.utc) - timedelta(days=21))
    state["alerted"] = {k: v for k, v in state["alerted"].items() if v.get("kickoff", "") >= cutoff}
    state["results_sent"] = state["results_sent"][-60:]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


def load_picks():
    if not os.path.exists(PICKS_FILE):
        return []
    with open(PICKS_FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_picks(rows):
    with open(PICKS_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=PICK_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_tickets():
    if not os.path.exists(TICKETS_FILE):
        return []
    with open(TICKETS_FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_tickets(rows):
    with open(TICKETS_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=TICKET_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def ticket_legs(t):
    """legs column: 'game_id|player_id|stat|threshold|name|team|event_id|odds_name' joined by ';'."""
    keys = ("game_id", "player_id", "stat", "threshold", "name", "team", "event_id", "odds_name")
    out = []
    for part in (t.get("legs") or "").split(";"):
        bits = part.split("|")
        if len(bits) >= 6:
            out.append(dict(zip(keys, bits)))
    return out


# ---------- grading ----------

EARLY_EXIT_SHARE = 0.35  # under this share of his team's offensive snaps…


def snap_shares(season):
    """{(game_id, name_key, team): offense share} and each player's shares by game, from nflverse."""
    rows = fetch_csv(f"https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_{season}.csv",
                     f"snap_counts_{season}.csv")
    out = {}
    for r in rows:
        if r.get("game_type", "REG") == "REG":
            out[(r["game_id"], name_key(r.get("player")), r.get("team"))] = num(r.get("offense_pct"))
    return out


def left_early(snaps, p):
    """…and under half his usual share = he left the game early (a top player plays most snaps)."""
    key = name_key(p["player"])
    share = snaps.get((p["game_id"], key, p["team"]))
    if share is None or share >= EARLY_EXIT_SHARE:
        return False
    usual = [v for (g, k, t), v in snaps.items() if k == key and t == p["team"] and g != p["game_id"]]
    return bool(usual) and share < 0.5 * (sum(usual) / len(usual))


def grade(picks, tickets, now, logs_cache):
    """Fill in actual/result for legs and tickets whose games are in nflverse's box scores.
    Returns the game dates that just finished grading."""
    due = [p for p in picks if not p.get("result")
           and parse_iso(p["kickoff"]) + timedelta(hours=GRADE_AFTER_HOURS) <= now]
    due_t = [t for t in tickets if not t.get("result")
             and parse_iso(t["kickoff"]) + timedelta(hours=GRADE_AFTER_HOURS) <= now]
    recent_losses = [p for p in picks if p.get("result") == "LOSS"
                     and parse_iso(p["kickoff"]) >= now - timedelta(days=10)]
    if not due and not due_t and not (recent_losses and now.minute < 15):  # exit re-check ~hourly
        return []
    logs = logs_cache()
    for t in due_t:
        legs = ticket_legs(t)
        if not all(l["game_id"] in logs.games_with_stats for l in legs):
            continue
        actuals, outcome = [], []
        for l in legs:
            row = next((g for g in logs.by_player.get(l["player_id"], []) if g["game_id"] == l["game_id"]), None)
            if row is None:
                actuals.append("-")
                outcome.append("VOID")
            else:
                v = num(row[l["stat"]])
                actuals.append(f"{v:g}")
                outcome.append("WIN" if v >= int(l["threshold"]) else "LOSS")
        t["actuals"] = ";".join(actuals)
        t["result"] = "LOSS" if "LOSS" in outcome else ("WIN" if "WIN" in outcome else "VOID")
    snaps = snap_shares(logs.season)
    for p in due:
        if p["game_id"] not in logs.games_with_stats:
            continue  # box score not posted yet
        row = next((g for g in logs.by_player.get(p["player_id"], []) if g["game_id"] == p["game_id"]), None)
        if row is None:
            p["result"] = "NO STATS"  # didn't play (book voids it) or had no stats at all
            continue
        actual = num(row[p["stat"]])
        p["actual"] = f"{actual:g}"
        p["result"] = "WIN" if actual >= int(p["threshold"]) else "LOSS"
    # Dec 8: a loss where he left early hurt is graded VOID, like DraftKings' Early Exit
    # (Jayden Daniels, 9 snaps). Snap counts can post after the box score, so recent losses are
    # re-checked for 10 days.
    for p in picks:
        if p.get("result") == "LOSS" and p["stat"] != "kicking_points" and \
                parse_iso(p["kickoff"]) >= now - timedelta(days=10) and left_early(snaps, p):
            p["result"] = "VOID"
            p["actual"] = f"{p['actual']} (left early)"
    finished = set()
    for d in {p["date"] for p in due} | {t["date"] for t in due_t}:
        if all(p.get("result") for p in picks if p["date"] == d) and \
                all(t.get("result") for t in tickets if t["date"] == d):
            finished.add(d)
    return sorted(finished)


def is_anchor(p):
    """Anchor rows have a batch; older rows (per-game alerts, skipped legs) don't count."""
    return bool(p.get("batch")) and not p.get("skip")


def results_message(picks, day):
    """Owner Nov 30: "I just want anchors" — no skipped-leg or ticket records."""
    rows = [p for p in picks if p["date"] == day and is_anchor(p)]
    if not rows:
        return None
    wins = sum(p["result"] == "WIN" for p in rows)
    losses = sum(p["result"] == "LOSS" for p in rows)
    label = datetime.strptime(day, "%Y-%m-%d").strftime("%a %b %-d")
    lines = [f"NFL anchors: {label} · {wins}-{losses}"]
    for p in rows:
        mark = {"WIN": "✅", "LOSS": "❌"}.get(p["result"], "➖")
        actual = p["actual"] if p["actual"] else "didn't play"
        if p["result"] == "VOID":
            actual += ", void"
        lines.append(f"{mark} {last_name(p['player'])} ({show_team(p['team'])}) {p['threshold']}+ {STAT_WORDS[p['stat']]}: {actual}")
    graded = [p for p in picks if is_anchor(p) and p["result"] in ("WIN", "LOSS")]
    if graded:
        w = sum(p["result"] == "WIN" for p in graded)
        expected = sum(float(p["est"]) for p in graded) / len(graded)
        lines.append(f"Anchors season: {w}-{len(graded) - w} ({pct(w / len(graded))}) · the numbers expected {pct(expected)}")
    return "\n".join(lines)


def due_today(start, now):
    """Owner Nov 29: the whole day's anchors on the morning of any game day."""
    local_now = now.astimezone(LOCAL_TZ)
    return start.astimezone(LOCAL_TZ).date() == local_now.date() and local_now.hour >= MORNING_HOUR


def wanted(home, away):
    if not TEAMS:
        return True
    names = {home.lower(), away.lower(), TEAM_ABBR.get(home.lower(), "").lower(),
             TEAM_ABBR.get(away.lower(), "").lower()}
    names |= {n.split()[-1] for n in (home.lower(), away.lower())}
    return any(t in names for t in TEAMS)


def run(state, now):
    picks = load_picks()
    tickets = load_tickets()
    cache = {}

    def logs_for(season):
        if season not in cache:
            cache[season] = Logs(season)
        return cache[season]

    # 1) grade finished games and send results
    grade(picks, tickets, now, lambda: logs_for(season_of(now)))
    # Results wait until MORNING_HOUR so nothing pings overnight (Nov 30: Sunday's came ~4 AM).
    if now.astimezone(LOCAL_TZ).hour >= MORNING_HOUR:
        for day in sorted({p["date"] for p in picks if is_anchor(p)}):
            if day in state["results_sent"]:
                continue
            day_rows = [p for p in picks if p["date"] == day and is_anchor(p)]
            if day_rows and all(p.get("result") for p in day_rows):
                msg = results_message(picks, day)
                if msg:
                    send_push(msg)
                state["results_sent"].append(day)
    save_picks(picks)
    save_tickets(tickets)

    # 2) watch anchors/tickets about to kick off (❌ only)
    espn = injury_book(state, now)  # every run, so blinks can be smoothed out
    watch_anchors(state, picks, now, lambda: logs_for(season_of(now)), espn)
    final_check(state, tickets, now, lambda: logs_for(season_of(now)), espn)

    # 3) find games to alert (listing events is free)
    events, _ = api_get(f"/sports/{SPORT}/events", {"dateFormat": "iso"})
    todo, forced_teams = [], set()
    for ev in sorted(events or [], key=lambda e: e["commence_time"]):
        start = parse_iso(ev["commence_time"])
        if start <= now or not wanted(ev["home_team"], ev["away_team"]):
            continue
        if FORCE:
            # Only each team's next game (not next week's too).
            pair = {ev["home_team"], ev["away_team"]}
            if pair & forced_teams:
                continue
            forced_teams |= pair
        elif ev["id"] in state["alerted"] or not due_today(start, now):
            continue
        todo.append(ev)
    if not todo:
        print("No games due for an alert.")
        return

    season = season_of(now)
    logs = logs_for(season)
    schedule = load_schedule()
    nv_by_week = {}
    by_game, remaining = [], None

    for ev in sorted(todo, key=lambda e: e["commence_time"]):
        home = TEAM_ABBR.get(ev["home_team"].lower(), ev["home_team"])
        away = TEAM_ABBR.get(ev["away_team"].lower(), ev["away_team"])
        data, remaining = api_get(f"/sports/{SPORT}/events/{ev['id']}/odds", {
            "bookmakers": ",".join(BOOKS), "markets": ",".join(MARKETS), "oddsFormat": "american",
            "dateFormat": "iso", "includeLinks": "true"})
        legs = extract_legs(data)
        if not legs:
            print(f"{away}@{home}: no alt lines posted yet; will check next run.")
            continue
        game = find_game(schedule, home, away, ev["commence_time"]) or {}
        spread_for, header_bits = {}, []
        try:
            sp = float(game.get("spread_line") or "nan")  # + = home favored
            if not math.isnan(sp):
                spread_for = {home: sp, away: -sp}
                fav = home if sp > 0 else away
                header_bits.append(f"{show_team(fav)} -{abs(sp):g}" if sp else "pick'em")
            if game.get("total_line"):
                header_bits.append(f"total {float(game['total_line']):g}")
            if game.get("roof") == "outdoors":
                header_bits.append("outdoors (check wind)")
        except ValueError:
            pass
        week = game.get("week")
        if week and week not in nv_by_week:
            nv_by_week[week] = nflverse_injuries(season, week)
        injuries = Injuries(espn, nv_by_week.get(week, {}))
        blocked = blocked_teams(logs, (home, away), injuries)
        tops = (top_players(logs, home) | top_players(logs, away)) if TOP_ONLY else None
        ranked, unmatched, pool, skipped = judge(legs, logs, {home, away}, spread_for, injuries, blocked, tops)
        for leg in pool:
            leg["game"] = ev["id"]
            leg["game_id"] = game.get("game_id", "")
        anchors = anchors_from(ranked)
        skipped_anchors = anchors_from(skipped)
        blocked_note = [show_team(t) for t in sorted(blocked)]
        if unmatched:
            print(f"Not matched to game logs: {', '.join(sorted(unmatched))}")
        print(f"{away}@{home}: {len(anchors)} anchors ({len(skipped_anchors)} skipped)")
        by_game.append({"kickoff": ev["commence_time"], "pool": pool, "anchors": anchors,
                        "skipped": skipped_anchors, "blocked": blocked_note, "event": ev,
                        "game": game, "label": f"{show_team(away)}@{show_team(home)}"})
        state["alerted"][ev["id"]] = {"kickoff": ev["commence_time"], "legs": len(anchors), "at": iso(now)}

    sections = []
    for batch in batches(by_game):
        kickoff = batch[0]["kickoff"]
        label = fmt_time(kickoff, now)
        all_anchors = sorted((l for g in batch for l in g["anchors"]), key=lambda l: (-l["est"], -l["edge"]))
        shown = all_anchors[:MAX_LEGS] if MAX_LEGS else all_anchors
        head = ul(f"{label} · {len(batch)} game{'s' if len(batch) > 1 else ''}")
        if shown:
            body = "\n".join(anchor_lines(i + 1, l) for i, l in enumerate(shown))
            if len(shown) > 1 and all_links(shown):
                body += "\n" + all_links(shown)
        else:
            body = "No anchors. Nothing cleared the bar."
        notes = []
        blocked_all = sorted({t for g in batch for t in g["blocked"]})
        if blocked_all:
            notes.append("Skipped (injury): all " + ", ".join(blocked_all) + " legs")
        hurt = len({l["player_id"] for g in batch for l in g["skipped"] if l["skip"].startswith("player listed")})
        if hurt:
            notes.append(f"{hurt} player{'s' if hurt > 1 else ''} listed hurt")
        sections.append(f"{head}\n{body}" + ("\n" + " · ".join(notes) if notes else ""))
        state.setdefault("anchor_checks", {}).pop(kickoff, None)
    if sections:
        local_day = parse_iso(by_game[0]["kickoff"]).astimezone(LOCAL_TZ)
        day_name, day_iso = local_day.strftime("%A"), local_day.date().isoformat()
        if state.get("day_sent") == day_iso and not FORCE:
            first = f"⚓ More {day_name} anchors (these lines just posted)"
        else:
            first = f"⚓ {day_name} anchors · tap a price to add it to that book's slip"
        state["day_sent"] = day_iso
        msg = first + "\n\n" + "\n\n".join(sections)
        if len(to_html(msg)) <= TG_LIMIT:
            send_push(msg)
        else:
            send_push(first)
            for sec in sections:
                send_push(sec)

    for batch in batches(by_game):
        kickoff = batch[0]["kickoff"]
        label = fmt_time(kickoff, now)
        all_anchors = sorted((l for g in batch for l in g["anchors"]), key=lambda l: (-l["est"], -l["edge"]))
        shown = all_anchors[:MAX_LEGS] if MAX_LEGS else all_anchors
        for g in batch:
            ev, game = g["event"], g["game"]
            day = parse_iso(ev["commence_time"]).astimezone(LOCAL_TZ).date().isoformat()
            # A forced re-run replaces this game's earlier (ungraded) legs instead of doubling them.
            picks[:] = [p for p in picks if p.get("result") or p["event_id"] != ev["id"]]
            for l in [a for a in shown if a in g["anchors"]]:  # Nov 30: skipped legs aren't tracked
                picks.append({
                    "date": day, "kickoff": ev["commence_time"], "event_id": ev["id"],
                    "game_id": game.get("game_id", ""), "game": g["label"], "player": l["name"],
                    "player_id": l["player_id"], "team": l["team"], "stat": l["stat"],
                    "threshold": l["threshold"], "book": BOOK_SHORT.get(l["book"], l["book"]),
                    "price": l["price"], "needs": f"{l['needs']:.3f}", "hits": l["hits"],
                    "games": l["games"], "season_hits": l["season_hits"],
                    "season_games": l["season_games"], "l5_hits": l["l5_hits"],
                    "est": f"{l['est']:.3f}", "edge": f"{l['edge']:.3f}", "flags": " ".join(l["flags"]),
                    "actual": "", "result": "", "skip": l.get("skip", ""), "odds_name": l["odds_name"],
                    "batch": kickoff,
                    "fd_price": (l["books"].get("fanduel") or {}).get("price", ""),
                    "dk_price": (l["books"].get("draftkings") or {}).get("price", "")})
        save_picks(picks)

    for batch in batches(by_game):
        kickoff = batch[0]["kickoff"]
        label = fmt_time(kickoff, now) + (" games" if len(batch) > 1 else "")
        pool = [l for g in batch for l in g["pool"]]
        made = build_tickets(pool, len(batch))
        if not made:
            continue
        n = 0
        day = parse_iso(kickoff).astimezone(LOCAL_TZ).date().isoformat()
        tickets[:] = [t for t in tickets if t.get("result") or t["kickoff"] != kickoff]  # re-run replaces
        state.get("checks", {}).pop(kickoff, None)
        for kind, book, legs_, dec, win in made:
            n += kind == "regular"
            send_push(ticket_message(label, n, kind, book, legs_, dec, win, len(batch)))
            tickets.append({
                "date": day, "batch": fmt_time(kickoff, now).split()[-1], "kickoff": kickoff,
                "ticket": "fun" if kind == "fun" else f"T{n}", "book": BOOK_SHORT.get(book, book),
                "price": american(dec), "win_est": f"{win:.3f}",
                "legs": ";".join(f"{l['game_id']}|{l['player_id']}|{l['stat']}|{l['threshold']}|{l['name']}|{l['team']}"
                                 f"|{l['game']}|{l['odds_name']}" for l in legs_),
                "actuals": "", "result": ""})
        save_tickets(tickets)

    if remaining is not None:
        print(f"Odds API credits left: {remaining}")
        if remaining < MIN_CREDITS and not state["low_credit_warned"]:
            send_push(f"Heads up: {remaining} Odds API credits left this month.")
            state["low_credit_warned"] = True
        elif remaining >= MIN_CREDITS:
            state["low_credit_warned"] = False


def compare_books(now):
    """Manual run (input compare): for TEAMS' next game, price every alt line at every US book
    the Odds API covers and print how often each book has the best price on lines DK or FD
    also offer, plus today's anchors book by book. Log only, no Telegram. ~12 credits a game."""
    events, _ = api_get(f"/sports/{SPORT}/events", {"dateFormat": "iso"})
    seen = set()
    for ev in sorted(events or [], key=lambda e: e["commence_time"]):
        if parse_iso(ev["commence_time"]) <= now or not wanted(ev["home_team"], ev["away_team"]):
            continue
        pair = frozenset((ev["home_team"], ev["away_team"]))
        if pair & seen:
            continue
        seen |= pair
        data, left = api_get(f"/sports/{SPORT}/events/{ev['id']}/odds", {
            "regions": "us,us2", "markets": ",".join(MARKETS), "oddsFormat": "american", "dateFormat": "iso"})
        board = {}  # (player, stat, threshold) -> {book: price}
        for bm in (data or {}).get("bookmakers", []):
            for m in bm.get("markets", []):
                stat = MARKETS.get(m.get("key"), (None,))[0]
                for o in m.get("outcomes", []):
                    if stat and (o.get("name") or "").lower() == "over" and o.get("point") is not None:
                        k = (o.get("description"), stat, math.floor(float(o["point"])) + 1)
                        board.setdefault(k, {})[bm["key"]] = int(round(o["price"]))
        books = sorted({b for v in board.values() for b in v})
        print(f"== {ev['away_team']} @ {ev['home_team']}: {len(board)} lines, books: {', '.join(books)} (credits left {left})")
        offered, best = {}, {}
        for k, v in board.items():
            if not ({"draftkings", "fanduel"} & set(v)) or len(v) < 3:
                continue
            top = max(v.values())
            for b, pr in v.items():
                offered[b] = offered.get(b, 0) + 1
                if pr == top:
                    best[b] = best.get(b, 0) + 1
        for b in sorted(offered, key=lambda b: -best.get(b, 0) / offered[b]):
            print(f"  {b:16} best or tied-best on {best.get(b, 0):3}/{offered[b]:3} lines ({best.get(b, 0) / offered[b]:.0%})")
        for p in load_picks():
            if p.get("event_id") == ev["id"] and is_anchor(p):
                k = (p.get("odds_name"), p["stat"], int(p["threshold"]))
                row = " · ".join(f"{b} {pr:+d}" for b, pr in sorted(board.get(k, {}).items(), key=lambda kv: -kv[1]))
                print(f"  ANCHOR {p['player']} {p['threshold']}+ {p['stat']}: {row}")


def main():
    if TEST_PUSH:
        send_push("NFL props bot is connected ✅")
        inj = espn_injuries()  # shows in the Actions log whether the injury feed reads OK
        if inj:
            sample = [(t, k, v) for t, d in sorted(inj.items()) for k, v in d.items()][:5]
            print("Sample:", sample)
        return
    if not ODDS_API_KEY:
        sys.exit("Missing ODDS_API_KEY.")
    now = datetime.now(timezone.utc)
    if env("WHATIF_AT", ""):
        what_if(now, env("WHATIF_AT", ""))
        return
    if env("DIAGNOSE", "false").lower() in ("1", "true", "yes"):
        diagnose(now)
        return
    if env("COMPARE", "false").lower() in ("1", "true", "yes"):
        compare_books(now)
        return
    state = load_state()
    try:
        run(state, now)
    except OddsDown as e:
        print(f"The Odds API is having trouble ({e}); saved progress, will try again next run.")
    finally:
        save_state(state)


if __name__ == "__main__":
    main()
