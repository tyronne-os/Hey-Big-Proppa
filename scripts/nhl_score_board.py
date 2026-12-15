"""Library for the daily board (scripts/nhl_daily_board.py): team records, division/leader/top-3% flags, Poisson helper."""
import math, pandas as pd
LEGS = [('Jack Hughes','NJ',3,'3+ SOG'),('Timo Meier','NJ',3,'3+ SOG'),('Jason Robertson','DAL',3,'O 2.5'),('Wyatt Johnston','DAL',3,'O 2.5'),('Logan Stankoven','CAR',3,'O 2.5'),
        ('Brady Tkachuk','FLA',3,'3+ SOG'),('Mark Scheifele','WPG',2,'O 1.5'),('Erik Karlsson','PIT',2,'O 1.5'),('Kent Johnson','CBJ',2,'O 1.5'),('Alex Laferriere','LA',3,'O 2.5'),
        ('Joel Eriksson Ek','MIN',3,'O 2.5'),('Matt Boldy','MIN',4,'4+ SOG')]
DIV = {'ATL':'BOS BUF DET FLA MTL OTT TB TOR','MET':'CAR CBJ NJ NYI NYR PHI PIT WSH','CEN':'CHI COL DAL MIN NSH STL UTA WPG','PAC':'ANA CGY EDM LA SJ SEA VAN VGK'}

def records(g):
    f = g[g.status == 'STATUS_FINAL']; W, L, GP, PT, OT = {}, {}, {}, {}, {}
    for _, r in f.iterrows():
        for t, s, o in ((r.away, r.away_score, r.home_score), (r.home, r.home_score, r.away_score)):
            GP[t] = GP.get(t, 0) + 1
            if s > o: W[t] = W.get(t, 0) + 1; PT[t] = PT.get(t, 0) + 2
            else:
                L[t] = L.get(t, 0) + 1
                if r.ot_or_so == r.ot_or_so and r.ot_or_so: PT[t] = PT.get(t, 0) + 1; OT[t] = OT.get(t, 0) + 1
    R = pd.DataFrame({'gp': GP, 'w': W, 'l': L, 'pts': PT, 'otl': OT}).fillna(0)       # l includes OT/SO losses
    R['winpct'] = R.w / R.gp; R['losing'] = R.w < R.l; R['ptspct'] = R.pts / (2 * R.gp)
    R['div'] = [next(k for k, v in DIV.items() if t in v.split()) for t in R.index]
    R['leader'] = R.groupby('div').ptspct.rank(ascending=False, method='min') == 1
    R['top3'] = R.winpct.rank(ascending=False, method='min') <= max(1, round(0.03 * len(R)))
    return R

def pois_ge(mu, k): return 1 - sum(math.exp(-mu) * mu ** i / math.factorial(i) for i in range(k))
