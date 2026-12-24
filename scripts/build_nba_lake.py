"""
NBA data lake, ESPN only, complete rebuild every run (2026-27 regular season, game one to today + tomorrow's slate).
  python scripts/build_nba_lake.py

Writes lake/gold/nba/ (committed):
  teams.csv            30 teams: id, abbreviation, name, conference
  standings.csv        ESPN standings: W-L, win %, seed, games behind, home/road, last 10, streak, points for/against
  rosters.csv          every player on every roster right now: position, jersey, age, experience, status, salary, injury
  injuries.csv         ESPN injury report: status (Out, Day-To-Day...), date, short and long comment
  transactions.csv     every 2026 NBA transaction ESPN lists (signings, waivers, trades), with is_trade flag
  team_changes.csv     players who have played for 2+ teams in a box score this season (mid-season moves), in order
  games.csv            every regular-season game: teams, score, status, DraftKings moneyline / spread / total WITH prices
  player_games.csv     every player row of every final box score: starter flag, DNP and reason, minutes and all stats
  lineups.csv          each team's most recent actual starting five, plus starts in its last 10 games and today's injury
                       status. ESPN publishes no projected lineups before tip-off, so this is the last real lineup.
  props_lines.csv.gz   every DraftKings player prop ESPN carries (lines AND real prices), all games, gzip CSV
  _index.csv           row counts and build time

Notes
  * Prop prices are real DraftKings American odds (ESPN propBets odds.american). Totals come as unlabeled over/under
    pairs; side is set by matching the milestone price (O 19.5 == 20+).
  * ESPN carries only DraftKings. The user bets bet365 first: always say "DraftKings" and remind them to check bet365.
"""
from __future__ import annotations

import concurrent.futures as cf
import csv, gzip, io, json, math, sys, time, urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "lake" / "gold" / "nba"
SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"
STAND = "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
SEASON_START = date(2026, 10, 20)
SEASON_YEAR = 2027


