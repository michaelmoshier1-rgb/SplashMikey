# SplashMikey Props

NBA and NHL player props, scanned every morning at 8 AM ET (FanDuel lines via SportsGameOdds).

- `pm/` the model: NBA (ESPN box scores) and NHL (NHL API) projections, pricing blended with the market, locks, closes, grades.
- `.github/workflows/props.yml` runs it each morning; the 8 AM scan happens once a day.
- `docs/` the page: Plays, Results, Model. `docs/notes.json` holds Claude's morning notes on each value play.
- Secret needed: `SGO_API_KEY` (Settings → Secrets and variables → Actions).

+Early (`pm/early.py`, `early.yml`): predicts where opening lines will close (NCAAB spreads and totals, NHL totals) and locks within minutes of open. Reads Cukey, never writes to it.
