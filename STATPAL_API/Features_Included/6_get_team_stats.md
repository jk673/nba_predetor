### Get
https://statpal.io/api/v1/nba/team-stats/{team_abbreviation}

### Description
Returns NBA team statistics by player categorized by stat types. This endpoint data is updated every 1 Hour.

### Path Parameters

team_abbreviation

string

required

NBA team abbreviation.

Allowed values:

mem mia tor chi utah cha okc ny no det den wsh orl gs sac hou dal por phx lal nj mil lac atl bos cle sa phi min ind

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/team-stats/mem?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "statistics": { "id": "2685", "team": "Chicago Bulls", "category": [ { "name": "Game", "player": [ { "id": "4397150", "name": "Coby White", "assists_per_game": "5.4", "blocks_per_game": "0.0", "defensive_rebounds_per_game": "2.4", "efficiency_rating": "", "fouls_per_game": "2.1", "games_played": "7", "games_started": "5", "minutes": "29.3", "offensive_rebounds_per_game": "0.3", "points_per_game": "22.1", "rank": "1", "rebounds_per_game": "2.7", "steals_per_game": "0.6", "turnovers_per_game": "3.0" } ] }, { "name": "Shooting", "player": [ { "id": "4397150", "name": "Coby White", "fg_attempts_per_game": "0.156", "fg_made_per_game": "6.7", "fg_pct": "0.431", "field_goal_pct_avg": "", "free_throws_attempts_per_game": "8.0", "free_throws_made_per_game": "6.4", "free_throws_pct": "0.804", "points_per_shot": "1.422", "rank": "1", "three_point_attempts_per_game": "7.6", "three_point_made_per_game": "2.3", "three_point_pct": "0.302", "two_point_attemps_per_game": "1.1", "two_point_made_per_game": "0.6", "two_point_pct": "0.554" } ] } ] } }
