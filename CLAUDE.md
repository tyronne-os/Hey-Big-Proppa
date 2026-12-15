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
