# ESPN data source

ESPN's public site API replaces StatPal as the source of game schedule and results
(the StatPal key stopped working in November 2026: HTTP 401).

- Endpoint: `https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=YYYYMMDD`
- No API key. The API is unofficial: no documentation, no SLA, format may change.
- One request per day; date ranges (`dates=A-B`) return HTTP 400.
- Code: `src/espn/client.py` (fetch + parse), `scripts/backfill_espn.py` (load into `games`).

## Usage

```bash
# 2025-26 season start through today (default)
python -m scripts.backfill_espn

# Specific range, without writing to the database
python -m scripts.backfill_espn --start-date 2026-11-01 --end-date 2026-11-10 --dry-run
```

Re-running is safe: games are upserted by ESPN event id, so scheduled games pick up
their final score on a later run.

## Semantics of the `games` table when loaded from ESPN

| Column | Meaning |
|---|---|
| `game_id` | ESPN event id (integer) |
| `date` | Calendar day of tip-off in US Eastern time, not UTC |
| `season` | Start year of the season: 2025 = 2025-26. ESPN reports the end year (2026) |
| `home_team_id`, `away_team_id` | `teams.id`; teams are keyed by canonical abbreviation (`src/teams.py`) |
| `home_score`, `away_score` | NULL unless the game has started. ESPN's `0`-`0` for unplayed games is not stored |
| `status` | `Finished`, `After Over Time` (final, more than 4 periods), `Scheduled`, `In Progress`, `Postponed`, `Cancelled`, `Suspended` |

### What is included

- Regular season (ESPN season type 2), including the NBA Cup championship game.
  That game does not count in the official standings, so its two teams show 83
  regular-season games (2025-26: Knicks and Spurs).
- Play-in tournament (type 5) and playoffs (type 3).

The table has no season-type column, so these are distinguishable only by date.

### What is excluded

- Preseason (type 1).
- All-Star events, and any game where a side is not one of the 30 NBA teams.

A postponed game keeps its own row with status `Postponed` and no score; the
rescheduled game is a separate ESPN event with a different id.

## Raw cache

Responses are saved to `data/raw/espn/scoreboard/YYYYMMDD.json` (gitignored), but
only for past days on which every game is settled. Today and days with upcoming
or live games are always re-fetched. Use `--no-cache` to bypass the cache.

## Not yet migrated

Standings, rosters, injuries and player season stats still point at StatPal
(`scripts/collect_standings.py`, `scripts/ingest/*`, `scripts/collect_daily.py`).
ESPN has endpoints for standings, rosters and injuries; they are not wired in yet.
