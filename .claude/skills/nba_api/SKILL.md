# nba_api Skill Documentation

## Overview

`nba_api` is an unofficial Python API client for NBA.com statistics. It provides access to comprehensive NBA data without requiring authentication.

**Repository**: https://github.com/swar/nba_api
**PyPI**: https://pypi.org/project/nba_api/
**Requirements**: Python 3.10+, requests, numpy (pandas optional but recommended)

```bash
pip install nba_api pandas
```

---

## Architecture

The library has two main modules:

### 1. `nba_api.stats` - Historical/Stats Data (stats.nba.com)
- **static**: Embedded player/team lookup data (no HTTP requests)
- **endpoints**: 80+ endpoint classes for stats.nba.com API
- **library**: HTTP handling, parameters, data utilities

### 2. `nba_api.live` - Real-time Data (cdn.nba.com)
- **endpoints**: Live scoreboard, box score, play-by-play
- More reliable, fewer IP restrictions than stats module

---

## Static Data Module (No HTTP Requests)

```python
from nba_api.stats.static import players, teams

# Get all players (embedded data - fast, no network)
all_players = players.get_players()
# Returns: [{'id': 203500, 'full_name': 'Steven Adams', 'first_name': 'Steven', ...}, ...]

# Find specific player
lebron = players.find_players_by_full_name("LeBron James")
# Returns: [{'id': 2544, 'full_name': 'LeBron James', ...}]

# Get all teams
all_teams = teams.get_teams()
# Returns: [{'id': 1610612737, 'full_name': 'Atlanta Hawks', 'abbreviation': 'ATL', ...}, ...]

# Find team by abbreviation
lakers = teams.find_team_by_abbreviation("LAL")
# Returns: {'id': 1610612747, 'full_name': 'Los Angeles Lakers', ...}
```

### Team IDs Reference
| Team | ID | Abbreviation |
|------|-----|--------------|
| Atlanta Hawks | 1610612737 | ATL |
| Boston Celtics | 1610612738 | BOS |
| Brooklyn Nets | 1610612751 | BKN |
| Charlotte Hornets | 1610612766 | CHA |
| Chicago Bulls | 1610612741 | CHI |
| Cleveland Cavaliers | 1610612739 | CLE |
| Dallas Mavericks | 1610612742 | DAL |
| Denver Nuggets | 1610612743 | DEN |
| Detroit Pistons | 1610612765 | DET |
| Golden State Warriors | 1610612744 | GSW |
| Houston Rockets | 1610612745 | HOU |
| Indiana Pacers | 1610612754 | IND |
| LA Clippers | 1610612746 | LAC |
| Los Angeles Lakers | 1610612747 | LAL |
| Memphis Grizzlies | 1610612763 | MEM |
| Miami Heat | 1610612748 | MIA |
| Milwaukee Bucks | 1610612749 | MIL |
| Minnesota Timberwolves | 1610612750 | MIN |
| New Orleans Pelicans | 1610612740 | NOP |
| New York Knicks | 1610612752 | NYK |
| Oklahoma City Thunder | 1610612760 | OKC |
| Orlando Magic | 1610612753 | ORL |
| Philadelphia 76ers | 1610612755 | PHI |
| Phoenix Suns | 1610612756 | PHX |
| Portland Trail Blazers | 1610612757 | POR |
| Sacramento Kings | 1610612758 | SAC |
| San Antonio Spurs | 1610612759 | SAS |
| Toronto Raptors | 1610612761 | TOR |
| Utah Jazz | 1610612762 | UTA |
| Washington Wizards | 1610612764 | WAS |

---

## Key Endpoints for NBA Prediction

### 1. LeagueGameFinder - Find Games with Filtering

```python
from nba_api.stats.endpoints import leaguegamefinder

# Get all games for a team in a season
gamefinder = leaguegamefinder.LeagueGameFinder(
    team_id_nullable=1610612747,  # Lakers
    season_nullable='2024-25',
    season_type_nullable='Regular Season'
)
games_df = gamefinder.get_data_frames()[0]

# Key columns: GAME_ID, GAME_DATE, MATCHUP, WL, PTS, PLUS_MINUS
```

### 2. LeagueGameLog - Season Game Logs

