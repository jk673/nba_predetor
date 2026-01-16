### Get

https://statpal.io/api/v1/nba/rosters/{team_abbreviation}

### Description

Returns the roster for an NBA team by abbreviation (e.g. 'min' for Minnesota Timberwolves, 'nyr' for New York Knicks). This endpoint data is updated every 1 Hour.

### Path Parameters

team_abbreviation

string

required

NBA team abbreviation.

Allowed values:

mem mia tor chi utah cha okc ny no det den wsh orl gs sac hou dal por phx lal nj mil lac atl bos cle sa phi min ind

### Request Sample

curl --request GET \ --url 'https://statpal.io/api/v1/nba/rosters/mem?access_key=b5b07a3f-b019-4a18-8969-6045169feda9' \ --header 'Accept: application/json'

### Response Example

{ "team": { "abbreviation": "CHI", "id": "2685", "name": "Chicago Bulls", "season": "2025/2026", "player": [ { "age": "21", "college": "--", "heigth": "6' 8\"", "id": "4712793", "name": "Matas Buzelis", "number": "14", "position": "F", "salary": "$5,455,560", "weigth": "209 lbs" }, { "age": "30", "college": "West Virginia", "heigth": "6' 0\"", "id": "3135134", "name": "Jevon Carter", "number": "5", "position": "G", "salary": "$6,809,524", "weigth": "200 lbs" } ], "image": "iVBORw0KGgoAAAANSUhEUgAAAJYAAACWCAYAAAA8AXHiAAAAAXN..." } }
