##### Step 1: Get Your API Key

To get started, please [sign up for a Free Trial](https://statpal.io/#pricing) to receive your unique API access key. This key is necessary for authentication and can be found in your welcome email.

##### Step 2: Make Your First API Call

Use the following endpoint to make your initial API call and retrieve live scores:

```
GET https://statpal.io/api/API_VERSION/SPORT_NAME/livescores?access_key=YOUR_ACCESS_KEY
```

Please replace the following items:

- `API VERSION` with one of (v1, v2)
- `SPORT_NAME` with your sport
- `YOUR_ACCESS_KEY` with your actual API key.

  
Here are a few examples using **curl** to download livescore files:  
  
Soccer V2:  
  

```
curl "https://statpal.io/api/v2/soccer/matches/live?access_key=YOUR_ACCESS_KEY"
```

NHL:  
  

```
curl "https://statpal.io/api/v1/nhl/livescores?access_key=YOUR_ACCESS_KEY"
```

NFL:  
  

```
curl "https://statpal.io/api/v1/nfl/livescores?access_key=YOUR_ACCESS_KEY"
```

MLB:  
  

```
curl "https://statpal.io/api/v1/mlb/livescores?access_key=YOUR_ACCESS_KEY"
```

NBA:  
  

```
curl "https://statpal.io/api/v1/nba/livescores?access_key=YOUR_ACCESS_KEY"
```

Esports:  
  

```
curl "https://statpal.io/api/v1/esports/livescores?access_key=YOUR_ACCESS_KEY"
```

Cricket:  
  

```
curl "https://statpal.io/api/v1/cricket/livescores?access_key=YOUR_ACCESS_KEY"
```

Formula One:  
  

```
curl "https://statpal.io/api/v1/f1/livescores?access_key=YOUR_ACCESS_KEY"
```

Handball:  
  

```
curl "https://statpal.io/api/v1/handball/livescores?access_key=YOUR_ACCESS_KEY"
```

Golf:  
  

```
curl "https://statpal.io/api/v1/golf/livescores?access_key=YOUR_ACCESS_KEY"
```

Horse Racing:  
  

```
curl "https://statpal.io/api/v1/horse-racing/live/uk?access_key=YOUR_ACCESS_KEY"
```

Volleyball:  
  

```
curl "https://statpal.io/api/v1/volleyball/livescores?access_key=YOUR_ACCESS_KEY"
```

Tennis:  
  

```
curl "https://statpal.io/api/v1/tennis/livescores?access_key=YOUR_ACCESS_KEY"
```

##### Step 3: Integrate with Your Code

Here's how you can make the same request using Python's `requests` library:

```

import requests

response = requests.get(
    "https://statpal.io/api/v2/soccer/matches/live",
    params={"access_key": "YOUR_ACCESS_KEY"}
)

data = response.json()
print(data)
                        
```

Remember to replace `YOUR_ACCESS_KEY` with the access key you obtained in Step 1.