```python
from nba_api.stats.endpoints import leaguegamelog

# Get all games in a season
gamelog = leaguegamelog.LeagueGameLog(
    season='2024-25',
    season_type_all_star='Regular Season'
)
df = gamelog.get_data_frames()[0]

# Columns: SEASON_ID, TEAM_ID, TEAM_ABBREVIATION, GAME_ID, GAME_DATE, 
#          MATCHUP, WL, MIN, FGM, FGA, FG_PCT, ..., PTS, PLUS_MINUS
```

### 3. ScoreboardV2 / ScoreboardV3 - Daily Games

```python
from nba_api.stats.endpoints import scoreboardv2, scoreboardv3

# V2 - More detailed
scoreboard = scoreboardv2.ScoreboardV2(game_date='2025-01-25')
games = scoreboard.get_data_frames()[0]  # GameHeader
line_scores = scoreboard.get_data_frames()[1]  # LineScore

# V3 - Simpler structure
scoreboard3 = scoreboardv3.ScoreboardV3(game_date='2025-01-25')
data = scoreboard3.get_dict()
```

### 4. BoxScore Endpoints - Game Details

```python
from nba_api.stats.endpoints import boxscoretraditionalv3, boxscoresummaryv2

# Traditional box score (player stats)
boxscore = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id='0022400123')
player_stats = boxscore.get_data_frames()[0]
team_stats = boxscore.get_data_frames()[1]

# Game summary (officials, attendance, etc.)
summary = boxscoresummaryv2.BoxScoreSummaryV2(game_id='0022400123')
```

### 5. Team Statistics

```python
from nba_api.stats.endpoints import teamdashboardbygeneralsplits

# Team dashboard with splits
dashboard = teamdashboardbygeneralsplits.TeamDashboardByGeneralSplits(
    team_id=1610612747,
    season='2024-25',
    season_type_all_star='Regular Season'
)
overall = dashboard.get_data_frames()[0]  # OverallTeamDashboard
```

### 6. Player Statistics

```python
from nba_api.stats.endpoints import playergamelog, playercareerstats

# Player game log
gamelog = playergamelog.PlayerGameLog(
    player_id=2544,  # LeBron
    season='2024-25'
)
games = gamelog.get_data_frames()[0]

# Career stats
career = playercareerstats.PlayerCareerStats(player_id=2544)
regular_season = career.get_data_frames()[0]
playoffs = career.get_data_frames()[1]
```

### 7. League Standings

```python
from nba_api.stats.endpoints import leaguestandingsv3

standings = leaguestandingsv3.LeagueStandingsV3(
    season='2024-25',
    season_type='Regular Season'
)
df = standings.get_data_frames()[0]

# Key columns: TeamID, TeamCity, TeamName, Conference, PlayoffRank,
#              WINS, LOSSES, WinPCT, HOME, ROAD, L10, strCurrentStreak
```

---

## Live Data Module

```python
from nba_api.live.nba.endpoints import scoreboard, boxscore, playbyplay

# Today's scoreboard
board = scoreboard.ScoreBoard()
games = board.games.get_dict()

# Live box score
box = boxscore.BoxScore(game_id='0022400123')
home_team = box.home_team.get_dict()
away_team = box.away_team.get_dict()

# Play-by-play
pbp = playbyplay.PlayByPlay(game_id='0022400123')
actions = pbp.get_dict()['game']['actions']
```

**Live module advantages:**
- Uses cdn.nba.com (more reliable)
- Fewer IP restrictions
- Better for real-time data

---

## Rate Limiting & Best Practices

### 1. Custom Headers (CRITICAL)

NBA.com blocks requests without proper headers. Always use:

```python
from nba_api.stats.endpoints import leaguegamelog

# Method 1: Per-request headers
gamelog = leaguegamelog.LeagueGameLog(
    season='2024-25',
    headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept-Encoding': 'gzip, deflate, br',
        'Origin': 'https://www.nba.com',
        'Referer': 'https://www.nba.com/',
        'Connection': 'keep-alive',
    },
    timeout=60
)
```

### 2. Retry Logic with Exponential Backoff

```python
import time
from requests.exceptions import ReadTimeout, ConnectionError

def fetch_with_retry(endpoint_class, max_retries=3, **kwargs):
    """Fetch NBA API data with retry logic."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json',
        'Referer': 'https://www.nba.com/',
    }
    
    for attempt in range(max_retries):
        try:
            endpoint = endpoint_class(
                headers=headers,
                timeout=60,
                **kwargs
            )
            return endpoint.get_data_frames()
        except (ReadTimeout, ConnectionError) as e:
            if attempt < max_retries - 1:
                wait_time = (2 ** attempt) + 1  # 1, 3, 5 seconds
                print(f"Attempt {attempt + 1} failed, retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                raise e
```

