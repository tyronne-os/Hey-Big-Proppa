"""
NHL DAILY DEEP DIVE: the ONLY approved format (CLAUDE.md mandate, zero deviation).
  python scripts/nhl_daily_board.py [YYYYMMDD]      # default: today, America/Chicago
Writes docs/boards/NHL-YYYY-MM-DD.md and prints it. Paste that text verbatim.
Sections: A win-by-two board + parlay | B shots, top-of-division teams facing a weak goalie | C Beast Jr (#2 scorer per team)
Rules: TAKE/LEAN/PASS fixed thresholds; score 50-100; +7 division leader, +7 opponent losing record, +7 division leader that is also top-3% win%.
"""
import sys, math, json
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nhl_deepdive as nd
import nhl_score_board as sb

ROOT = Path(__file__).resolve().parent.parent; L = ROOT / "lake" / "gold" / "nhl"
INJ_OUT = ("Out", "Injured Reserve", "Day-To-Day", "Doubtful")

def amer_prof(o): return o / 100 if o > 0 else 100 / -o
def dp(o): return 100 / (o + 100) if o > 0 else -o / (-o + 100)
def fmt_price(o): return f"+{int(o)}" if o > 0 else f"{int(o)}"

def verdict(score, l10, hi_l10, lo_l10, hi=68, lo=60):
    if score >= hi and l10 >= hi_l10: return "TAKE"
    if score >= lo and l10 >= lo_l10: return "LEAN"
    return "PASS"

def md(rows, cols):
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows: out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(out)

def goalie_weak(g):
    shr = g["gp"] / (g["gp"] + 12); sv = shr * g["sv"] + (1 - shr) * .900
    return min(1, max(0, (.915 - sv) / .05)), sv

def goalie_txt(g): return f"{g['name'].split()[-1]} {g['sv']:.3f}" + ("" if g["status"] == "Confirmed" else "*")

def bonuses(R, tm, op):
    a, add = [], 0
    if R.loc[tm, "leader"]: add += 7; a.append("division leader +7")
    if R.loc[op, "losing"]: add += 7; a.append(f"{op} losing record +7")
    if R.loc[tm, "leader"] and R.loc[tm, "top3"]: add += 7; a.append("top-3% win% +7")
    return add, (", ".join(a) or "none")

