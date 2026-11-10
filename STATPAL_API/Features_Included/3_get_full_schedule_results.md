### Get
https://statpal.io/api/v1/nba/season-schedule

### Description

Returns NBA full season schedule with detailed results, including player and team stats where available. This endpoint data is updated every 1 Hour.

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/season-schedule?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "scores": { "sport": "basketball", "tournament": { "country": "usa", "id": "2545", "league": "NBA", "season": "2025/2026", "match": [ { "date": "11.10.2025", "id": "988739", "stats_id": "311748", "status": "After Over Time", "time": "00:00", "venue": "Frost Bank Center", "home": { "id": "2689", "name": "San Antonio Spurs", "ot": "12", "q1": "34", "q2": "38", "q3": "23", "q4": "27", "totalscore": "134" }, "away": { "id": "2679", "name": "Utah Jazz", "ot": "8", "q1": "30", "q2": "25", "q3": "35", "q4": "32", "totalscore": "130" } } ] } } }