def get(url: str, tries: int = 4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
            raw = urllib.request.urlopen(req, timeout=40).read()
            return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except Exception:
            if k == tries - 1: return None
            time.sleep(1.5 * (k + 1))


def write(path: Path, rows: list[dict], cols: list[str], gz: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if gz:
        buf = io.StringIO(); w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
        with gzip.open(path, "wt", newline="", compresslevel=9) as fh: fh.write(buf.getvalue())
    else:
        with path.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def num(v):
    try: return int(str(v).replace("+", ""))
    except (TypeError, ValueError): return None


# ---------------------------------------------------------------- teams, standings, rosters, injuries, transactions
def teams():
    t = get(f"{SITE}/teams")["sports"][0]["leagues"][0]["teams"]
    return [{"team_id": x["team"]["id"], "abbr": x["team"]["abbreviation"], "name": x["team"]["displayName"]} for x in t]


def standings(tmap: dict):
    d = get(STAND); out = []
    for conf in d.get("children", []):
        for e in conf["standings"]["entries"]:
            s = {x["name"]: x.get("displayValue", x.get("value")) for x in e["stats"]}
            ab = e["team"]["abbreviation"]; tmap.setdefault(ab, {})["conference"] = conf.get("abbreviation") or conf.get("name")
            out.append({"team": ab, "conference": conf.get("name"), "seed": s.get("playoffSeed"), "wins": s.get("wins"), "losses": s.get("losses"),
                        "win_pct": s.get("winPercent"), "games_behind": s.get("gamesBehind"), "home": s.get("Home"), "road": s.get("Road"),
                        "vs_div": s.get("vs. Div."), "vs_conf": s.get("vs. Conf."), "last_10": s.get("Last Ten Games"), "streak": s.get("streak"),
                        "ppg": s.get("avgPointsFor"), "opp_ppg": s.get("avgPointsAgainst"), "diff": s.get("differential")})
    return out


def rosters(tl: list[dict]):
    def one(t):
        r = get(f"{SITE}/teams/{t['team_id']}/roster") or {}
        rows = []
        for a in r.get("athletes", []):
            inj = (a.get("injuries") or [{}])[0] if a.get("injuries") else {}
            rows.append({"team": t["abbr"], "athlete_id": a.get("id"), "name": a.get("displayName"), "pos": (a.get("position") or {}).get("abbreviation"),
                         "jersey": a.get("jersey"), "age": a.get("age"), "experience": (a.get("experience") or {}).get("years"),
                         "status": (a.get("status") or {}).get("name"), "salary": (a.get("contract") or {}).get("salary"),
                         "injury_status": inj.get("status", ""), "injury_date": inj.get("date", "")})
        return rows
    with cf.ThreadPoolExecutor(10) as ex: return [r for x in ex.map(one, tl) for r in x]


def injuries():
    out = []
    for t in (get(f"{SITE}/injuries") or {}).get("injuries", []):
        for i in t.get("injuries", []):
            a = i.get("athlete", {})
            out.append({"team": (a.get("team") or {}).get("abbreviation") or t.get("displayName"), "team_name": t.get("displayName"),
                        "athlete_id": (a.get("links") or [{}])[0].get("href", "").split("/id/")[-1].split("/")[0] if a.get("links") else "",
                        "name": a.get("displayName"), "pos": (a.get("position") or {}).get("abbreviation"), "status": i.get("status"),
                        "date": i.get("date"), "short_comment": i.get("shortComment", ""), "long_comment": i.get("longComment", "")})
    return out


def transactions():
    out, page = [], 1
    while True:
        d = get(f"{SITE}/transactions?page={page}")
        if not d: break
        for x in d.get("transactions", []):
            desc = x.get("description", "")
            out.append({"date": x.get("date"), "team": (x.get("team") or {}).get("abbreviation"), "description": desc,
                        "is_trade": any(w in desc.lower() for w in ("traded", "acquired", "trade"))})
        if page >= int(d.get("pageCount", 1)): break
        page += 1
    return out


# ---------------------------------------------------------------- games, box scores, props
def events_between(d0: date, d1: date):
    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    def one(d):
        s = get(f"{SITE}/scoreboard?dates={d:%Y%m%d}&limit=50") or {}
        return [e for e in s.get("events", []) if (e.get("season") or {}).get("type") == 2]
    with cf.ThreadPoolExecutor(10) as ex: evs = [e for x in ex.map(one, days) for e in x]
    seen, out = set(), []
    for e in evs:
        if e["id"] not in seen: seen.add(e["id"]); out.append(e)
    return sorted(out, key=lambda e: e["date"])


def split_made(v):
    if v and "-" in str(v):
        a, b = str(v).split("-", 1); return num(a), num(b)
    return None, None


def game(e):
    c = e["competitions"][0]; side = {t["homeAway"]: t for t in c["competitors"]}
    st = e["status"]["type"]["name"]
    g = {"game_id": e["id"], "date_utc": e["date"], "status": st, "away": side["away"]["team"]["abbreviation"], "home": side["home"]["team"]["abbreviation"],
         "away_score": side["away"].get("score") if st == "STATUS_FINAL" else "", "home_score": side["home"].get("score") if st == "STATUS_FINAL" else ""}
    s = get(f"{SITE}/summary?event={e['id']}") or {}
    pc = (s.get("pickcenter") or [{}])[0]
    if pc:
        h, a = pc.get("homeTeamOdds") or {}, pc.get("awayTeamOdds") or {}
        g.update(book=(pc.get("provider") or {}).get("name"), home_ml=h.get("moneyLine"), away_ml=a.get("moneyLine"), spread_home=pc.get("spread"),
                 home_spread_price=h.get("spreadOdds"), away_spread_price=a.get("spreadOdds"), total=pc.get("overUnder"), over_price=pc.get("overOdds"), under_price=pc.get("underOdds"))
    if st == "STATUS_FINAL":
        g["winner"] = g["home"] if num(g["home_score"]) > num(g["away_score"]) else g["away"]
    players = []
    if st == "STATUS_FINAL":
        for tp in (s.get("boxscore") or {}).get("players", []):
            team = tp["team"]["abbreviation"]; opp = g["home"] if team == g["away"] else g["away"]
            for blk in tp.get("statistics", []):
                keys = blk.get("keys") or []
                for a in blk.get("athletes", []):
                    z = dict(zip(keys, a.get("stats") or []))
                    fgm, fga = split_made(z.get("fieldGoalsMade-fieldGoalsAttempted")); tpm, tpa = split_made(z.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
                    ftm, fta = split_made(z.get("freeThrowsMade-freeThrowsAttempted"))
                    ath = a.get("athlete", {})
                    players.append({"game_id": e["id"], "date_utc": e["date"], "team": team, "opp": opp, "home": int(team == g["home"]),
                                    "athlete_id": ath.get("id"), "name": ath.get("displayName"), "pos": (ath.get("position") or {}).get("abbreviation"),
                                    "starter": int(bool(a.get("starter"))), "dnp": int(bool(a.get("didNotPlay"))), "reason": a.get("reason", ""),
                                    "min": num(z.get("minutes")), "pts": num(z.get("points")), "reb": num(z.get("rebounds")), "ast": num(z.get("assists")),
                                    "fgm": fgm, "fga": fga, "tpm": tpm, "tpa": tpa, "ftm": ftm, "fta": fta, "oreb": num(z.get("offensiveRebounds")),
                                    "dreb": num(z.get("defensiveRebounds")), "stl": num(z.get("steals")), "blk": num(z.get("blocks")), "tov": num(z.get("turnovers")),
                                    "pf": num(z.get("fouls")), "plus_minus": num(z.get("plusMinus"))})
    return g, players, props(e["id"])


def props(gid: str):
    out, page = [], 1
    while True:
        d = get(f"{CORE}/events/{gid}/competitions/{gid}/odds/100/propBets?lang=en&region=us&limit=1000&page={page}")
        if not d: break
        for i in d.get("items", []):
            if "athlete" not in i: continue
            am = ((i.get("odds") or {}).get("american") or {})
            cur = (i.get("current") or {}).get("target") or {}
            tname = i["type"]["name"]
            out.append({"game_id": gid, "athlete_id": i["athlete"]["$ref"].split("/athletes/")[1].split("?")[0], "market": tname,
                        "line": cur.get("value", ""), "line_display": cur.get("displayValue", ""), "price": am.get("value", ""),
                        "open_price": am.get("open", ""), "side": "over" if "Milestones" in tname else ("yes" if tname.startswith("To ") or tname == "First Basket" else ""),
                        "updated": i.get("lastUpdated", "")})
        if page >= int(d.get("pageCount", 1)): break
        page += 1
    label_sides(out)
    return out


def label_sides(rows):
    """'Total X' markets come as two unlabeled items (over, under). The over is priced like the 'X Milestones' k+ line (O 19.5 == 20+)."""
    imp = lambda o: 100 / (o + 100) if o > 0 else -o / (-o + 100)
    ms = {}
    for r in rows:
        if r["market"].endswith("Milestones") and r["line"] != "" and num(r["price"]) is not None:
            ms[(r["athlete_id"], r["market"].replace(" Milestones", ""), float(r["line"]))] = num(r["price"])
    alias = {"Total Points": "Points", "Total Assists": "Assists", "Total Rebounds": "Rebounds", "Total 3-Point Field Goals": "3-Point Field Goals",
             "Total Points and Assists": "Points + Assists", "Total Points and Rebounds": "Points + Rebounds",
             "Total Assists and Rebounds": "Rebounds + Assists", "Total Points, Rebounds, and Assists": "Points + Assists + Rebounds"}
    pairs = {}
    for r in rows:
        if r["market"] in alias: pairs.setdefault((r["athlete_id"], r["market"]), []).append(r)
    for (aid, mk), rs in pairs.items():
        if len(rs) != 2 or any(num(r["price"]) is None or r["line"] == "" for r in rs): continue
        ref = ms.get((aid, alias[mk], float(math.ceil(float(rs[0]["line"])))))
        if ref is None: continue
        a, b = rs
        over = a if abs(imp(num(a["price"])) - imp(ref)) <= abs(imp(num(b["price"])) - imp(ref)) else b
        for r in rs: r["side"] = "over" if r is over else "under"


# ---------------------------------------------------------------- derived: lineups, team changes
def lineups(players: list[dict], inj: list[dict], roster: list[dict]):
    instat = {r["name"]: r["status"] for r in inj}; on = {(r["athlete_id"]): r["team"] for r in roster}
    by_team = {}
    for p in sorted(players, key=lambda r: r["date_utc"]):
        by_team.setdefault(p["team"], []).append(p)
    out = []
    for team, rows in by_team.items():
        gids = sorted({r["game_id"]: r["date_utc"] for r in rows}.items(), key=lambda x: x[1])
        last_gid, last_date = gids[-1]; last10 = {g for g, _ in gids[-10:]}
        starts10 = {}
        for r in rows:
            if r["game_id"] in last10 and r["starter"]: starts10[r["athlete_id"]] = starts10.get(r["athlete_id"], 0) + 1
        for r in rows:
            if r["game_id"] == last_gid and r["starter"]:
                out.append({"team": team, "last_game_id": last_gid, "last_game_date": last_date, "athlete_id": r["athlete_id"], "name": r["name"], "pos": r["pos"],
                            "starts_last_10": starts10.get(r["athlete_id"], 0), "injury_status_now": instat.get(r["name"], ""),
                            "on_roster_now": on.get(r["athlete_id"], "") == team, "roster_team_now": on.get(r["athlete_id"], "")})
    return out


def team_changes(players: list[dict]):
    seq = {}
    for p in sorted(players, key=lambda r: r["date_utc"]):
        s = seq.setdefault(p["athlete_id"], [])
        if not s or s[-1][0] != p["team"]: s.append((p["team"], p["date_utc"], p["name"]))
    return [{"athlete_id": a, "name": s[0][2], "teams_in_order": " -> ".join(t for t, _, _ in s), "first_game_new_team": s[-1][1]} for a, s in seq.items() if len(s) > 1]


def main():
    t0 = time.time()
    today = datetime.now(ZoneInfo("America/Chicago")).date()
    tl = teams(); tmap = {t["abbr"]: t for t in tl}
    stnd = standings(tmap); ros = rosters(tl); inj = injuries(); tx = transactions()
    evs = events_between(SEASON_START, today + timedelta(days=1))
    print(f"{len(evs)} regular-season games {SEASON_START} .. {today + timedelta(days=1)}; rosters {len(ros)}, injuries {len(inj)}, transactions {len(tx)}")
    games, players, prop = [], [], []
    with cf.ThreadPoolExecutor(10) as ex:
        for k, (g, pl, pr) in enumerate(ex.map(game, evs), 1):
            games.append(g); players += pl; prop += pr
            if k % 100 == 0: print(f"  {k}/{len(evs)} games ({time.time() - t0:.0f}s)")
    games.sort(key=lambda g: g["date_utc"])
    names = {p["athlete_id"]: (p["name"], p["team"]) for p in players}
    names.update({r["athlete_id"]: (r["name"], r["team"]) for r in ros})
    for r in prop: r["name"], r["team"] = names.get(r["athlete_id"], ("", ""))
    lu = lineups(players, inj, ros); tc = team_changes(players)
    write(OUT / "teams.csv", [{**t, "conference": tmap[t["abbr"]].get("conference", "")} for t in tl], ["team_id", "abbr", "name", "conference"])
    write(OUT / "standings.csv", stnd, list(stnd[0].keys()))
    write(OUT / "rosters.csv", ros, list(ros[0].keys()))
    write(OUT / "injuries.csv", inj, ["team", "team_name", "athlete_id", "name", "pos", "status", "date", "short_comment", "long_comment"])
    write(OUT / "transactions.csv", tx, ["date", "team", "description", "is_trade"])
    write(OUT / "team_changes.csv", tc, ["athlete_id", "name", "teams_in_order", "first_game_new_team"])
    write(OUT / "games.csv", games, ["game_id", "date_utc", "status", "away", "home", "away_score", "home_score", "winner", "book", "away_ml", "home_ml",
                                     "spread_home", "home_spread_price", "away_spread_price", "total", "over_price", "under_price"])
    write(OUT / "player_games.csv", players, list(players[0].keys()) if players else ["game_id"])
    write(OUT / "lineups.csv", lu, ["team", "last_game_id", "last_game_date", "athlete_id", "name", "pos", "starts_last_10", "injury_status_now", "on_roster_now", "roster_team_now"])
    write(OUT / "props_lines.csv.gz", prop, ["game_id", "athlete_id", "name", "team", "market", "line", "line_display", "price", "open_price", "side", "updated"], gz=True)
    final = sum(g["status"] == "STATUS_FINAL" for g in games)
    built = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    idx = [("teams.csv", len(tl)), ("standings.csv", len(stnd)), ("rosters.csv", len(ros)), ("injuries.csv", len(inj)), ("transactions.csv", len(tx)),
           ("team_changes.csv", len(tc)), ("games.csv", len(games)), ("player_games.csv", len(players)), ("lineups.csv", len(lu)), ("props_lines.csv.gz", len(prop))]
    write(OUT / "_index.csv", [{"file": f, "rows": n, "final_games": final, "from": str(SEASON_START), "to": str(today + timedelta(days=1)), "built_utc": built} for f, n in idx],
          ["file", "rows", "final_games", "from", "to", "built_utc"])
    print(f"games {len(games)} (final {final}), player rows {len(players)}, props {len(prop)}, lineups {len(lu)}, team changes {len(tc)}, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
