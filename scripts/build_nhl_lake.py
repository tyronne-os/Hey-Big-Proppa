"""
NHL data lake, three markets only: SHOTS ON GOAL, MONEYLINE, ANYTIME GOAL. Source: ESPN's public API, game one of the season to today.

  python scripts/build_nhl_lake.py                    # 2026-27 regular season from the first game to today
  python scripts/build_nhl_lake.py 2026-10-01 2026-12-15

Also runs fetch_hockeyref_skaters.py -> skater_season.csv (mandate, see CLAUDE.md).
Writes lake/gold/nhl/ (CSV, committed):
  games.csv         one row per game: teams, score, who won, overtime/shootout, DraftKings moneyline / puck line / total
  player_games.csv  one row per skater per game: TOI, goals, assists, shots on goal, plus the other box-score counts
  props_lines.csv   DraftKings lines ESPN carries for the three markets (shots-on-goal line and milestones, anytime goalscorer)
  _index.csv        row counts and the build window

Notes
  * ESPN's boxscore labels "S" = shots on goal; its "SOG" column is shootout goals, so it is stored as shootout_goals.
  * Player-prop prices are REAL DraftKings American odds from ESPN's propBets odds.american (price = current, open_price = opening).
    Shots totals come as two unlabeled items; side over/under is set by matching the milestone price (O 2.5 == 3+).
  * Rows are only written for games ESPN lists as final (player rows) or listed at all (games and props).
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import gzip
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "lake" / "gold" / "nhl"
SITE = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"
CORE = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl"
MARKETS = {"Total Shots on Goal": "sog_line", "Shots on Goal Milestones": "sog_milestone", "Anytime Goalscorer": "anytime_goal"}
SEASON_START = date(2026, 9, 28)        # earlier days are preseason; the filter below also checks season type 2


def get(url: str, tries: int = 4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "Mozilla/5.0"})
            body = urllib.request.urlopen(req, timeout=40).read()
            try:
                body = gzip.decompress(body)
            except OSError:
                pass
            return json.loads(body)
        except Exception:
            if k == tries - 1:
                return None
            time.sleep(1.5 * (k + 1))


def days(a: date, b: date):
    while a <= b:
        yield a
        a += timedelta(days=1)


def scoreboard(day: date) -> list[dict]:
    d = get(f"{SITE}/scoreboard?dates={day:%Y%m%d}&limit=300") or {}
    return d.get("events", [])


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def toi(v: str) -> float:
    try:
        m, s = str(v).split(":")
        return round(int(m) + int(s) / 60, 2)
    except ValueError:
        return 0.0


def game_rows(ev: dict, summary: dict | None) -> tuple[dict, list[dict]]:
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"] if c["homeAway"] == "home")
    away = next(c for c in comp["competitors"] if c["homeAway"] == "away")
    status = ev["status"]["type"]["name"]
    final = status == "STATUS_FINAL"
    detail = ev["status"]["type"].get("shortDetail", "")
    row = {"game_id": ev["id"], "date_utc": ev["date"], "season": ev["season"]["year"], "status": status,
           "away": away["team"]["abbreviation"], "home": home["team"]["abbreviation"],
           "away_score": away.get("score", "") if final else "", "home_score": home.get("score", "") if final else "",
           "winner": (home if home.get("winner") else away)["team"]["abbreviation"] if final and (home.get("winner") or away.get("winner")) else "",
           "ot_or_so": "SO" if "SO" in detail else "OT" if "OT" in detail else "" if final else "",
           "ml_book": "", "away_ml": "", "home_ml": "", "puck_line_home": "", "total": ""}
    pc = (summary or {}).get("pickcenter") or []
    odds = pc[0] if pc else ((comp.get("odds") or [None])[0])
    if odds:
        row.update(ml_book=(odds.get("provider") or {}).get("name", ""), away_ml=(odds.get("awayTeamOdds") or {}).get("moneyLine", ""),
                   home_ml=(odds.get("homeTeamOdds") or {}).get("moneyLine", ""), puck_line_home=odds.get("spread", ""), total=odds.get("overUnder", ""))
    players = []
    if final and summary:
        for tm in summary.get("boxscore", {}).get("players", []):
            ab = tm["team"]["abbreviation"]
            for grp in tm.get("statistics", []):
                if grp.get("name") == "goalies":
                    continue
                labels = grp["labels"]
                for a in grp["athletes"]:
                    s = dict(zip(labels, a["stats"]))
                    ath = a["athlete"]
                    players.append({"game_id": ev["id"], "date_utc": ev["date"], "team": ab, "opp": row["home"] if ab == row["away"] else row["away"],
                                    "home": int(ab == row["home"]), "athlete_id": ath["id"], "name": ath["displayName"],
                                    "pos": (ath.get("position") or {}).get("abbreviation", ""), "toi_min": toi(s.get("TOI")), "pp_toi_min": toi(s.get("PPTOI")),
                                    "goals": int(_f(s.get("G"))), "assists": int(_f(s.get("A"))), "shots_on_goal": int(_f(s.get("S"))),
                                    "shots_missed": int(_f(s.get("SM"))), "blocked_shots": int(_f(s.get("BS"))), "hits": int(_f(s.get("HT"))),
                                    "takeaways": int(_f(s.get("TK"))), "giveaways": int(_f(s.get("GV"))), "pim": int(_f(s.get("PIM"))),
                                    "plus_minus": int(_f(s.get("+/-"))), "shootout_goals": int(_f(s.get("SOG")))})
    return row, players


def prop_rows(event_id: str, names: dict[str, tuple[str, str]]) -> list[dict]:
    out = []
    page = 1
    while True:
        d = get(f"{CORE}/events/{event_id}/competitions/{event_id}/odds/100/propBets?lang=en&region=us&limit=1000&page={page}")
        if not d:
            break
        for i in d.get("items", []):
            kind = MARKETS.get(i["type"]["name"])
            if not kind or "athlete" not in i:
                continue
            aid = i["athlete"]["$ref"].split("/athletes/")[1].split("?")[0]
            nm, tm = names.get(aid, ("", ""))
            cur, opn = i.get("current", {}).get("target", {}), i.get("open", {}).get("target", {})
            am = ((i.get("odds") or {}).get("american") or {})
            out.append({"game_id": event_id, "athlete_id": aid, "name": nm, "team": tm, "market": kind,
                        "line": cur.get("value", ""), "line_display": cur.get("displayValue", ""), "open_line": opn.get("value", ""),
                        "price": am.get("value", ""), "open_price": am.get("open", ""), "side": "yes" if kind == "anytime_goal" else ("over" if kind == "sog_milestone" else ""),
                        "updated": i.get("lastUpdated", "")})
        if page >= int(d.get("pageCount", 1)):
            break
        page += 1
    label_sides(out)
    return out


def _num(p):
    try: return int(str(p).replace("+", ""))
    except ValueError: return None


def label_sides(rows: list[dict]):
    """ESPN lists the shots-on-goal total as two unlabeled items (over and under). The over is the one priced like the
    matching milestone (O 2.5 == 3+); the other is the under."""
    import math
    ms = {(r["athlete_id"], float(r["line"])): _num(r["price"]) for r in rows if r["market"] == "sog_milestone" and r["line"] != "" and _num(r["price"]) is not None}
    pairs: dict = {}
    for r in rows:
        if r["market"] == "sog_line": pairs.setdefault(r["athlete_id"], []).append(r)
    imp = lambda o: 100 / (o + 100) if o > 0 else -o / (-o + 100)
    for aid, rs in pairs.items():
        if len(rs) != 2 or any(_num(r["price"]) is None or r["line"] == "" for r in rs): continue
        ref = ms.get((aid, float(math.ceil(float(rs[0]["line"])))))
        if ref is None:   # no milestone: the over on a shots line is usually the higher-implied side only by chance, so leave unlabeled
            continue
        a, b = rs
        over = a if abs(imp(_num(a["price"])) - imp(ref)) <= abs(imp(_num(b["price"])) - imp(ref)) else b
        for r in rs: r["side"] = "over" if r is over else "under"


def write(path: Path, rows: list[dict], cols: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def main():
    start = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else SEASON_START
    end = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.today()
    t0 = time.time()
    with cf.ThreadPoolExecutor(10) as ex:
        evs = [e for day in ex.map(scoreboard, list(days(start, end))) for e in day]
    seen, events = set(), []
    for e in evs:
        if e["id"] not in seen and e.get("season", {}).get("type") == 2:
            seen.add(e["id"])
            events.append(e)
    events.sort(key=lambda e: e["date"])
    print(f"{len(events)} regular-season games {events[0]['date'][:10]} .. {events[-1]['date'][:10]}")

    def one(e):
        final = e["status"]["type"]["name"] == "STATUS_FINAL"
        summ = get(f"{SITE}/summary?event={e['id']}") if (final or e["status"]["type"]["name"] == "STATUS_SCHEDULED") else None
        g, pl = game_rows(e, summ)
        names = {p["athlete_id"]: (p["name"], p["team"]) for p in pl}
        if not names and summ:                                     # scheduled game: names from the rosters ESPN lists on the summary
            for tm in summ.get("boxscore", {}).get("players", []):
                for grp in tm.get("statistics", []):
                    for a in grp.get("athletes", []):
                        names[a["athlete"]["id"]] = (a["athlete"]["displayName"], tm["team"]["abbreviation"])
        props = prop_rows(e["id"], names)
        for p in props:
            if not p["name"]:
                a = get(f"https://site.api.espn.com/apis/common/v3/sports/hockey/nhl/athletes/{p['athlete_id']}") or {}
                at = a.get("athlete", {})
                p["name"] = at.get("displayName", "")
                p["team"] = (at.get("team") or {}).get("abbreviation", "")
        return g, pl, props

    games, players, props = [], [], []
    with cf.ThreadPoolExecutor(10) as ex:
        for k, (g, pl, pr) in enumerate(ex.map(one, events), 1):
            games.append(g)
            players += pl
            props += pr
            if k % 100 == 0:
                print(f"  {k}/{len(events)} games ({time.time() - t0:.0f}s)")
    gcols = ["game_id", "date_utc", "season", "status", "away", "home", "away_score", "home_score", "winner", "ot_or_so",
             "ml_book", "away_ml", "home_ml", "puck_line_home", "total"]
    pcols = ["game_id", "date_utc", "team", "opp", "home", "athlete_id", "name", "pos", "toi_min", "pp_toi_min", "goals", "assists", "shots_on_goal",
             "shots_missed", "blocked_shots", "hits", "takeaways", "giveaways", "pim", "plus_minus", "shootout_goals"]
    lcols = ["game_id", "athlete_id", "name", "team", "market", "line", "line_display", "open_line", "price", "open_price", "side", "updated"]
    write(OUT / "games.csv", games, gcols)
    write(OUT / "player_games.csv", players, pcols)
    write(OUT / "props_lines.csv", props, lcols)
    final = [g for g in games if g["status"] == "STATUS_FINAL"]
    idx = [{"file": "games.csv", "rows": len(games), "final": len(final)}, {"file": "player_games.csv", "rows": len(players), "final": ""},
           {"file": "props_lines.csv", "rows": len(props), "final": ""}]
    write(OUT / "_index.csv", [{**i, "from": events[0]["date"][:10], "to": events[-1]["date"][:10],
                                "built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")} for i in idx],
          ["file", "rows", "final", "from", "to", "built_utc"])
    print(f"games {len(games)} (final {len(final)}), player-games {len(players)}, prop lines {len(props)}, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
    try:  # mandate: Hockey-Reference skater table is part of every NHL update (one polite request; failure keeps the old file)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fetch_hockeyref_skaters
        fetch_hockeyref_skaters.main()
        import fetch_hockeyref_standings
        fetch_hockeyref_standings.main()
    except Exception as e:
        print("hockey-reference step skipped:", e)
