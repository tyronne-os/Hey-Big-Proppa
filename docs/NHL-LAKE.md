# NHL data lake (shots on goal, moneyline, anytime goal)

Built from ESPN's public API by [`scripts/build_nhl_lake.py`](../scripts/build_nhl_lake.py). Season 2026-27, first regular-season game (2026-09-29) through games final on 2026-12-15 (535 final games, 11 more scheduled for the evening of 2026-12-15).

| File | What it holds |
|---|---|
| `lake/gold/nhl/games.csv` | one row per game: teams, score, winner, OT/SO, DraftKings moneyline / puck line / total |
| `lake/gold/nhl/player_games.csv` | one row per skater per game: TOI, goals, assists, **shots on goal**, hits, blocks and more |
| `lake/gold/nhl/props_lines.csv` | DraftKings lines ESPN carries for the three markets: `sog_line` (over/under), `sog_milestone` (1+, 2+, 3+ shots), `anytime_goal` |
| `lake/gold/nhl/_index.csv` | row counts and the build window |

Refresh with `python scripts/build_nhl_lake.py` (about two minutes). Run it before every deep dive.

## Notes that matter when you read the numbers

- ESPN's box-score column `S` is shots on goal. Its `SOG` column is **shootout goals** (stored as `shootout_goals`).
- A shootout game's score includes the shootout-winning goal, but no skater gets credit for it in `goals`. All 42 gaps between team score and skater goals are shootout games.
- ESPN gives player-prop **lines and where they opened, not prices**. Anytime-goal rows list the player but carry no odds. Moneylines are DraftKings prices from ESPN.
- Moneylines on finished games are the last price ESPN stored, which should be close to the close but is not guaranteed to be the closing price.
