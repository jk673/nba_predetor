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

## Daily update (local)

Games are refreshed on the local machine, not in GitHub Actions: the repository
has no hosted database, so data collected on a runner would be discarded.

```bash
scripts/install_daily_timer.sh            # install a systemd user timer (17:00 local time)
scripts/install_daily_timer.sh --remove   # remove it
NBA_UPDATE_TIME=08:30 scripts/install_daily_timer.sh   # choose another time
```

The timer runs `python -m scripts.backfill_espn --days 7 --days-ahead 7`: it
re-reads the last 7 days (picking up final scores and rescheduled games) and
stores the next 7 days of schedule so upcoming games can be predicted.

- 17:00 KST is after the last US game of the previous night has finished.
- `Persistent=true`: if the machine (or WSL) was off at the scheduled time, the
  run happens at the next start. Longer gaps heal themselves through the 7-day
  window; for anything older, run the backfill with `--start-date`.
- Requires systemd in WSL (`[boot] systemd=true` in `/etc/wsl.conf`). The timer
  only fires while WSL is running.
- Logs: `journalctl --user -u nba-espn-update.service`.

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

## Stored coverage (2026-11-11)

Loaded for PRD section 5-B (past results). 33,733 games, 30 teams, no failed days.

| Seasons | Notes |
|---|---|
| 2000-01 to 2003-04 | 29 teams (Charlotte Bobcats joined in 2004-05) |
| 2004-05 to 2010-11 | 1,230 regular-season games each, plus playoffs |
| 2011-12 | Lockout: 66-game season, 1,074 completed games |
| 2012-13 to 2018-19 | 1,230 regular-season games each, plus playoffs (2012-13: one game cancelled) |
| 2019-20 | Shortened by COVID: 1,143 completed games; resumed games were played at a neutral site |
| 2020-21 | 72-game season: 1,171 completed games |
| 2021-22 to 2025-26 | 1,230 regular-season games each, plus play-in and playoffs |
| 2026-27 | In progress; refreshed by the daily timer |

Seasons before 2000-01 are not loaded. ESPN has them, but coverage thins out
(a January 1993 day returns one game, 1990 returns none) and was not checked.

### Relocated and renamed franchises

`teams` has one row per current franchise. Historical games are stored under
that row (`src/teams.py`, `TEAM_ABBR_ALIASES`):

| ESPN label in old data | Stored as |
|---|---|
| `SEA` Seattle SuperSonics (to 2007-08) | `okc` |
| `VAN` Vancouver Grizzlies (2000-01) | `mem` |
| `NJ` New Jersey Nets (to 2011-12) | `bkn` |
| `CHA` Charlotte Hornets (to 2001-02) and Charlotte Bobcats (2004-05 to 2013-14) | `cha` |
| `NO` New Orleans Hornets (from 2002-03) | `no` |

The original Charlotte Hornets moved to New Orleans in 2002, but ESPN labels
their Charlotte seasons `CHA`, so 2001-02 `cha` and 2002-03 `no` are the same
roster. Elo ratings reset every season, so this does not affect them; a model
that carries team strength across seasons must handle it.

### Duplicate listings

ESPN's older days sometimes list one game twice under a second event id
(found: 2001-04-03, 2002-03-02 as 0-0 finals; 2003-01-04 with the real score).
The loader stores one game per home/away pair per day and skips finals without
a winner (`duplicate_matchup`, `final_without_winner` in the run summary).

Known limitation: the `games` table has no neutral-site flag. Neutral-site games
(the 2020 restart, international games, NBA Cup semifinals and final) are stored
with ESPN's designated home team even though there is no real home court. The
raw cache keeps ESPN's `neutralSite` field, so this can be added without
re-downloading.

Skipped events across all seasons: preseason, All-Star games, and Rising Stars
(USA vs World).

## Raw cache

Responses are saved to `data/raw/espn/scoreboard/YYYYMMDD.json` (gitignored, about
550 MB for 2000-2026), but
only for past days on which every game is settled. Today and days with upcoming
or live games are always re-fetched. Use `--no-cache` to bypass the cache.

## Not yet migrated

Standings, rosters, injuries and player season stats still point at StatPal
(`scripts/collect_standings.py`, `scripts/ingest/*`, `scripts/collect_daily.py`,
`scripts/daily_automated_collection.py`). The GitHub Actions workflow that ran
the StatPal daily collection has been removed.
ESPN has endpoints for standings, rosters and injuries; they are not wired in yet.
