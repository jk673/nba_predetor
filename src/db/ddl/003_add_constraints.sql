-- ============================================
-- NBA Predictor - Constraints Script
-- ============================================
-- Version: 2.0
-- Database: SQLite
-- Description: Constraints/triggers for core schema
-- Usage: Run via src/db/initialize.py or sqlite3 CLI
-- Note: Run AFTER 001_create_tables.sql and 002_create_indexes.sql
-- ============================================

PRAGMA foreign_keys = ON;

-- ============================================
-- FOREIGN KEY CONSTRAINTS (Documentation)
-- ============================================
-- players.team_id -> teams.id
-- games.home_team_id -> teams.id
-- games.away_team_id -> teams.id
-- player_stats.player_id -> players.id
-- player_stats.game_id -> games.id
-- player_stats.team_id -> teams.id
-- injuries.player_id -> players.id
-- injuries.team_id -> teams.id
-- standings.team_id -> teams.id
-- ============================================

-- ============================================
-- UPDATED_AT TRIGGERS
-- ============================================

CREATE TRIGGER IF NOT EXISTS tr_teams_updated_at
AFTER UPDATE ON teams
FOR EACH ROW
BEGIN
    UPDATE teams SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS tr_players_updated_at
AFTER UPDATE ON players
FOR EACH ROW
BEGIN
    UPDATE players SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS tr_games_updated_at
AFTER UPDATE ON games
FOR EACH ROW
BEGIN
    UPDATE games SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;

CREATE TRIGGER IF NOT EXISTS tr_injuries_updated_at
AFTER UPDATE ON injuries
FOR EACH ROW
BEGIN
    UPDATE injuries SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;

-- ============================================
-- End of constraints script
-- ============================================
