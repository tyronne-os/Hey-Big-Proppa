# NHL deep dive, tonight (2026-12-15), $10 per ticket
Script: `scripts/nhl_deepdive.py` (probable goalies, injuries, goalie SV%, market-anchored win-by-2 model). Prices: moneyline + puck line REAL (DraftKings via ESPN); shots props have lines only (prices estimated).

## Validation (the honest part)
- Win-by-2, market-anchored (total + no-vig ML -> Poisson): calibrated on 535 games.
- Form blend (my adjustment): not better than market-only (log-loss .5658 vs .5579; blend>=+5pts bucket hit .306 vs market .314).
- Shots on goal: model-rated 60-70% overs hit 49% (n=479); 2.5+ lines 40% (n=146). No edge shown.

## Win-by-2 board (lay -1.5), real DK prices
| Game | Side | Real price | Market-only P | Form-blend P (unvalidated) | Opp goalie (SV%) |
|---|---|---|---|---|---|
| NYR @ NJ | NJ -1.5 | +105 | .437 | .565 | Korpisalo .892 (confirmed) |
| CAR @ CBJ | CAR -1.5 | -102 | .457 | .564 | Greaves .896 (confirmed) |
| CGY @ BUF | BUF -1.5 | +160 | .345 | .405 | Wolf .879 (confirmed) |
Tickets at $10: CAR+NJ pays $40.60 (EV -1.89 market-only / +2.94 blend); +BUF pays $105.55 (EV -2.73 / +3.62).

## Top shooters, top-of-division teams (SOG per game; DK line)
CAR: Stankoven 3.00 (2.5), Svechnikov 2.83 (2.5) | NJ: Hughes 3.70 (3.5), Meier 3.52 (3.5) | MIN: Boldy 3.60 (3.5), Eriksson Ek 3.14 (2.5), Kaprizov on IR | DAL: Robertson 3.32 (2.5), Johnston 3.07 (2.5) | FLA: Tkachuk 3.26 (3.5), Reinhart 2.82 (2.5).
