-- ============================================
-- NBA Predictor - Table Creation Script
-- ============================================
-- Version: 2.0
-- Database: SQLite
-- Description: Creates core schema per NBA11-13 prompt
-- Usage: Run via src/db/initialize.py or sqlite3 CLI
-- ============================================

PRAGMA foreign_keys = ON;

-- ============================================
-- CORE TABLES
-- ============================================

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY,
    team_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    abbreviation TEXT,
    conference TEXT,
    division TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY,
    player_id TEXT UNIQUE NOT NULL,
    team_id INTEGER,
    name TEXT NOT NULL,
    position TEXT,
    jersey_number TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    game_id TEXT UNIQUE NOT NULL,
    date DATE NOT NULL,
    season INTEGER NOT NULL,
    home_team_id INTEGER NOT NULL,
    away_team_id INTEGER NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    status TEXT,
    venue TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (home_team_id) REFERENCES teams(id),
    FOREIGN KEY (away_team_id) REFERENCES teams(id)
);

CREATE TABLE IF NOT EXISTS player_stats (
    id INTEGER PRIMARY KEY,
    player_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    minutes_played REAL,
    points INTEGER,
    rebounds INTEGER,
    assists INTEGER,
    steals INTEGER,
    blocks INTEGER,
    turnovers INTEGER,
    fouls INTEGER,
    fg_made INTEGER,
    fg_attempted INTEGER,
    three_pt_made INTEGER,
    three_pt_attempted INTEGER,
    ft_made INTEGER,
    ft_attempted INTEGER,
    plus_minus INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(player_id, game_id),
    FOREIGN KEY (player_id) REFERENCES players(id),
    FOREIGN KEY (game_id) REFERENCES games(id),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE IF NOT EXISTS injuries (
    id INTEGER PRIMARY KEY,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    injury_type TEXT NOT NULL,
    description TEXT,
    status TEXT,
    start_date DATE,
    expected_return_date DATE,
    end_date DATE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(id),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

CREATE TABLE IF NOT EXISTS standings (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    date DATE NOT NULL,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    win_pct REAL,
    games_behind REAL,
    home_record TEXT,
    away_record TEXT,
    conference_record TEXT,
    division_record TEXT,
    streak TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(team_id, season, date),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

-- ============================================
-- End of table creation script
-- ============================================
