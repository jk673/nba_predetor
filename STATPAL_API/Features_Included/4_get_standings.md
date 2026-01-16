### Get

https://statpal.io/api/v1/nba/standings

### Description

Returns NBA standings with detailed statistics by conference, division, and team. This endpoint data is updated every 1 Hour.

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/standings?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "standings": { "sport": "basketball", "tournament": { "country": "usa", "id": "2545", "name": "USA: NBA", "season": "2025/2026", "league": [ { "name": "Eastern Conference", "division": [ { "name": "Atlantic", "team": [ { "average_points_agains": "111.9", "average_points_for": "120.5", "difference": "+8.6", "gb": "-", "home_record": "13-1", "id": "2712", "last_10": "8-2", "lost": "7", "name": "New York Knicks", "percentage": ".708", "position": "1", "road_record": "4-6", "streak": "W4", "won": "17" } ] } ] } ] } } }