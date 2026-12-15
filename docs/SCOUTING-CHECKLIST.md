# Scouting checklist (NFL and NBA)

Written after the Week 14 PIT @ JAX scouting, where several inputs were stale or unchecked and skewed the picks. Code: [`backend/availability.py`](../backend/availability.py).

## What went wrong in Week 14 (10 errors, 3 root causes)

**1. Players who would not play or not in that role (4 errors)**
- Aaron Rodgers was used as PIT's QB. He last threw in Week 11; Mason Rudolph started Weeks 12 and 13 and was QB1 on the Week 14 depth chart.
- Parker Washington (JAX WR, ruled out) appeared on the first prop board.
- Chris Rodriguez was called JAX's RB2. The Week 14 depth chart had him at RB4 behind Tuten, J.K. Dobbins and Ameer Abdullah.
- Two PIT cornerbacks listed out (Echols, Kent) were treated as starters; the starters (Ramsey, Dean, Samuel) were healthy.

**2. Stale or wrong-season data (3 errors)**
- The player-prop board kept only players seen in the last 3 weeks, which let a benched QB through.
- J.K. Dobbins was credited with 153 carries and 772 yards. That was last season's file; his 2026 line is 99 carries for 324 yards.
- A cached 2026 stats file stopped at Week 6 while games had reached Week 14, and nothing flagged the gap.

**3. Judging matchups on one number (3 errors)**
- JAX was called stingy against tight ends on yards; it had allowed five TE touchdowns.
- "Under 37.5" came from PIT's low-scoring games and ignored JAX's high-scoring home games.
- PIT's road record (2-4) and JAX's home record (5-1) were left out of the first read.

## What the guard now does

- `availability.check()` rejects players who are out or doubtful, who are not on the current depth chart, who did not play in the team's last two games, or who sit below the role a prop assumes (QB must be QB1; RB at most RB3; WR at most WR4; TE at most TE2).
- A questionable player stays bettable but is flagged ("legs void if he sits"). A player new to the team is flagged `NEW_TO_TEAM` (size down).
- `availability.data_freshness()` compares the newest stat week with the newest finished game; `lag > 0` means stop and sync.
- `availability.defense_profile()` returns yards **and** touchdowns allowed per position, split home and road, with a league touchdown rank.
- The head-to-head boards (`/api/h2h/game`) now drop players the guard rejects.
- Endpoints: `POST /api/scout/audit` (check a ticket's legs before betting) and `GET /api/scout/defense/{team}`.

## Before any NFL ticket (Thursday)

1. Run `lake_sync.run()`; confirm `data_freshness().lag == 0`.
2. Audit every leg with `/api/scout/audit`. Do not bet OUT, DOUBTFUL, NOT_ACTIVE or STALE legs.
3. Read `defense_profile` for both teams: touchdowns and home/road, not yards alone.
4. Re-check inactives about 90 minutes before kickoff for every QUESTIONABLE leg.
5. Label every price as real (from the book or ESPN) or an estimate.

## Before any NBA ticket (same rules, different words)

ESPN's NBA scoreboard and summary endpoints (`site.api.espn.com/apis/site/v2/sports/basketball/nba/...`) are reachable from this environment. The NBA tables are not built yet, so these checks are manual until `availability.Rules` gets an NBA entry.

1. **Starting lineup:** confirm the five starters about 30 minutes before tip. A player on the injury report as questionable who does not start is a minutes risk.
2. **Injury status:** Out and Doubtful are no bets. Questionable means wait for the lineup.
3. **Minutes and role:** use the last 5 games *with the same lineup*. When a star is out, use only games he missed (the same method that worked for Washington's absence).
4. **Rest:** the second night of a back-to-back and load management cut minutes, so lower the over lines.
5. **Blowout risk:** starters sit the fourth quarter in lopsided games. For a big spread, lean toward unders on star minutes and passing-and-scoring overs.
6. **Pace and defense by position:** use points, rebounds and assists allowed to each position, split home and road, over the last 5 to 10 games.
7. **Season label:** confirm every stat row is this season (2026-27), not last.
8. **Prices:** ESPN gives lines, often without prices. Mark estimates as estimates.