### 3. Caching Strategy

```python
import pandas as pd
from pathlib import Path
import hashlib
import json

class NBAAPICache:
    def __init__(self, cache_dir='data/cache/nba_api'):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
    
    def _get_cache_key(self, endpoint_name: str, params: dict) -> str:
        param_str = json.dumps(params, sort_keys=True)
        return hashlib.md5(f"{endpoint_name}_{param_str}".encode()).hexdigest()
    
    def get(self, endpoint_name: str, params: dict) -> pd.DataFrame | None:
        cache_file = self.cache_dir / f"{self._get_cache_key(endpoint_name, params)}.parquet"
        if cache_file.exists():
            return pd.read_parquet(cache_file)
        return None
    
    def set(self, endpoint_name: str, params: dict, df: pd.DataFrame):
        cache_file = self.cache_dir / f"{self._get_cache_key(endpoint_name, params)}.parquet"
        df.to_parquet(cache_file)
```

### 4. Cloud Provider Workaround

NBA.com blocks requests from AWS, Heroku, GCP, Azure. Solutions:

```python
# Option 1: Use proxy (if running on cloud)
import requests

proxies = {
    'http': 'http://your-proxy:port',
    'https': 'http://your-proxy:port',
}

# Option 2: Run data collection locally, push to cloud
# Option 3: Use a residential proxy service
```

---

## Common Issues & Solutions

### 1. Timeout Errors
```python
# Increase timeout
endpoint = SomeEndpoint(timeout=120)  # 2 minutes
```

### 2. IP Blocked
- Rotate User-Agent strings
- Add delays between requests (1-3 seconds)
- Use residential proxy

### 3. Empty Data Returned
```python
# Check if endpoint is deprecated
# Try V3 version if available
from nba_api.stats.endpoints import boxscoretraditionalv3  # Not v2
```

### 4. Season Format
```python
# Correct format
season = '2024-25'  # Not '2024' or '24-25'
```

---

## Complete Example: Elo Data Pipeline

```python
"""
Elo Rating Data Pipeline using nba_api
"""
import time
import pandas as pd
from datetime import datetime, timedelta
from nba_api.stats.endpoints import leaguegamelog, leaguestandingsv3
from nba_api.stats.static import teams

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'application/json',
    'Referer': 'https://www.nba.com/',
}

def get_season_games(season: str = '2024-25') -> pd.DataFrame:
    """Fetch all games for a season."""
    gamelog = leaguegamelog.LeagueGameLog(
        season=season,
        season_type_all_star='Regular Season',
        headers=HEADERS,
        timeout=60
    )
    time.sleep(1)  # Rate limiting
    
    df = gamelog.get_data_frames()[0]
    
    # Parse game data for Elo
    df['GAME_DATE'] = pd.to_datetime(df['GAME_DATE'])
    df['IS_HOME'] = df['MATCHUP'].str.contains('vs.')
    
    return df

def get_team_mapping() -> dict:
    """Get team ID to abbreviation mapping."""
    all_teams = teams.get_teams()
    return {t['id']: t['abbreviation'] for t in all_teams}

def prepare_elo_dataset(df: pd.DataFrame) -> pd.DataFrame:
    """
    Transform game log into Elo-ready format.
    Returns one row per game with home/away teams and scores.
    """
    # Split into home and away
    home = df[df['IS_HOME']].copy()
    away = df[~df['IS_HOME']].copy()
    
    # Merge on GAME_ID
    games = home.merge(
        away[['GAME_ID', 'TEAM_ID', 'TEAM_ABBREVIATION', 'PTS']],
        on='GAME_ID',
        suffixes=('_home', '_away')
    )
    
    games = games.rename(columns={
        'TEAM_ID': 'HOME_TEAM_ID',
        'TEAM_ABBREVIATION': 'HOME_TEAM',
        'PTS': 'HOME_PTS',
        'TEAM_ID_away': 'AWAY_TEAM_ID',
        'TEAM_ABBREVIATION_away': 'AWAY_TEAM',
        'PTS_away': 'AWAY_PTS'
    })
    
    games['HOME_WIN'] = (games['HOME_PTS'] > games['AWAY_PTS']).astype(int)
    games['MARGIN'] = games['HOME_PTS'] - games['AWAY_PTS']
    
    return games[['GAME_ID', 'GAME_DATE', 'HOME_TEAM_ID', 'HOME_TEAM', 
                  'AWAY_TEAM_ID', 'AWAY_TEAM', 'HOME_PTS', 'AWAY_PTS', 
                  'HOME_WIN', 'MARGIN']].drop_duplicates()

if __name__ == '__main__':
    print("Fetching 2024-25 season games...")
    raw_games = get_season_games('2024-25')
    
    print("Preparing Elo dataset...")
    elo_data = prepare_elo_dataset(raw_games)
    
    print(f"Total games: {len(elo_data)}")
    print(elo_data.head())
    
    # Save for Elo calculation
    elo_data.to_parquet('data/processed/nba_games_2024_25.parquet', index=False)
```

