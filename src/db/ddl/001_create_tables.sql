-- ============================================
-- NBA Predictor - Table Creation Script
-- ============================================
-- Version: 2.1 (Legacy Compatible Superset)
-- Database: SQLite
-- Description: Creates core schema per NBA11-13 prompt with legacy compatibility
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
    city TEXT,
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
    age INTEGER,
    salary INTEGER,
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
    player_name TEXT,
    team_abbr TEXT,
    injury_type TEXT NOT NULL,
    description TEXT,
    status TEXT,
    start_date DATE,
    expected_return_date DATE,
    end_date DATE,
    injury_date DATE,
    detected_at TIMESTAMP,
    active INTEGER DEFAULT 1,
    resolved_at TIMESTAMP,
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
    snapshot_date DATE,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    win_pct REAL,
    games_behind REAL,
    home_record TEXT,
    away_record TEXT,
    home_wins INTEGER DEFAULT 0,
    home_losses INTEGER DEFAULT 0,
    away_wins INTEGER DEFAULT 0,
    away_losses INTEGER DEFAULT 0,
    conference_record TEXT,
    division_record TEXT,
    conference TEXT,
    division TEXT,
    rank_overall INTEGER,
    rank_conference INTEGER,
    streak TEXT,
    streak_type TEXT,
    streak_length INTEGER DEFAULT 0,
    last_10_wins INTEGER DEFAULT 0,
    last_10_losses INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(team_id, season, date),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

-- ============================================
-- LEGACY COMPATIBILITY TABLES
-- ============================================

CREATE TABLE IF NOT EXISTS elo_ratings (
    id INTEGER PRIMARY KEY,
    team_id INTEGER NOT NULL,
    rating REAL NOT NULL,
    season INTEGER NOT NULL,
    game_id INTEGER,
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(id),
    FOREIGN KEY (game_id) REFERENCES games(id)
);

CREATE TABLE IF NOT EXISTS player_season_stats (
    id INTEGER PRIMARY KEY,
    player_id INTEGER NOT NULL,
    player_name TEXT,
    team_abbr TEXT NOT NULL,
    season INTEGER NOT NULL,
    ppg REAL,
    apg REAL,
    rpg REAL,
    mpg REAL,
    games_played INTEGER,
    fg_pct REAL,
    three_p_pct REAL,
    ft_pct REAL,
    spg REAL,
    bpg REAL,
    topg REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(player_id, team_abbr, season)
);

CREATE TABLE IF NOT EXISTS roster_history (
    id INTEGER PRIMARY KEY,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    team_abbr TEXT NOT NULL,
    season INTEGER NOT NULL,
    effective_from TIMESTAMP NOT NULL,
    effective_to TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(id),
    FOREIGN KEY (team_id) REFERENCES teams(id)
);

-- ============================================
-- End of table creation script
-- ============================================


-- Latest Elo baseline prediction per game/model.
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(game_id),
    model_type VARCHAR(50) NOT NULL,
    home_win_prob_elo FLOAT NOT NULL CHECK (home_win_prob_elo BETWEEN 0 AND 1),
    home_win_prob_ml FLOAT NOT NULL CHECK (home_win_prob_ml BETWEEN 0 AND 1),
    home_team_elo FLOAT NOT NULL,
    away_team_elo FLOAT NOT NULL,
    features JSON NOT NULL,
    actual_home_win BOOLEAN,
    created_at DATETIME,
    updated_at DATETIME,
    CONSTRAINT uq_predictions_game_model UNIQUE (game_id, model_type)
);

-- Betman Proto NBA win/loss lines (latest known state). Datetimes are UTC.
CREATE TABLE IF NOT EXISTS proto_lines (
    id INTEGER PRIMARY KEY,
    gm_ts INTEGER NOT NULL,
    match_seq INTEGER NOT NULL,
    game_id INTEGER REFERENCES games(game_id),
    tipoff_utc DATETIME NOT NULL,
    sale_end_utc DATETIME NOT NULL,
    home_team_id INTEGER NOT NULL REFERENCES teams(id),
    away_team_id INTEGER NOT NULL REFERENCES teams(id),
    home_odds FLOAT NOT NULL,
    away_odds FLOAT NOT NULL,
    single_allowed BOOLEAN NOT NULL DEFAULT 0,
    result VARCHAR(10),
    home_score INTEGER,
    away_score INTEGER,
    created_at DATETIME,
    updated_at DATETIME,
    CONSTRAINT uq_proto_lines_round_match UNIQUE (gm_ts, match_seq)
);
CREATE INDEX IF NOT EXISTS ix_proto_lines_game_id ON proto_lines(game_id);
CREATE INDEX IF NOT EXISTS ix_proto_lines_tipoff ON proto_lines(tipoff_utc);

-- Odds of a Proto line over time: opening, announced changes and our own polls.
CREATE TABLE IF NOT EXISTS proto_odds_snapshots (
    id INTEGER PRIMARY KEY,
    proto_line_id INTEGER NOT NULL REFERENCES proto_lines(id),
    observed_at DATETIME NOT NULL,
    home_odds FLOAT NOT NULL,
    away_odds FLOAT NOT NULL,
    source VARCHAR(20) NOT NULL,
    CONSTRAINT uq_proto_snapshots_line_time_source UNIQUE (proto_line_id, observed_at, source)
);
