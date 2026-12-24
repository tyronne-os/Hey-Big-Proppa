"""
bet365 NHL odds via SportsGameOdds (licensed odds API) -> lake/gold/nhl/bet365_odds.csv
  python scripts/fetch_bet365_nhl.py [YYYYMMDD]        # default: today, America/Chicago

Why this source: ESPN only carries DraftKings. SportsGameOdds lists bookmakerID "bet365" with NHL game lines and
player props. bet365 is named on its Pro plan and above; the free tier's 9 books do NOT include bet365.

Key: the environment's network proxy injects the X-Api-Key header for api.sportsgameodds.com (saved once through
the secure credential form). The key is never stored in this repo or typed into chat. The placeholder below is
replaced by the proxy.
Cost: one "object" per game returned, so a daily NHL slate is about 10-16 objects.
Each row also carries the DraftKings price from the same response, so the two books can be compared side by side.
"""
import csv, gzip, json, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "lake" / "gold" / "nhl" / "bet365_odds.csv"
API = "https://api.sportsgameodds.com/v2/events"
BOOKS = "bet365,draftkings"
COLS = ["pulled_utc", "event_id", "starts_utc", "away", "home", "market", "player", "player_team", "side", "line",
        "bet365_price", "bet365_line", "draftkings_price", "draftkings_line", "fair_odds", "odd_id"]


def get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-Api-Key": "proxy-injected", "Accept-Encoding": "gzip", "User-Agent": "hey-big-proppa"})
    for k in range(3):
        try:
            raw = urllib.request.urlopen(req, timeout=60).read()
            return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SystemExit(f"SportsGameOdds refused the key ({e.code}). Save a key for api.sportsgameodds.com, "
                                 "and note bet365 needs the Pro plan or higher.")
            if e.code == 429: time.sleep(int(e.headers.get("Retry-After", "10")))
            else: raise
        except urllib.error.URLError:
            time.sleep(2 ** k)
    raise SystemExit("SportsGameOdds did not answer after 3 tries.")


def market_of(o: dict) -> str | None:
    s, ent, per, bt = o.get("statID"), o.get("statEntityID"), o.get("periodID"), o.get("betTypeID")
    if per != "game": return None
    if s == "points" and ent in ("home", "away") and bt == "ml": return "moneyline"
    if s == "points" and ent in ("home", "away") and bt == "sp": return "puck_line"
    if s == "points" and ent == "all" and bt == "ou": return "total"
    if ent in ("home", "away", "all"): return None
    if s == "shots_onGoal" and bt == "ou": return "sog"
    if s == "points" and bt in ("yn", "ou"): return "player_goals"      # anytime goal shows up as goals yes/no or o0.5
    return None


def team_name(t: dict) -> str:
    n = (t or {}).get("names") or {}
    return n.get("short") or n.get("medium") or n.get("long") or (t or {}).get("teamID", "")


def main(date: str):
    day = datetime.strptime(date, "%Y%m%d").replace(tzinfo=ZoneInfo("America/Chicago"))
    start, end = day.astimezone(timezone.utc), (day + timedelta(days=1, hours=6)).astimezone(timezone.utc)
    params = {"leagueID": "NHL", "oddsAvailable": "true", "bookmakerID": BOOKS, "includeAltLines": "true",
              "startsAfter": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "startsBefore": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 50}
    events, cursor = [], None
    while True:
        d = get({**params, **({"cursor": cursor} if cursor else {})})
        events += d.get("data", [])
        cursor = d.get("nextCursor")
        if not cursor: break
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, seen365 = [], 0
    for ev in events:
        teams = ev.get("teams", {}); players = ev.get("players", {}) or {}
        home, away = team_name(teams.get("home")), team_name(teams.get("away"))
        starts = (ev.get("status") or {}).get("startsAt", "")
        for oid, o in (ev.get("odds") or {}).items():
            mk = market_of(o)
            if not mk: continue
            bb = o.get("byBookmaker") or {}
            b, dk = bb.get("bet365") or {}, bb.get("draftkings") or {}
            if not b and not dk: continue
            if b: seen365 += 1
            ent = o.get("statEntityID"); pl = players.get(ent, {}) if mk in ("sog", "player_goals") else {}
            line = o.get("bookOverUnder") or o.get("bookSpread") or ""
            rows.append({"pulled_utc": now, "event_id": ev.get("eventID", ""), "starts_utc": starts, "away": away, "home": home,
                         "market": mk, "player": pl.get("name") or (f"{pl.get('firstName','')} {pl.get('lastName','')}".strip() if pl else ""),
                         "player_team": pl.get("teamID", ""), "side": o.get("sideID", ""), "line": line,
                         "bet365_price": b.get("odds", "") if b.get("available", True) else "",
                         "bet365_line": b.get("overUnder") or b.get("spread") or "",
                         "draftkings_price": dk.get("odds", "") if dk.get("available", True) else "",
                         "draftkings_line": dk.get("overUnder") or dk.get("spread") or "",
                         "fair_odds": o.get("fairOdds", ""), "odd_id": oid})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS); w.writeheader(); w.writerows(rows)
    print(f"{len(events)} NHL games, {len(rows)} priced markets, {seen365} with a bet365 price -> {OUT.relative_to(ROOT)}")
    if events and not seen365:
        print("No bet365 prices came back. Most likely the plan does not include bet365 (it is named on Pro and above), "
              "or bet365 has not posted these markets yet.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else datetime.now(ZoneInfo("America/Chicago")).strftime("%Y%m%d"))
