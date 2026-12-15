"""
Hockey-Reference EXPANDED standings -> lake/gold/nhl/standings_expanded.csv  (stdlib only).
Source: https://www.hockey-reference.com/leagues/NHL_2027_standings.html  (table id expanded_standings; same URL all season).
Per team: overall, home/road, vs East/West, vs divisions, last 10, OT/SO records, one-goal games, leading/trailing after periods, etc.
ONE request per run, plain User-Agent; if refused, keep the previous CSV.
"""
import csv, gzip, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_hockeyref_skaters import P

URL = "https://www.hockey-reference.com/leagues/NHL_2027_standings.html"
OUT = Path(__file__).resolve().parent.parent / "lake" / "gold" / "nhl" / "standings_expanded.csv"


def main() -> int:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
        html = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8", "replace")
    except Exception as e:
        print(f"hockey-reference standings unavailable ({e}); keeping previous file"); return 1
    p = P("expanded_standings"); p.rows = []
    # this P keys rows on a player-name cell; standings rows key on the team cell, so collect via a tolerant subclass
    class T(P):
        def handle_endtag(s, t):
            if s.intable and t == "tr" and s.cur is not None:
                if s.cur.get("team_name") and s.cur.get("team_name") != "Team": s.rows.append(s.cur)
                s.cur = None
            else:
                super().handle_endtag(t)
    p = T("expanded_standings"); p.feed(html)
    if len(p.rows) < 30:
        print(f"only {len(p.rows)} standings rows parsed; keeping previous file"); return 1
    ren = {"ranker": "rank", "Overall": "overall", "Shootout": "shootout", "ot": "overtime", "Home": "home", "Road": "road",
           "EAS": "vs_east", "WES": "vs_west", "ATL": "vs_atl", "MET": "vs_met", "CEN": "vs_cen", "PAC": "vs_pac",
           "1": "one_goal_or_less", "3": "three_plus_goals"}
    p.rows = [{ren.get(k, k.lower()): v for k, v in r.items()} for r in p.rows]
    cols = list(p.rows[0].keys())
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["pulled_utc"]); w.writeheader()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in p.rows: w.writerow({**r, "pulled_utc": now})
    print(f"standings_expanded.csv: {len(p.rows)} teams, {len(cols)} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
