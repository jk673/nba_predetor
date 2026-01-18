-- ============================================
-- NBA Predictor - Index Creation Script
-- ============================================
-- Version: 2.0
-- Database: SQLite
-- Description: Creates indexes per NBA11-13 prompt
-- Usage: Run via src/db/initialize.py or sqlite3 CLI
-- Note: Run AFTER 001_create_tables.sql
-- ============================================

-- ============================================
-- TEAMS INDEXES
-- ============================================
CREATE INDEX IF NOT EXISTS ix_teams_team_id ON teams(team_id);

-- ============================================
-- PLAYERS INDEXES
-- ============================================
CREATE INDEX IF NOT EXISTS ix_players_player_id ON players(player_id);
CREATE INDEX IF NOT EXISTS ix_players_team_id ON players(team_id);

-- ============================================
-- GAMES INDEXES
-- ============================================
CREATE INDEX IF NOT EXISTS ix_games_game_id ON games(game_id);
CREATE INDEX IF NOT EXISTS ix_games_date ON games(date);
CREATE INDEX IF NOT EXISTS ix_games_season_date ON games(season, date);
CREATE INDEX IF NOT EXISTS ix_games_home_team ON games(home_team_id);
CREATE INDEX IF NOT EXISTS ix_games_away_team ON games(away_team_id);

-- ============================================
-- PLAYER_STATS INDEXES
-- ============================================
CREATE INDEX IF NOT EXISTS ix_player_stats_player_id ON player_stats(player_id);
CREATE INDEX IF NOT EXISTS ix_player_stats_game_id ON player_stats(game_id);
CREATE INDEX IF NOT EXISTS ix_player_stats_team_id ON player_stats(team_id);
CREATE INDEX IF NOT EXISTS ix_player_stats_player_game ON player_stats(player_id, game_id);

-- ============================================
-- INJURIES INDEXES
-- ============================================
CREATE INDEX IF NOT EXISTS ix_injuries_player_id ON injuries(player_id);
CREATE INDEX IF NOT EXISTS ix_injuries_team_id ON injuries(team_id);
CREATE INDEX IF NOT EXISTS ix_injuries_start_date ON injuries(start_date);

-- ============================================
-- STANDINGS INDEXES
-- ============================================
CREATE UNIQUE INDEX IF NOT EXISTS ix_standings_team_season_date
    ON standings(team_id, season, date);
CREATE INDEX IF NOT EXISTS ix_standings_team_id ON standings(team_id);
CREATE INDEX IF NOT EXISTS ix_standings_date ON standings(date);

-- ============================================
-- End of index creation script
-- ============================================
