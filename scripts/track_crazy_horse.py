"""
Track a cross-sport crazy-horse ticket leg by leg from ESPN final scores.
  python scripts/track_crazy_horse.py [lake/gold/crazy_horse/CH-2026-12-24.json]
Team legs win when (team score - opponent score) > need_margin_over; player legs (kind "player_stat") win when
the box-score stat is over the line:
  NBA moneyline -> 0, NHL -1.5 -> 1.5, NFL alt spread -X -> X. Writes the status back into the ticket file.
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from nhl_deepdive import get

ROOT = Path(__file__).resolve().parent.parent


def player_stat(s, leg):
    """A player's stat from the ESPN box score, e.g. receiving/receptions. None if he has no line in the box."""
    for tp in (s.get("boxscore") or {}).get("players", []):
        for blk in tp.get("statistics", []):
            if blk.get("name") != leg["stat_category"]: continue
            keys = blk.get("keys") or []
            for a in blk.get("athletes", []):
                if a["athlete"]["displayName"] == leg["player"] and leg["stat_key"] in keys:
                    return float(a["stats"][keys.index(leg["stat_key"])])
    return None


def grade(leg):
    s = get(f"https://site.api.espn.com/apis/site/v2/sports/{leg['sport_path']}/summary?event={leg['event_id']}")
    comp = s["header"]["competitions"][0]; st = comp["status"]["type"]
    if leg.get("kind") == "player_stat":
        v = player_stat(s, leg)
        shown = f"{leg['player']} {leg['stat_key']} {v if v is not None else 0:g} (needs over {leg['line']})"
        if st.get("completed"): return ("WIN" if (v or 0) > leg["line"] else "LOSS"), shown
        if st.get("state") == "in": return ("WIN" if (v or 0) > leg["line"] else "LIVE"), shown
        return "PENDING", st.get("shortDetail", "")
    sc = {c["team"]["abbreviation"]: int(c.get("score") or 0) for c in comp["competitors"]}
    alias = {"WSH": "WAS", "WAS": "WSH", "LA": "LAR", "LAR": "LA"}
    t = leg["team"] if leg["team"] in sc else alias.get(leg["team"], leg["team"])
    opp = [k for k in sc if k != t][0]; margin = sc[t] - sc[opp]
    if st.get("completed"):
        return ("WIN" if margin > leg["need_margin_over"] else "LOSS"), f"{t} {sc[t]}-{sc[opp]} {opp}"
    if st.get("state") == "in":
        return "LIVE", f"{t} {sc[t]}-{sc[opp]} {opp} ({st.get('shortDetail','')})"
    return "PENDING", st.get("shortDetail", "")


def main(path):
    p = ROOT / path; d = json.loads(p.read_text())
    alive = True
    for l in sorted(d["legs"], key=lambda x: x["start_utc"]):
        try: l["status"], l["detail"] = grade(l)
        except Exception as e: l["status"], l["detail"] = "ERROR", str(e)[:80]
        alive &= l["status"] != "LOSS"
        print(f"{l['status']:7} {l['league']} {l['pick']:40} {int(l['price']):+5d}  {l['detail']}")
    won = sum(l["status"] == "WIN" for l in d["legs"]); n = len(d["legs"])
    d["summary"] = f"{won}/{n} won, " + ("ALIVE" if alive else "DEAD")
    p.write_text(json.dumps(d, indent=1)); print(d["summary"], f"| $10 pays ${d['payout']:,.2f}, ${d['boosted_payout']:,.2f} with the 30% boost")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "lake/gold/crazy_horse/CH-2026-12-24.json")
