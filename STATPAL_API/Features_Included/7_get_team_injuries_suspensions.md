### Get

https://statpal.io/api/v1/nba/injuries/{team_abbreviation}

### Description

Returns NBA team injury and suspension reports for the specified team. This endpoint data is updated every 1 Hour.

### Path Parameters

team_abbreviation

string

required

NBA team abbreviation.

Allowed values:

mem mia tor chi utah cha okc ny no det den wsh orl gs sac hou dal por phx lal nj mil lac atl bos cle sa phi min ind

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/injuries/mem?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "team": { "id": "2685", "name": "Chicago Bulls", "report": [ { "date": "11.12.2025", "description": "Thumb - Expected to be out until at least Dec 14", "player_id": "4397002", "player_name": "Ayo Dosunmu", "status": "Sidelined" }, { "date": "11.12.2025", "description": "Game Time Decision", "player_id": "4395651", "player_name": "Coby White", "status": "Calf" }, { "date": "11.12.2025", "description": "Thigh - Expected to be out until at least Dec 14", "player_id": "4066372", "player_name": "Kevin Huerter", "status": "Sidelined" }, { "date": "11.12.2025", "description": "Game Time Decision", "player_id": "4066650", "player_name": "Zach Collins", "status": "Wrist" }, { "date": "08.12.2025", "description": "Game Time Decision", "player_id": "4432822", "player_name": "Isaac Okoro", "status": "Back" }, { "date": "08.12.2025", "description": "Game Time Decision", "player_id": "4395626", "player_name": "Tre Jones", "status": "Ankle" }, { "date": "08.12.2025", "description": "Game Time Decision", "player_id": "4397189", "player_name": "Jalen Smith", "status": "Hamstring" }, { "date": "03.12.2025", "description": "Shoulder - Out for the season", "player_id": "5242496", "player_name": "Noa Essengue", "status": "Sidelined" } ] } }