"""
Hockey-Reference skater season table -> lake/gold/nhl/skater_season.csv  (stdlib only).
Source: https://www.hockey-reference.com/leagues/NHL_2027_skaters.html  (same URL all season; the data under it updates).
ONE request per run, plain User-Agent, no retries loop. If the site refuses, it keeps the previous CSV and says so.
Season-to-date snapshot: adds PP goals/points, shooting %, total shot attempts (TSA), blocks/hits, ATOI.
"""
import csv, gzip, sys, urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

URL = "https://www.hockey-reference.com/leagues/NHL_2027_skaters.html"
OUT = Path(__file__).resolve().parent.parent / "lake" / "gold" / "nhl" / "skater_season.csv"


class P(HTMLParser):
    def __init__(s, table="player_stats"):
        super().__init__(); s.table = table; s.rows = []; s.cur = None; s.stat = None; s.intable = False; s.buf = ""
    def handle_starttag(s, t, a):
        a = dict(a)
        if t == "table": s.intable = a.get("id") == s.table
        elif s.intable and t == "tr": s.cur = {}
        elif s.intable and s.cur is not None and t in ("td", "th"):
            s.stat = a.get("data-stat"); s.buf = ""
    def handle_data(s, d):
        if s.stat: s.buf += d
    def handle_endtag(s, t):
        if s.intable and t in ("td", "th") and s.stat:
            s.cur[s.stat] = s.buf.strip(); s.stat = None
        elif s.intable and t == "tr" and s.cur is not None:
            if s.cur.get("name_display") or s.cur.get("player"):
                if (s.cur.get("name_display") or s.cur.get("player")) != "Player": s.rows.append(s.cur)
            s.cur = None


def main() -> int:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
        html = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8", "replace")
    except Exception as e:
        print(f"hockey-reference unavailable ({e}); keeping previous skater_season.csv"); return 1
    p = P(); p.feed(html)
    if len(p.rows) < 300:
        print(f"only {len(p.rows)} rows parsed; keeping previous skater_season.csv"); return 1
    cols = list(p.rows[0].keys())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["pulled_utc"]); w.writeheader()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in p.rows: w.writerow({**r, "pulled_utc": now})
    print(f"skater_season.csv: {len(p.rows)} rows, {len(cols)} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
