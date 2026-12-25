"""NFL touchdown log from ESPN scoring plays: who scored, how, from where, which quarter, for and against.
  python scripts/nfl_td_log.py GB CHI BUF DEN LAR SEA      # ESPN abbreviations; writes lake/gold/nfl/td_log_2026.csv"""
import csv, re, sys, concurrent.futures as cf
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from nhl_deepdive import get
B = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
OUT = Path(__file__).resolve().parent.parent / "lake/gold/nfl/td_log_2026.csv"

def parse(text):
    """'Rome Odunze 44 Yd pass from Caleb Williams (Cairo Santos Kick)' -> scorer, yards, type, passer"""
    m = re.match(r"(.+?) (-?\d+) (?:Yd|Yard|Yrd)s? (.*)", text)
    if not m: return text[:40], "", "other", ""
    who, yds, rest = m.groups(); p = re.search(r"pass from ([^()]+?)(?: \(|$)", rest, re.I)
    kind = "pass" if p else "rush" if re.search(r"\brun\b|\brush\b", rest, re.I) else "return/def"
    return who.strip(), int(yds), kind, p.group(1).strip() if p else ""

def main(teams):
    ev = {}
    with cf.ThreadPoolExecutor(10) as ex:
        for d in ex.map(lambda w: get(f"{B}/scoreboard?seasontype=2&week={w}&dates=2026"), range(1, 19)):
            for e in d.get("events", []):
                c = e["competitions"][0]; ab = [t["team"]["abbreviation"] for t in c["competitors"]]
                if c["status"]["type"].get("completed") and set(ab) & set(teams): ev[e["id"]] = (e["week"]["number"], ab)
        S = dict(zip(ev, ex.map(lambda i: get(f"{B}/summary?event={i}"), ev)))
    rows = []
    for i, (w, ab) in ev.items():
        for p in S[i].get("scoringPlays", []):
            if (p.get("scoringType") or {}).get("name") != "touchdown": continue
            t = p["team"]["abbreviation"]; who, y, k, qb = parse(p["text"])
            rows.append(dict(week=w, game_id=i, team=t, opp=[a for a in ab if a != t][0], quarter=p["period"]["number"], clock=p["clock"]["displayValue"], scorer=who, yards=y, type=k, passer=qb, text=p["text"]))
    if OUT.exists():   # keep other teams' games, so a run for two teams never wipes the rest of the file
        with OUT.open(newline="") as f:
            rows += [{**r, "week": int(r["week"]), "quarter": int(r["quarter"]), "yards": int(r["yards"]) if r["yards"] else ""} for r in csv.DictReader(f) if r["game_id"] not in ev]
    rows.sort(key=lambda r: (r["week"], r["game_id"], r["quarter"]))
    with OUT.open("w", newline="") as f: w = csv.DictWriter(f, rows[0].keys()); w.writeheader(); w.writerows(rows)
    for t in teams:
        me = [r for r in rows if r["team"] == t]; al = [r for r in rows if r["opp"] == t]; n = sum(t in ab for _, ab in ev.values())
        q = lambda x: [sum(r["quarter"] == k for r in x) for k in (1, 2, 3, 4)]
        print(f"\n== {t} {n} games | TDs {len(me)} Q {q(me)} {dict(Counter(r['type'] for r in me))} inside10 {sum(r['yards'] != '' and r['yards'] <= 10 for r in me)} 20+ {sum(r['yards'] != '' and r['yards'] >= 20 for r in me)} first TD of game {sum(1 for i in {r['game_id'] for r in me} if next(r for r in rows if r['game_id'] == i)['team'] == t)}")
        for who, c in Counter(r["scorer"] for r in me).most_common(9):
            x = [r for r in me if r["scorer"] == who]; print(f"   {who}: {c} TD in {len({r['game_id'] for r in x})} games, Q{q(x)}, {dict(Counter(r['type'] for r in x))}, weeks {[r['week'] for r in x]}, yds {[r['yards'] for r in x]}")
        print(f"   ALLOWED {len(al)} Q {q(al)} {dict(Counter(r['type'] for r in al))}")

if __name__ == "__main__": main(sys.argv[1:] or ["GB", "CHI", "BUF", "DEN", "LAR", "SEA"])