---

## Endpoint Reference (Full List)

### Box Score Endpoints
- `boxscoreadvancedv2` / `boxscoreadvancedv3`
- `boxscoredefensivev2`
- `boxscorefourfactorsv2` / `boxscorefourfactorsv3`
- `boxscorehustlev2`
- `boxscorematchupsv3`
- `boxscoremiscv2` / `boxscoremiscv3`
- `boxscoreplayertrackv2` / `boxscoreplayertrackv3`
- `boxscorescoringv2` / `boxscorescoringv3`
- `boxscoresimilarityscore`
- `boxscoresummaryv2` / `boxscoresummaryv3` ⚠️ Use V3
- `boxscoretraditionalv2` / `boxscoretraditionalv3`
- `boxscoreusagev2` / `boxscoreusagev3`

### Common/Player Endpoints
- `commonallplayers`
- `commonplayerinfo`
- `commonplayoffseries`
- `playercareerstats`
- `playergamelog`
- `playerprofilev2`
- `playerawards`
- `playerdashboardbyyearoveryear`
- `playerdashboardbygeneralsplits`
- `playernextngames`
- `playervshitchart`

### Team Endpoints
- `commonteamroster`
- `commonteamyears`
- `teaminfocommon`
- `teamgamelogs` ⚠️ Deprecated
- `teamdashboardbygeneralsplits`
- `teamdashboardbyshootingsplits`
- `teamyearbyyearstats`
- `teamdetails`
- `teamhistoricalleaders`

### League Endpoints
- `leaguedashlineups`
- `leaguedashplayerstats`
- `leaguedashteamstats`
- `leaguegamefinder`
- `leaguegamelog`
- `leagueleaders`
- `leaguestandings`
- `leaguestandingsv3`

### Schedule/Scoreboard
- `scheduleleaguev2`
- `scoreboardv2` / `scoreboardv3`

### Draft
- `draftboard`
- `draftcombinestats`
- `drafthistory`

### Other
- `alltimeleadersgrids`
- `assistleaders`
- `franchisehistory`
- `franchiseleaders`
- `homepageleaders`
- `hustlestatsboxscore`
- `infographicfanduelplayer`
- `playbyplayv2` / `playbyplayv3`
- `shotchartdetail`
- `synergystatsv3`
- `videodetailsasset`

---

## Season Format Reference

| Season | String Format |
|--------|--------------|
| 2024-25 | `'2024-25'` |
| 2023-24 | `'2023-24'` |
| 2022-23 | `'2022-23'` |

For `SEASON_ID` in returned data:
- Format: `XYYYYYYY` where X is season type prefix
- Regular Season 2024-25: `22024`
- Playoffs 2024-25: `42024`

---

## Important Notes

⚠️ **nba_api does NOT provide injury data.** For injury information, use:
- `nbainjuries` package (NBA official injury reports)
- `basketball-reference-scraper` (Basketball Reference)
- ESPN injury API scraping

---

## References

- **GitHub Repo**: https://github.com/swar/nba_api
- **PyPI**: https://pypi.org/project/nba_api/
- **Changelog**: https://github.com/swar/nba_api/blob/master/CHANGELOG.MD
- **Examples (Jupyter)**: https://github.com/swar/nba_api/tree/master/docs/examples
- **Endpoint Docs**: https://github.com/swar/nba_api/tree/master/docs/nba_api/stats/endpoints
- **Community**: Slack (link in repo) or StackOverflow (tag: nba-api)