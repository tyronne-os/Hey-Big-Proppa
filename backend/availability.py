"""
AVAILABILITY GUARD -- is this player actually going to play tonight, in the role the prop assumes?

Born from the Week 14 PIT @ JAX scouting, where stale or unchecked inputs skewed picks:
  1. a QB who had not played in three weeks was still on the board (Rodgers; the starter was Rudolph),
  2. players ruled OUT were priced (Parker Washington) and a back who had fallen to RB4 on the depth chart was used as RB2 (Rodriguez),
  3. stats from the wrong season / a cache that stopped weeks ago were treated as current (Dobbins),
  4. defenses were judged on yards only, ignoring touchdowns and home/road splits.

check()            one player -> {status, reasons, role}; status is OK, QUESTIONABLE, NEW_TO_TEAM, OUT, DOUBTFUL, NOT_ACTIVE or STALE
audit_legs()       a ticket's legs -> one verdict each, plus an overall "ok to bet" flag
data_freshness()   is the player-week data as new as the team's last game?
defense_profile()  what a defense allows per game by position: yards AND touchdowns, with home/road splits and league rank

Everything reads the lake through data.load(), so tests can swap the loader. Other sports reuse the same rules through
`Rules` (see docs/SCOUTING-CHECKLIST.md): only the table names and the status words change.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import data

LOOKBACK_GAMES = 2                  # a player who missed this many of his team's most recent games is suspect
OUT_WORDS = ("out", "injured reserve", "ir", "pup", "suspended", "inactive")
DOUBT_WORDS = ("doubtful",)
Q_WORDS = ("questionable", "day-to-day", "game-time", "game time", "gtd")


@dataclass
class Rules:
    """Table names and vocabulary for one sport. NFL is the default; NBA fills the same slots from its own tables."""
    sport: str = "nfl"
    schedule: str = "schedule"
    injuries: str = "injury_report_official"
    depth: str = "depth_chart_pregame"
    appearances: tuple[str, ...] = ("player_scrimmage_week", "player_passing_week")
    lookback: int = LOOKBACK_GAMES
    starter_positions: tuple[str, ...] = ("QB",)         # positions where only the depth-chart starter may carry a prop
    # a player on the depth chart below this rank at his position is not in the role a prop assumes
    min_rank: dict[str, int] = field(default_factory=lambda: {"QB": 1, "RB": 3, "WR": 4, "TE": 2})


NFL = Rules()


def _flag(text: str, words: tuple[str, ...]) -> bool:
    t = (text or "").lower()
    return any(w in t for w in words)


def _int(v, d=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return d


def team_games(team: str, season: int, before_week: int, rules: Rules = NFL) -> list[int]:
    """Weeks this team actually played (final score posted) before `before_week`, oldest first. Byes are skipped."""
    weeks = []
    for g in data.load(rules.schedule):
        if _int(g.get("season")) != season or g.get("home_score") in ("", None):
            continue
        if team in (g.get("home_team"), g.get("away_team")) and _int(g.get("week")) < before_week:
            weeks.append(_int(g.get("week")))
    return sorted(set(weeks))


def appeared(player_id: str, team: str, season: int, weeks: list[int], rules: Rules = NFL) -> set[int]:
    """Weeks (of `weeks`) in which the player has a stat row for this team: he was active, whatever he did."""
    seen: set[int] = set()
    for src in rules.appearances:
        for r in data.load(src):
            if r.get("player_id") == player_id and _int(r.get("season")) == season and _int(r.get("week")) in weeks and r.get("team") == team:
                seen.add(_int(r.get("week")))
    return seen


def injury_status(player_id: str, team: str, season: int, week: int, rules: Rules = NFL) -> tuple[str, str]:
    """(report status, detail) from the newest injury report row for the player this week; ('', '') when he is not listed."""
    for r in data.load(rules.injuries):
        if r.get("gsis_id") == player_id and r.get("team") == team and _int(r.get("season")) == season and _int(r.get("week")) == week:
            return r.get("report_status") or "", r.get("report_primary_injury") or r.get("practice_primary_injury") or ""
    return "", ""


def depth_slot(player_id: str, team: str, season: int, week: int, rules: Rules = NFL) -> tuple[str, int] | None:
    """(position, rank) on the newest depth-chart snapshot for this team and week; None when he is not on it or no chart exists yet."""
    rows = [r for r in data.load(rules.depth) if r.get("team") == team and _int(r.get("season")) == season and _int(r.get("week")) == week]
    if not rows:
        return ("", 0)                                      # no chart published yet: cannot judge, do not exclude
    newest = max(r.get("snapshot_at", "") for r in rows)
    for r in rows:
        if r.get("snapshot_at") == newest and r.get("player_id") == player_id:
            return (r.get("pos_abb", ""), _int(r.get("pos_rank")))
    return None


def has_depth_chart(team: str, season: int, week: int, rules: Rules = NFL) -> bool:
    return any(r.get("team") == team and _int(r.get("season")) == season and _int(r.get("week")) == week for r in data.load(rules.depth))


def check(player_id: str, team: str, season: int, week: int, pos: str = "", rules: Rules = NFL) -> dict:
    """Verdict for one player in game week `week`. status: OK | QUESTIONABLE | OUT | DOUBTFUL | NOT_ACTIVE | STALE"""
    reasons: list[str] = []
    status, detail = injury_status(player_id, team, season, week, rules)
    if _flag(status, OUT_WORDS):
        return {"status": "OUT", "bet": False, "reasons": [f"ruled out ({detail or status})"], "role": None}
    if _flag(status, DOUBT_WORDS):
        return {"status": "DOUBTFUL", "bet": False, "reasons": [f"doubtful ({detail})"], "role": None}

    slot = depth_slot(player_id, team, season, week, rules)
    recent = team_games(team, season, week, rules)[-rules.lookback:]
    played = appeared(player_id, team, season, recent, rules) if recent else set()

    if slot is None and has_depth_chart(team, season, week, rules):
        reasons.append("not on this week's depth chart")
        return {"status": "NOT_ACTIVE", "bet": False, "reasons": reasons, "role": None}
    if recent and not played:
        if slot and slot[0] and not appeared(player_id, team, season, team_games(team, season, week, rules), rules):
            return {"status": "NEW_TO_TEAM", "bet": True, "role": {"pos": slot[0], "rank": slot[1]},
                    "reasons": ["on the depth chart but no games with this team yet: role and workload unverified; size down"]}
        if not _flag(status, Q_WORDS):
            reasons.append(f"did not play in the team's last {len(recent)} game(s)")
            return {"status": "STALE", "bet": False, "reasons": reasons, "role": None}
        reasons.append(f"missed the team's last {len(recent)} game(s) and is listed questionable: expect a limited role if he plays")

    role = None
    if slot and slot[0]:
        dpos, rank = slot
        role = {"pos": dpos, "rank": rank}
        if dpos in rules.starter_positions and rank != 1:
            reasons.append(f"{dpos}{rank} on the depth chart; only the starter carries a prop")
            return {"status": "NOT_ACTIVE", "bet": False, "reasons": reasons, "role": role}
        cap = rules.min_rank.get(dpos)
        if cap and rank > cap:
            reasons.append(f"{dpos}{rank} on the depth chart: not the role a main-market prop assumes")
            return {"status": "NOT_ACTIVE", "bet": False, "reasons": reasons, "role": role}
    if _flag(status, Q_WORDS):
        return {"status": "QUESTIONABLE", "bet": True, "role": role,
                "reasons": reasons + [f"questionable ({detail}); confirm inactives before kickoff; legs void if he sits"]}
    return {"status": "OK", "bet": True, "reasons": reasons, "role": role}


def audit_legs(legs: list[dict], season: int, week: int, rules: Rules = NFL) -> dict:
    """legs: [{player_id, team, name?, market?, pos?}] -> per-leg verdicts. `ok` is False if any leg is OUT, DOUBTFUL, NOT_ACTIVE or STALE."""
    out = []
    for leg in legs:
        v = check(leg["player_id"], leg["team"], season, week, leg.get("pos", ""), rules)
        out.append({**{k: leg.get(k) for k in ("player_id", "name", "team", "market")}, **v})
    return {"season": season, "week": week, "ok": all(x["bet"] for x in out), "legs": out,
            "questionable": [x.get("name") or x["player_id"] for x in out if x["status"] == "QUESTIONABLE"]}


def data_freshness(season: int, rules: Rules = NFL) -> dict:
    """Newest week with player data vs newest week with a final score. lag > 0 means the stats are behind the games."""
    last_game = max((_int(g.get("week")) for g in data.load(rules.schedule)
                     if _int(g.get("season")) == season and g.get("home_score") not in ("", None)), default=0)
    last_stat = max((_int(r.get("week")) for r in data.load(rules.appearances[0]) if _int(r.get("season")) == season), default=0)
    return {"season": season, "lastGameWeek": last_game, "lastStatWeek": last_stat, "lag": last_game - last_stat, "fresh": last_stat >= last_game}


def defense_profile(team: str, season: int, week: int, n: int = 5, rules: Rules = NFL) -> dict:
    """Per-game yards AND touchdowns a defense allowed by position over its last n games, split home/road, with league rank (tdRank 1 = allows the most touchdowns to that position).
    Yards alone hid that JAX allows few TE yards but five TE touchdowns."""
    dim = data.player_dimension()
    sched = {}
    for g in data.load(rules.schedule):
        if _int(g.get("season")) == season:
            sched[(_int(g.get("week")), g.get("home_team"))] = g
    rows = [r for r in data.load("player_scrimmage_week") if _int(r.get("season")) == season and _int(r.get("week")) < week]
    allowed: dict[str, dict[tuple[int, str], dict]] = {}
    for r in rows:
        opp, pos = r.get("opponent_team"), (dim.get(r.get("player_id"), {}).get("position") or "")
        if not opp or pos not in ("QB", "RB", "WR", "TE"):
            continue
        cell = allowed.setdefault(opp, {}).setdefault((_int(r.get("week")), pos), dict(yards=0.0, tds=0.0, rec=0.0))
        cell["yards"] += float(r.get("scrimmage_yards") or 0)
        cell["tds"] += float(r.get("scrimmage_tds") or 0)
        cell["rec"] += float(r.get("receptions") or 0)

    def per_game(t: str, wks: list[int] | None = None) -> dict[str, dict]:
        cells = allowed.get(t, {})
        weeks = sorted({w for w, _ in cells})
        weeks = [w for w in weeks if wks is None or w in wks][-n:]
        out = {}
        for pos in ("QB", "RB", "WR", "TE"):
            ys = [cells.get((w, pos), {}).get("yards", 0.0) for w in weeks]
            ts = [cells.get((w, pos), {}).get("tds", 0.0) for w in weeks]
            out[pos] = {"games": len(weeks), "yards": round(sum(ys) / len(ys), 1) if ys else None, "tds": round(sum(ts) / len(ts), 2) if ts else None}
        return out

    def home_weeks(t: str) -> tuple[list[int], list[int]]:
        home = [w for (w, h) in sched if h == t]
        road = [_int(g.get("week")) for g in sched.values() if g.get("away_team") == t]
        return home, road

    home, road = home_weeks(team)
    teams = list(allowed)
    league = {pos: sorted((per_game(t)[pos]["tds"] or 0) for t in teams) for pos in ("QB", "RB", "WR", "TE")}
    mine = per_game(team)
    for pos, v in mine.items():
        v["tdRank"] = (sorted(league[pos], reverse=True).index(v["tds"] or 0) + 1) if v["tds"] is not None else None
    return {"team": team, "lastGames": n, "overall": mine, "home": per_game(team, home), "road": per_game(team, road), "teams": len(teams)}