def main(date):
    g = pd.read_csv(L / "games.csv"); pg = pd.read_csv(L / "player_games.csv"); pr = pd.read_csv(L / "props_lines.csv")
    R = sb.records(g); f = g[g.status == "STATUS_FINAL"].sort_values("date_utc")
    RK = R.sort_values(["ptspct", "winpct"], ascending=False).index.tolist(); rk = {t: i + 1 for i, t in enumerate(RK)}
    nm = lambda t: f"{t} (#{rk[t]})"
    rows = []
    for _, r in f.iterrows():
        for t, o, gf, ga in ((r.away, r.home, r.away_score, r.home_score), (r.home, r.away, r.home_score, r.away_score)): rows.append((t, r.date_utc, gf - ga))
    M = pd.DataFrame(rows, columns=["team", "d", "m"]).sort_values("d")
    lastm = lambda t: list(M[M.team == t].tail(10).m.astype(int))
    w2s = lambda t: float((M[M.team == t].m >= 2).mean())
    inj = {i["athlete"]["displayName"]: i["status"] for x in nd.get("https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries")["injuries"] for i in x["injuries"]}
    sb_ = nd.get(f"https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={date}")
    cache = {}
    def goalie(aid):
        if aid in cache: return cache[aid]
        try:
            d = nd.get(f"https://site.web.api.espn.com/apis/common/v3/sports/hockey/nhl/athletes/{aid}/stats")
            lab = d["categories"][0]["labels"]; cur = [s for s in d["categories"][0]["statistics"] if s["season"]["year"] == 2027][-1]["stats"]; z = dict(zip(lab, cur))
            cache[aid] = dict(gp=int(z["GP"]), sv=float(z["SV%"]) if z["SV%"] not in ("", "-") else .9)
        except Exception: cache[aid] = dict(gp=0, sv=.9)
        return cache[aid]
    games = []
    for ev in sb_["events"]:
        c = ev["competitions"][0]; side = {t["homeAway"]: t for t in c["competitors"]}; info = {}
        for k in ("home", "away"):
            t = side[k]; pb = (t.get("probables") or [None])[0]
            gl = dict(name="TBD", gp=0, sv=.9, status="Not announced")
            if pb: gl = {**goalie(pb["playerId"]), "name": pb["athlete"]["displayName"], "status": pb["status"]["name"]}
            info[k] = (t["team"]["abbreviation"], gl)
        d = nd.get(f"https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/summary?event={ev['id']}")["pickcenter"][0]
        games.append(dict(time=datetime.strptime(ev["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("America/Chicago")).strftime("%-I:%M %p CT"), id=int(ev["id"]), home=info["home"][0], away=info["away"][0], hg=info["home"][1], ag=info["away"][1], spread=d["spread"],
                          hpl=d["homeTeamOdds"].get("spreadOdds"), apl=d["awayTeamOdds"].get("spreadOdds"), hml=d["homeTeamOdds"]["moneyLine"], aml=d["awayTeamOdds"]["moneyLine"], total=d["overUnder"]))
    opp = {}; tmap = {}
    for x in games: opp[x["home"]] = (x["away"], x["ag"]); opp[x["away"]] = (x["home"], x["hg"]); tmap[x["home"]] = tmap[x["away"]] = x["time"]
    out = [f"# NHL DAILY DEEP DIVE, {datetime.strptime(date, '%Y%m%d').strftime('%a %b %d, %Y')}", "",
           "Format is fixed (CLAUDE.md mandate). (#n) = team's league rank by points % (win % breaks ties). Times are Central. All prices are real DraftKings American odds via ESPN (win-by-two from the game odds, shots from ESPN's prop feed). * = goalie expected, not confirmed.", ""]
    # ---------------- A: win by two
    A = []
    for x in games:
        ph = dp(x["hml"]); pa = dp(x["aml"]); ph /= ph + pa
        sbest = min((abs(nd.win_probs(x["total"] * s, x["total"] * (1 - s))["hw"] - ph), s) for s in np.linspace(.25, .75, 201))[1]
        w = nd.win_probs(x["total"] * sbest, x["total"] * (1 - sbest))
        lay_home = x["spread"] == -1.5
        tm, op = (x["home"], x["away"]) if lay_home else (x["away"], x["home"]); price = x["hpl"] if lay_home else x["apl"]; pm = w["h2"] if lay_home else w["a2"]
        og = x["ag"] if lay_home else x["hg"]; gw, _ = goalie_weak(og)
        lm = lastm(tm); n2 = sum(v >= 2 for v in lm)
        base = 50 + 50 * (.30 * n2 / max(1, len(lm)) + .20 * w2s(tm) + .25 * pm + .25 * gw)
        add, btxt = bonuses(R, tm, op); sc = min(100, base + add)
        rec = R.loc[tm]; vd = verdict(sc, n2, 5, 4)
        A.append(dict(_s=sc, _vd=vd, _tm=tm, _price=price, _p=price, Team=nm(tm), Game=f"{nm(x['away'])} @ {nm(x['home'])}, {x['time']}", Goalie=goalie_txt(og), Take=f"**{vd}** {tm} -1.5 ({fmt_price(price)})", _n2=n2, _avg=sum(lm) / len(lm),
                      **{"Last 10 (win by 2+)": f"{n2} of 10", "Last 10 margins": ", ".join(f"{v:+d}" for v in lm), "Last 10 AVG margin": f"{sum(lm)/len(lm):+.1f}",
                         "Win %": f"{rec.winpct:.3f} ({int(rec.w)}-{int(rec.l-rec.otl)}-{int(rec.otl)})", "Bonuses": btxt, "PREDICTIVE PROBABILITY": f"{round(sc)}%"}))
    A.sort(key=lambda r: (-r["_n2"], -r["_avg"]))   # MANDATE: best last-10 win-by-2 count first; tiebreak last-10 AVG margin
    cols = ["Team", "Game", "Goalie", "Take", "Last 10 (win by 2+)", "Last 10 margins", "Last 10 AVG margin", "Win %", "Bonuses", "PREDICTIVE PROBABILITY"]
    cols_show = ["Team (lays -1.5)" if c == "Team" else ("Opp goalie (SV%)" if c == "Goalie" else c) for c in cols]
    rowsA = [{("Team (lays -1.5)" if c == "Team" else ("Opp goalie (SV%)" if c == "Goalie" else c)): r[c] for c in cols} for r in A]
    out += ["## A. WIN BY TWO (-1.5), ranked by last 10 games won by 2+ (tiebreak: last-10 AVG margin)", "", md(rowsA, cols_show), ""]
    take = [r for r in A if r["_vd"] == "TAKE"]
    if take:
        dec = np.prod([1 + amer_prof(r["_price"]) for r in take]); legs = " + ".join(f"{r['_tm']} -1.5 ({fmt_price(r['_price'])})" for r in take)
        out += [f"**WIN-BY-TWO PARLAY, $10:** {legs} -> pays **${10 * dec:.2f}** (profit ${10 * dec - 10:.2f}).", ""]
    else: out += ["**WIN-BY-TWO PARLAY:** NO TAKE LEGS TODAY. PASS.", ""]
    # ---------------- shots helpers
    sf = pg.groupby(["game_id", "team"]).shots_on_goal.sum().reset_index(); mm = sf.merge(sf, on="game_id", suffixes=("", "_o")); mm = mm[mm.team != mm.team_o]
    sa = mm.groupby("team_o").shots_on_goal.mean(); lgsf = sf.shots_on_goal.mean()
    pg["pts"] = pg.goals + pg.assists
    S = pg[pg.pos != "G"].groupby(["team", "name", "athlete_id"]).agg(gp=("pts", "size"), sog=("shots_on_goal", "mean"), ppg=("pts", "mean"), pts=("pts", "sum")).reset_index()
    S = S[(S.gp >= 15) & ~S.name.map(lambda n: inj.get(n, "") in INJ_OUT)]
    S["rk_sog"] = S.groupby("team").sog.rank(ascending=False, method="first"); S["rk_pts"] = S.groupby("team").ppg.rank(ascending=False, method="first")
    gid = {x["home"]: x["id"] for x in games}; gid.update({x["away"]: x["id"] for x in games})
    lines = pr[pr.market == "sog_line"].drop_duplicates(["game_id", "athlete_id"])
    def prop_price(gid_, aid, line, k):
        """Real DraftKings price from ESPN propBets: the shots-total OVER for O x.5 legs, the k+ milestone otherwise."""
        if "price" not in pr.columns: return None
        q = pr[(pr.game_id == gid_) & (pr.athlete_id == aid)]
        if line < 3.5 and "side" in pr.columns:
            o = q[(q.market == "sog_line") & (q.side == "over")]
            if len(o) and o.price.iloc[0] == o.price.iloc[0]: return int(str(o.price.iloc[0]).replace("+", ""))
        m = q[(q.market == "sog_milestone") & (q.line == k)]
        if len(m) and m.price.iloc[0] == m.price.iloc[0]: return int(str(m.price.iloc[0]).replace("+", ""))
        return None
    def shots_rows(cands):
        res = []
        for _, p in cands.iterrows():
            tm = p.team; o, og = opp[tm]
            ln = lines[(lines.game_id == gid[tm]) & (lines.athlete_id == p.athlete_id)]
            if ln.empty: continue
            line = float(ln.line.iloc[0]); k = int(math.ceil(line)) if line < 3.5 else int(math.floor(line))
            lab = f"O {line:g}" if line < 3.5 else f"{k}+ SOG"
            px = prop_price(gid[tm], p.athlete_id, line, k)
            if px is not None: lab += f" ({fmt_price(px)})"
            x = pg[pg.athlete_id == p.athlete_id].sort_values("date_utc"); l = x.tail(10); cnt = [int(v) for v in l.shots_on_goal]
            l10 = sum(c >= k for c in cnt); se = (x.shots_on_goal >= k).mean()
            mu = (.5 * x.shots_on_goal.mean() + .5 * np.mean(cnt)) * ((sa[o] / lgsf) * .6 + .4); po = sb.pois_ge(mu, k)
            gw, _ = goalie_weak(og); base = max(.5, min(.99, .30 * l10 / 10 + .20 * se + .15 * po + .35 * min(.99, se * (1 + .30 * (gw - .5))))) * 100
            add, btxt = bonuses(R, tm, o); sc = min(100, base + add); vd = verdict(sc, l10, 6, 5)
            res.append(dict(_px=px, _s=sc, _vd=vd, _n=p["name"], _l10=l10, _avg=float(np.mean(cnt)), Player=p["name"], Game=f"{nm(tm)} vs {nm(o)}, {tmap[tm]}", **{"Opp goalie (SV%)": goalie_txt(og)}, Take=f"**{vd}** {lab}", **{"Last 10": f"{l10} of 10", "Last 10 shot count": ", ".join(map(str, cnt)),
                       "Last 10 AVG": f"{np.mean(cnt):.1f}", "Bonuses": btxt, "PREDICTIVE PROBABILITY": f"{round(sc)}%"}))
        # MANDATE: best last-10 hit count first; tiebreak last-10 AVG, then score
        return sorted(res, key=lambda r: (-r["_l10"], -r["_avg"], -r["_s"]))
    scol = ["Player", "Game", "Opp goalie (SV%)", "Take", "Last 10", "Last 10 shot count", "Last 10 AVG", "Bonuses", "PREDICTIVE PROBABILITY"]
    # B: teams in top 2 of their division AND facing a weak goalie (shrunk SV% < .900)
    topteams = [t for t in opp if R.loc[t, "div"] and (R[R["div"] == R.loc[t, "div"]].ptspct.rank(ascending=False, method="min")[t] <= 2) and goalie_weak(opp[t][1])[1] < .900]
    B = shots_rows(S[S.team.isin(topteams) & (S.rk_sog <= 2)])
    out += ["## B. SHOTS ON GOAL, top-2-in-division teams facing a weak goalie (shrunk SV% under .900), their top 2 shooters, ranked by last 10 (tiebreak: last-10 AVG, then score)", "",
            f"Teams: {', '.join(sorted(topteams)) or 'none'}", "", md(B, scol) if B else "No qualifying players.", ""]
    def ticket(rows_, title):
        tk = [r for r in rows_ if r["_vd"] == "TAKE"]
        if not tk: return [f"**{title}:** NO TAKE LEGS. PASS.", ""]
        legs = "; ".join(r["Player"] + " " + r["Take"].replace("**TAKE** ", "") for r in tk)
        if all(r["_px"] is not None for r in tk):
            d = float(np.prod([1 + amer_prof(r["_px"]) for r in tk])); tot = f"+{round((d - 1) * 100):,}" if d >= 2 else f"{round(-100 / (d - 1))}"
            return [f"**{title} ({len(tk)} legs):** {legs} -> total odds **{tot}**, $10 pays **${10 * d:,.2f}** (legs from the same game are repriced by DraftKings as a Same Game Parlay).", ""]
        return [f"**{title} ({len(tk)} legs):** {legs} (a leg has no posted price; check DraftKings).", ""]
    out += ticket(B, "SHOTS TICKET B")
    # C: Beast Jr
    C = shots_rows(S[S.team.isin(opp.keys()) & (S.rk_pts == 2)])[:10]
    out += ["## C. BEAST JR, the #2 scorer (points per game) on each team, top 10 by last 10 (tiebreak: last-10 AVG, then score)", "", md(C, scol), ""]
    out += ticket(C, "BEAST JR TICKET")
    out += ["## RULES AND HONESTY NOTE (printed every day)", "",
            "- TAKE = score 68+ and the last-10 hit count at the bar (win-by-two 5+, shots 6+). LEAN = score 60-67 and last-10 at 4+ (win-by-two) or 5+ (shots). Everything else PASS.",
            "- Score 50-100, capped at 100. Shots base: 30% last-10 rate, 20% season rate, 15% projected-shots Poisson, 35% goalie-weighted season rate. Win-by-two base: 50 + 50 x (30% last-10 win-by-2 rate, 20% season win-by-2 rate, 25% market-only chance, 25% opposing-goalie weakness).",
            "- Bonuses, +7 each: division leader; opposing team has a losing record (wins fewer than losses incl. OT/SO); division leader that is also top 3% in win% (1 of 32 teams). Last 10 AVG is the plain mean, no adjustment.",
            "- Shots lines at 3.5 or higher are stepped down one to the milestone market (3.5 -> 3+ SOG). Shots prices are real DraftKings odds from ESPN's prop feed: the over price for O x.5 legs, the milestone price for 3+ legs. Prices move; confirm on DraftKings before betting.",
            "- Backtest on this season: goalie strength and team win% did NOT move shot-over rates (goalie corr -0.002), and my shots model had no out-of-sample edge. For win-by-two, the opponent-losing bonus did nothing (the market already prices it); the division-leader bonus showed a small lift (43.5% vs market 34.6%, 85 games, not yet reliable). With REAL DraftKings prices on past games: shots overs returned about -10% at every line (1.5, 2.5, 3.5), overs on players who hit 7+ of their last 10 returned about -11%, and unders about -4%. The score ranks consistency; it is NOT a verified probability.", ""]
    text = "\n".join(out)
    d = datetime.strptime(date, "%Y%m%d").strftime("%Y-%m-%d"); (ROOT / "docs" / "boards").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "boards" / f"NHL-{d}.md").write_text(text); print(text)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else datetime.now(ZoneInfo("America/Chicago")).strftime("%Y%m%d"))
