# NBA Predictor - Core Schema Design

## Overview

This document describes the **core 6-table schema** required by the NBA11-13 prompt:

- `teams`
- `players`
- `games`
- `player_stats`
- `injuries`
- `standings`

The ERD diagram is in DBML format at [docs/schema/erd.dbml](docs/schema/erd.dbml).

## Table Purposes

| Table | Purpose | Notes |
|-------|---------|-------|
| `teams` | NBA team master data | Stores StatPal API `team_id` + internal `id` |
| `players` | Player master data | Links to current team via `team_id` FK |
| `games` | Game records | Stores scores, date, season, venue |
| `player_stats` | Per-game player statistics | Unique per (`player_id`, `game_id`) |
| `injuries` | Injury/suspension/rest tracking | Links player/team + dates |
| `standings` | Team standings snapshots | Unique per (`team_id`, `season`, `date`) |

## Relationships

```
teams 1---* players (players.team_id)
teams 1---* games (games.home_team_id, games.away_team_id)
teams 1---* player_stats (player_stats.team_id)
teams 1---* injuries (injuries.team_id)
teams 1---* standings (standings.team_id)

players 1---* player_stats (player_stats.player_id)
players 1---* injuries (injuries.player_id)

games 1---* player_stats (player_stats.game_id)
```

## Index Strategy

Required indexes from the prompt are covered:

- `team_id` indexes: `ix_teams_team_id`, `ix_players_team_id`, `ix_standings_team_id`, `ix_player_stats_team_id`
- `player_id` indexes: `ix_players_player_id`, `ix_player_stats_player_id`, `ix_injuries_player_id`
- `game_id` (match_id) indexes: `ix_games_game_id`, `ix_player_stats_game_id`
- `date` indexes: `ix_games_date`, `ix_standings_date`

Composite indexes for common queries:

- `games (season, date)`
- `player_stats (player_id, game_id)`
- `standings (team_id, season, date)`

## Data Types

SQLite-friendly types are used:

- `INTEGER`: IDs and counts
- `TEXT`: names, statuses, IDs
- `REAL`: percentages and decimals
- `DATE`: YYYY-MM-DD
- `TIMESTAMP`: created/updated timestamps

## Change Log

| Date | Version | Changes |
|------|---------|---------|
| 2026-01-18 | 2.0 | Core 6-table schema aligned to NBA11-13 |
