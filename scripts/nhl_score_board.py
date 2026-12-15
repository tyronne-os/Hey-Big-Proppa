"""NHL shots-on-goal scoring board (mandated format, see CLAUDE.md). Run scripts/nhl_deepdive.py first (writes tonight/players pickles to the scratchpad path below).
Columns, in this order: Player | Game | Opp goalie (SV%) | Take | Last 10 | Last 10 shot count | Last 10 AVG (pure fact) | Bonuses | PREDICTIVE PROBABILITY (last)."""
import sys, math, pandas as pd
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; S = Path("/tmp/claude-0/s/514432309042/scratchpad")
LEGS = [('Jack Hughes','NJ',3,'3+ SOG'),('Timo Meier','NJ',3,'3+ SOG'),('Jason Robertson','DAL',3,'O 2.5'),('Wyatt Johnston','DAL',3,'O 2.5'),('Logan Stankoven','CAR',3,'O 2.5'),
        ('Brady Tkachuk','FLA',3,'3+ SOG'),('Mark Scheifele','WPG',2,'O 1.5'),('Erik Karlsson','PIT',2,'O 1.5'),('Kent Johnson','CBJ',2,'O 1.5'),('Alex Laferriere','LA',3,'O 2.5'),
        ('Joel Eriksson Ek','MIN',3,'O 2.5'),('Matt Boldy','MIN',4,'4+ SOG')]
DIV = {'ATL':'BOS BUF DET FLA MTL OTT TB TOR','MET':'CAR CBJ NJ NYI NYR PHI PIT WSH','CEN':'CHI COL DAL MIN NSH STL UTA WPG','PAC':'ANA CGY EDM LA SJ SEA VAN VGK'}

def records(g):
    f = g[g.status == 'STATUS_FINAL']; W, L, GP, PT = {}, {}, {}, {}
    for _, r in f.iterrows():
        for t, s, o in ((r.away, r.away_score, r.home_score), (r.home, r.home_score, r.away_score)):
            GP[t] = GP.get(t, 0) + 1
            if s > o: W[t] = W.get(t, 0) + 1; PT[t] = PT.get(t, 0) + 2
            else:
                L[t] = L.get(t, 0) + 1
                if r.ot_or_so == r.ot_or_so and r.ot_or_so: PT[t] = PT.get(t, 0) + 1
    R = pd.DataFrame({'gp': GP, 'w': W, 'l': L, 'pts': PT}).fillna(0)       # l includes OT/SO losses
    R['winpct'] = R.w / R.gp; R['losing'] = R.w < R.l; R['ptspct'] = R.pts / (2 * R.gp)
    R['div'] = [next(k for k, v in DIV.items() if t in v.split()) for t in R.index]
    R['leader'] = R.groupby('div').ptspct.rank(ascending=False, method='min') == 1
    R['top3'] = R.winpct.rank(ascending=False, method='min') <= max(1, round(0.03 * len(R)))
    return R

def pois_ge(mu, k): return 1 - sum(math.exp(-mu) * mu ** i / math.factorial(i) for i in range(k))

def main():
    pg = pd.read_csv(ROOT/'lake/gold/nhl/player_games.csv'); g = pd.read_csv(ROOT/'lake/gold/nhl/games.csv')
    P = pd.read_pickle(S/'players.pkl'); t = pd.read_pickle(S/'tonight.pkl'); R = records(g)
    opp = {}
    for _, r in t.iterrows(): opp[r.home] = (r.away, r.ag); opp[r.away] = (r.home, r.hg)
    rows = []
    for n, tm, k, lab in LEGS:
        x = pg[pg.name == n].sort_values('date_utc'); l = x.tail(10); o, gl = opp[tm]
        l10 = (l.shots_on_goal >= k).mean(); se = (x.shots_on_goal >= k).mean(); po = pois_ge(P[P.name == n].proj.iloc[0], k)
        shr = gl['gp'] / (gl['gp'] + 12); sv = shr * gl['sv'] + (1 - shr) * .9; gw = min(1, max(0, (.915 - sv) / .05))
        base = max(.5, min(.99, .30 * l10 + .20 * se + .15 * po + .35 * min(.99, se * (1 + .30 * (gw - .5))))) * 100
        a, add = [], 0
        if R.loc[tm, 'leader']: add += 7; a.append('div leader +7')
        if R.loc[o, 'losing']: add += 7; a.append(f'{o} losing +7')
        if R.loc[tm, 'leader'] and R.loc[tm, 'top3']: add += 7; a.append('top-3% win% +7')
        cnt = [int(v) for v in l.shots_on_goal]
        rows.append({'Player': n, 'Game': f'{tm} vs {o}', 'Opp goalie': f"{gl['name'].split()[-1]} {gl['sv']:.3f}", 'Take': lab,
                     'Last 10': f'{sum(c >= k for c in cnt)} of 10', 'Last 10 shot count': ', '.join(map(str, cnt)), 'Last 10 AVG': round(sum(cnt) / len(cnt), 1),
                     'Bonuses': ', '.join(a) or '-', 'PREDICTIVE PROBABILITY': f'{round(min(100, base + add))}%', '_s': min(100, base + add)})
    D = pd.DataFrame(rows).sort_values('_s', ascending=False).drop(columns='_s')
    print(D.to_string(index=False)); D.to_csv(S/'board.csv', index=False)

if __name__ == '__main__': main()
