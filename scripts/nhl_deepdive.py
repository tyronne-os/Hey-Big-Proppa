"""NHL deep dive for tonight: win-by-2 (puck line -1.5) model + shots-on-goal board. Inputs: lake/gold/nhl/*.csv + ESPN scoreboard (probable goalies), injuries, goalie season stats.
   python scripts/nhl_deepdive.py YYYYMMDD
Prop PRICES are not supplied by ESPN: anything priced here is labelled fair/estimated. Moneyline prices are real (DraftKings via ESPN)."""
import sys, json, gzip, urllib.request, math
import pandas as pd, numpy as np
from pathlib import Path
L = Path(__file__).resolve().parent.parent / "lake" / "gold" / "nhl"

def get(u):
    r = urllib.request.urlopen(urllib.request.Request(u, headers={"Accept-Encoding": "gzip", "User-Agent": "Mozilla/5.0"}), timeout=30).read()
    return json.loads(gzip.decompress(r) if r[:2] == b"\x1f\x8b" else r)

def pois(l, n=14):
    p = [math.exp(-l)]
    for k in range(1, n): p.append(p[-1] * l / k)
    return np.array(p)

def win_probs(lh, la):
    ph, pa = pois(lh), pois(la); M = np.outer(ph, pa)
    tie = np.trace(M); hw = np.tril(M, -1).sum(); aw = np.triu(M, 1).sum()
    h2 = sum(M[i, j] for i in range(14) for j in range(14) if i - j >= 2); a2 = sum(M[i, j] for i in range(14) for j in range(14) if j - i >= 2)
    # ties go to OT/SO: split by ratio of expected strength (slight edge to the stronger side)
    sh = lh / (lh + la)
    return dict(hw=hw + tie * (0.5 + 0.5 * (sh - 0.5) * 2 * 0.5), h2=h2, a2=a2, aw=aw + tie * (0.5 - 0.5 * (sh - 0.5) * 2 * 0.5), tie=tie)

def ml_prob(ml):
    return 100 / (ml + 100) if ml > 0 else -ml / (-ml + 100)
def dec(p): return 1 / p
def amer(p): return round(100 * (1 - p) / p) * -1 if p >= .5 else round(100 * (1 - p) / p)

def main(date):
    g = pd.read_csv(L / "games.csv"); f = g[g.status == "STATUS_FINAL"]
    pg = pd.read_csv(L / "player_games.csv")
    rows = []
    for _, r in f.iterrows():
        for t, o, gf, ga, h in ((r.away, r.home, r.away_score, r.home_score, 0), (r.home, r.away, r.home_score, r.away_score, 1)):
            rows.append(dict(team=t, opp=o, gf=gf, ga=ga, home=h, d=r.date_utc))
    T = pd.DataFrame(rows).sort_values("d"); lg = T.gf.mean()
    def rate(t, home, col, n=None):
        x = T[T.team == t]; xs = x[x.home == home]
        full, split = x[col].mean(), xs[col].mean()
        l10 = x.tail(10)[col].mean()
        return 0.45 * full + 0.2 * split + 0.35 * l10
    sb = get(f"https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={date}")
    inj = {}
    for x in get("https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries")["injuries"]:
        for i in x["injuries"]:
            inj[i["athlete"]["displayName"]] = i["status"]
    sv_cache = {}
    def goalie(aid):
        if aid in sv_cache: return sv_cache[aid]
        try:
            d = get(f"https://site.web.api.espn.com/apis/common/v3/sports/hockey/nhl/athletes/{aid}/stats")
            lab = d["categories"][0]["labels"]; cur = [s for s in d["categories"][0]["statistics"] if s["season"]["year"] == 2027][-1]["stats"]
            z = dict(zip(lab, cur)); sv_cache[aid] = dict(gp=int(z["GP"]), sv=float(z["SV%"]) if z["SV%"] not in ("", "-") else .9, gaa=float(z["GAA"]))
        except Exception: sv_cache[aid] = dict(gp=0, sv=.9, gaa=3.2)
        return sv_cache[aid]
    out = []
    for ev in sb["events"]:
        c = ev["competitions"][0]; side = {t["homeAway"]: t for t in c["competitors"]}
        info = {}
        for k in ("home", "away"):
            t = side[k]; ab = t["team"]["abbreviation"]; pr = (t.get("probables") or [None])[0]
            gl = dict(name="TBD", gp=0, sv=.9, gaa=3.2, status="not announced")
            if pr: gl = {**goalie(pr["playerId"]), "name": pr["athlete"]["displayName"], "status": pr["status"]["name"]}
            info[k] = (ab, gl)
        (hab, hg), (aab, ag) = info["home"], info["away"]
        def exp_goals(att, att_home, dfn, dg):
            gf = rate(att, att_home, "gf"); ga = rate(dfn, 1 - att_home, "ga")
            team_l = gf * ga / lg
            shr = dg["gp"] / (dg["gp"] + 12); sv = shr * dg["sv"] + (1 - shr) * .900
            gfac = (1 - sv) / (1 - .900)
            return team_l * (0.5 + 0.5 * gfac)
        lh = exp_goals(hab, 1, aab, ag); la = exp_goals(aab, 0, hab, hg)
        w = win_probs(lh, la)
        od = c.get("odds", [{}])[0] if c.get("odds") else {}
        gm = g[g.game_id == int(ev["id"])]
        out.append(dict(game=f"{aab} @ {hab}", id=ev["id"], lh=lh, la=la, hg=hg, ag=ag, **w,
                        aml=gm.away_ml.iloc[0] if len(gm) else None, hml=gm.home_ml.iloc[0] if len(gm) else None,
                        pl=gm.puck_line_home.iloc[0] if len(gm) else None, tot=gm.total.iloc[0] if len(gm) else None, home=hab, away=aab))
    pd.DataFrame(out).to_pickle("/tmp/claude-0/s/514432309042/scratchpad/tonight.pkl"); json.dump(inj, open("/tmp/claude-0/s/514432309042/scratchpad/inj.json", "w"))
    for o in out:
        print(f"{o['game']:10} λ {o['la']:.2f}-{o['lh']:.2f} | P(away by2+) {o['a2']:.2f} P(home by2+) {o['h2']:.2f} P(away win) {o['aw']:.2f} | ML {o['aml']}/{o['hml']} tot {o['tot']} | G: {o['ag']['name']} sv{o['ag']['sv']} ({o['ag']['status']}) vs {o['hg']['name']} sv{o['hg']['sv']} ({o['hg']['status']})")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "20261215")
