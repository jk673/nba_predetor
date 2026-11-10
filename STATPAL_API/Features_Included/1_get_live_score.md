### Get

https://statpal.io/api/v1/nba/livescores

### Description

Returns NBA live scores with detailed quarterly scores. This endpoint data is updated every 15 seconds.

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/livescores?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "livescores": { "sport": "basketball", "tournament": { "country": "usa", "gid": "2545", "id": "2545", "league": "Usa: Nba", "match": [ { "date": "12.12.2025", "id": "1012269", "stats_id": "322112", "status": "Finished", "time": "01:00", "timer": "", "home": { "id": "2692", "name": "Houston Rockets", "ot": "", "q1": "29", "q2": "22", "q3": "27", "q4": "37", "totalscore": "115" }, "away": { "id": "2670", "name": "Los Angeles Clippers", "ot": "", "q1": "29", "q2": "25", "q3": "28", "q4": "31", "totalscore": "113" } } ] } } }
