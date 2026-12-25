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
- So: never present a model probability as an edge unless it beat the market out-of-sample. Show the market-only probability next to any adjusted one, and say plainly when EV is negative.
- CORRECTED 2026-12-15: ESPN's propBets feed DOES carry real DraftKings prices (`odds.american`). The lake stores them in `props_lines.csv` (`price`, `open_price`, `side`). Use real prices; never estimate a prop price when the lake has one.
- Real-price backtest (7,739 past shots overs): overs returned about -10% at every line; overs on players hitting 7+ of their last 10 returned about -11%; unders about -4%.

## MANDATE: NHL shots-on-goal board format and scoring (set 2026-12-15; applies to every NHL board)
- Language is deterministic: every leg says TAKE, LEAN or PASS and the exact market ("O 2.5", "3+ SOG"). No hedging in the Take column.
- Column order, always: Player | Game | Opp goalie (SV%) | Take | Last 10 (e.g. "8 of 10") | Last 10 shot count | **Last 10 AVG (pure fact, the plain mean of those ten counts)** | Bonuses | **PREDICTIVE PROBABILITY (always the last column)**.
- Score scale 50-100, capped at 100. Base = 30% last-10 hit rate + 20% season hit rate + 15% projected-shots Poisson + 35% goalie-weighted season rate (goalie strength = opposing starter's SV%, shrunk toward .900 by GP/(GP+12)).
- Bonuses, +7 each: (1) player's team is its division leader (points %); (2) opposing team has a losing record (wins < losses incl. OT/SO losses); (3) division leader that is also top 3% in win% (1 team of 32) .
- Always print the honesty note beneath the board: the bonuses and goalie weight did NOT predict shot overs in the lake backtest (goalie corr -0.002; team win% flat), so the score ranks consistency, it is not a true probability. (Superseded: shots legs now carry real DraftKings prices.)
- Implemented in `scripts/nhl_score_board.py` (run `scripts/nhl_deepdive.py` first).

## MANDATE (HARD-CODED, ZERO DEVIATION): the daily NHL deep dive is this exact board, every day
- The ONLY approved output is what `python scripts/nhl_daily_board.py [YYYYMMDD]` prints (also saved to `docs/boards/NHL-YYYY-MM-DD.md`). Paste that text VERBATIM. Do not reorder columns, rename headings, add or drop sections, soften TAKE/LEAN/PASS, or rewrite the honesty note. Commentary goes only AFTER the pasted board and must be short.
- Sections, always in this order: A win-by-two board (every game; Last 10 win-by-2 count, Last 10 margins, Last 10 AVG margin, Win % with record, Bonuses, PREDICTIVE PROBABILITY last) + the $10 parlay of TAKE legs at real prices; B shots for top-2-in-division teams facing a weak goalie; C Beast Jr (#2 scorer per team); rules and honesty note.
- Any change to the format, thresholds or bonuses is made in `scripts/nhl_daily_board.py` only when the user asks, and this file is updated in the same commit.
- This supersedes the earlier shots-board mandate above (same rules, now enforced by the script). Win-by-two uses the same three +7 bonuses.

## MANDATE (ZERO DEVIATION): win-by-two sort order, league rank, Central time (set 2026-12-15)
- Section A is ALWAYS sorted by "Last 10 (win by 2+)" count, highest first; ties broken by Last 10 AVG margin, highest first. Not by score, not by price.
- Every team name carries its league rank in parentheses, e.g. `NJ (#2)`: rank by points % across all 32 teams, win % breaking ties. Every game shows its start time in Central Time (e.g. `6:00 PM CT`).
- These are the ONLY additions to the format. Nothing else changes unless the user asks. Enforced in `scripts/nhl_daily_board.py`.

## MANDATE (ZERO DEVIATION): shots sections sorted by last 10 (set 2026-12-15)
- Sections B and C are ALWAYS sorted by "Last 10" hit count, highest first; ties broken by Last 10 AVG (highest first), then by PREDICTIVE PROBABILITY. Every game cell carries both teams' league rank (#n) and the start time in Central Time.
- Section C picks every team's #2 scorer on the slate, sorts them this way, and shows the top 10.
- Enforced in `scripts/nhl_daily_board.py`. Nothing else changes unless the user asks.

## MANDATE: real DraftKings prices on every leg (set 2026-12-15)
- Every shots leg on the daily board shows its real DraftKings price in the Take cell, e.g. `**TAKE** O 2.5 (-135)`: the shots-total OVER price for O x.5 legs, the milestone price for 3+ legs. Shots tickets B and C print their total odds and the $10 payout, with the Same Game Parlay repricing note.
- Source: ESPN propBets `odds.american`, stored by `scripts/build_nhl_lake.py` in `props_lines.csv`. The board's header and rules note say all prices are real DraftKings odds.

## STANDING NOTE: the user's sportsbooks (set 2026-12-24)
- The user bets on **bet365 first, sometimes DraftKings. No FanDuel.** Build tickets for bet365 first.
- ESPN's feed carries **only DraftKings** (checked 2026-12-24: core odds lists provider 100 only). So every price we show is a DraftKings price: label it "DraftKings" and tell the user to confirm the bet365 price before betting. Never present a DraftKings price as a bet365 price.
- DECIDED 2026-12-24: the user chose to use the free DraftKings prices (ESPN) as the stand-in for bet365 rather than pay for a bet365 feed. Keep every price labeled "DraftKings" and remind the user to confirm the bet365 number.
- A dormant fetcher exists for later: `scripts/fetch_bet365_nhl.py` (SportsGameOdds, `X-Api-Key` header injected by the network proxy). The Odds API has no NHL bet365 (AU AFL/NRL only). SportsGameOdds names bet365 only on Pro ($299/mo) and above; its free tier has no bet365. Do not set it up unless the user asks. Never scrape bet365 or get around its bot protection.

## MANDATE (ZERO DEVIATION): the NBA lake (set 2026-12-24)
- Every NBA update runs `python scripts/build_nba_lake.py` with no arguments: a COMPLETE rebuild from ESPN of teams, standings, rosters, injuries, transactions (trades flagged), mid-season team changes, every game with DraftKings odds and prices, every box score with starter flags, each team's last starting five, and every DraftKings prop with real prices. "Today" is the America/Chicago date. See `docs/NBA-LAKE.md`.
- Before any NBA pick: the lake must be rebuilt the same day; check each player against `rosters.csv` (current team), `injuries.csv` (Out / Day-To-Day) and `lineups.csv` (starter last game). ESPN has no projected lineups: say so and confirm starters near tip-off. Apply docs/SCOUTING-CHECKLIST.md (no traded, injured or stale players).
- Prices are DraftKings (ESPN). Label them "DraftKings"; the user bets bet365 first.
- NHL is PAUSED (2026-12-24, user's request): the 2 AM NHL task and the Dec 26 noon board run are disabled. Resume only when the user says.

## MANDATE (ALL SPORTS): winners only (set 2026-12-25)
- Never bet ON a team with a losing record, or on an offensive prop of a player from one. Losing = fewer wins than losses (NHL: losses include OT/SO, same definition as the board). Exactly .500 is allowed but must be flagged.
- Prefer division leaders first, then teams in the playoff hunt. Check records on the day, before building any ticket, and show each team's record.
- Every leg must be backed by data shown to the user: season hit rate, last-8 hit rate and the opponent's defense. When the user asks for a report, explain every leg (1,500 words minimum).
- This rule decides who we pick; it is not proof of value. Winning teams' prices already include their record, so keep showing the hit chance and flag thin prices.

## MANDATE: Central times and touchdown logs (set 2026-12-25)
- Every ticket, board and report shows each game's start time in Central Time.
- Every NFL deep dive runs `python scripts/nfl_td_log.py <ESPN abbreviations>` for the teams playing and reports how, when (quarter) and through whom each team scores and what it allows. Output: `lake/gold/nfl/td_log_2026.csv`.
