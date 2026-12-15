# Standing rules (mandates)

## MANDATE: NHL updates always include the two Hockey-Reference tables
- Table 1, skaters: https://www.hockey-reference.com/leagues/NHL_2027_skaters.html (table id `player_stats`) -> `skater_season.csv`
- Table 2, expanded standings: https://www.hockey-reference.com/leagues/NHL_2027_standings.html (table id `expanded_standings`; home/road, OT/SO, vs conference/division, one-goal and 3+ goal games, by month) -> `standings_expanded.csv`
- The URLs never change; the data under them updates.
- Every NHL lake update (nightly 2 AM Central task, or any manual refresh) must run `python scripts/build_nhl_lake.py`, which also runs `scripts/fetch_hockeyref_skaters.py` and `scripts/fetch_hockeyref_standings.py` and writes both CSVs in `lake/gold/nhl/`.
- Fetch each page once per run with a plain User-Agent. Do not hammer it, rotate agents or try to get around blocks. If it refuses, keep the previous CSV and say so in the report.
- The host `www.hockey-reference.com` must stay in the environment network allowlist (environment "PROPPA & MY BOO").
- When the season rolls over, change the year in the URLs in both fetch scripts and here.
- Before any NHL pick, check `pulled_utc` freshness on both files and confirm lineups/goalies/injuries; label prices real vs estimated (see docs/SCOUTING-CHECKLIST.md).

## Other standing rules
- Develop and push only on the session branch; never open a pull request unless asked.
- Never commit secrets (tokens, emails). Never bypass bot protection or network blocks; ask to allow the host instead.

## MANDATE: validate before calling anything an edge (NHL, learned 2026-12-15)
- Backtested on the lake (535 games): market-anchored win-by-2 probabilities are calibrated; adding team-form "adjustments" made them WORSE (log-loss .558 market-only vs .566 blend; when blend > market by 5 pts the hit rate matched the market, not the blend).
- Shots-on-goal: a rolling-average + hit-rate model has NO out-of-sample skill against DraftKings lines (rated 60-70% overs hit 49%). League-wide over rate falls with the line (49.9% at 1.5, 44.5% at 2.5, 43.3% at 3.5).
- So: never present a model probability as an edge unless it beat the market out-of-sample. Show the market-only probability next to any adjusted one, and say plainly when EV is negative. Prop prices from ESPN do not exist (lines only): label them estimated.
