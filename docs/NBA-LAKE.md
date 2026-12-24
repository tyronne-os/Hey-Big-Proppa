# NBA data lake (ESPN), `lake/gold/nba/`

Rebuilt completely by `python scripts/build_nba_lake.py` (about 45 s): 2026-27 regular season from the Oct 20 opener to today plus tomorrow's slate (America/Chicago dates).

| File | What it holds |
|---|---|
| `teams.csv` | 30 teams: ESPN id, abbreviation, name, conference |
| `standings.csv` | W-L, win %, seed, games behind, home, road, vs division and conference, last 10, streak, PPG and opponent PPG |
| `rosters.csv` | Every player on every roster now: position, jersey, age, experience, status, salary, injury status |
| `injuries.csv` | ESPN injury report: Out / Day-To-Day, date, short and long notes |
| `transactions.csv` | Every 2026 NBA transaction ESPN lists; `is_trade` flags trades |
| `team_changes.csv` | Players who played for 2+ teams in box scores this season, in order |
| `games.csv` | Every game: score, winner, DraftKings moneyline, spread and total with prices |
| `player_games.csv` | Every player row of every final box score: starter, DNP and reason, minutes, PTS, REB, AST, FG/3PT/FT made-attempted, STL, BLK, TOV, PF, +/- |
| `lineups.csv` | Each team's most recent actual starting five, starts in its last 10, today's injury status, still on roster |
| `props_lines.csv.gz` | Every DraftKings player prop ESPN carries, with real prices; Total markets labeled over/under |

Build checks (2026-12-24): 30 teams; 453 finals, all with odds and box scores; player points reconcile to the score in 906/906 team-games; exactly 5 starters in 906/906; 191,285 props, 100% priced.

Limits: ESPN publishes no projected lineups before tip-off, so `lineups.csv` is the last real starting five, cross-checked with injuries. Confirm starters near tip-off. ESPN carries only DraftKings prices; the user bets bet365 first.
