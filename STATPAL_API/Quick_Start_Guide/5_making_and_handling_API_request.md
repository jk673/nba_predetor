
This section will guide you through making API requests and handling JSON responses using **Python and the 'requests' library**, a lightweight web framework. While the examples provided utilize these technologies, the fundamental concepts can be easily adapted to any language or framework you prefer, allowing you to seamlessly integrate our API into your existing application setup. Whether you're working with **Node.js, Java, Ruby, or any other environment**, the steps outlined here will be a valuable reference for interacting with our API endpoints.

##### ![](https://statpal.io/static/img/icons/icon-python.png)Making API Requests with Python using the `requests` Library

##### 1. Handling API Responses

Once your Python application is set up ([see Part 2: Environment Setup for installation guidance](https://statpal.io/quick-start-tutorial/#environment-setup)), you can start making requests to fetch data from the API. For users who want to get started with making API requests to fetch data such as "livescores" and "standings," this is a simple and effective approach:

##### 1a. Example: Fetching Live Scores

Here's how you can fetch live scores data using the `requests` library:

```

import requests

# Replace 'your_api_key' with your actual API key
url = 'https://statpal.io/api/v2/soccer/matches/live'  # Replace with your desired API endpoint
params={"access_key": "YOUR_ACCESS_KEY"}

response = requests.get(url, params=params)

# Check if the request was successful
if response.status_code == 200:
    live_scores = response.json()  # Parse the response to a Python dictionary
    print("Live Scores:", live_scores)
else:
    print("Failed to retrieve data", response.status_code)
                        
```

**Explanation**: This script performs a GET request to the "livescores" endpoint and processes the response. The JSON data is then converted to a Python dictionary for easy manipulation. To view response examples in JSON, reference the [Livescores API Documentation](https://statpal.io/docs/)

##### 1b. Example: Fetching Standings

Similarly, to fetch standings data:

```

import requests

# Replace 'your_api_key' with your actual API key
url = 'https://statpal.io/api/v2/soccer/leagues/3037/standings'  # Replace with your desired API endpoint
params={"access_key": "YOUR_ACCESS_KEY"}

response = requests.get(url, params=params)

# Check if the request was successful
if response.status_code == 200:
    standings = response.json()  # Parse the response to a Python dictionary
    print("Standings:", standings)
else:
    print("Failed to retrieve data", response.status_code)
                        
```

**Explanation**: This similar approach helps retrieve standings data. Always check that your requests are successful by examining the status code. To view response examples in JSON, reference the [Standings API Documentation](https://statpal.io/docs/)

##### ![](https://statpal.io/static/img/icons/icon-python.png)Storing JSON Data on Your Server

Once you have retrieved the data, there are multiple ways to store it on your server:

##### 1. Store in a File

Save the JSON data for future use or analysis by writing it to a file:

```

import json

with open('live_scores.json', 'w') as f:
   json.dump(live_scores, f)
                        
```

##### 2. Store in a Database

Insert the JSON data into a database for structured storage:

```

import sqlite3
import json

# Connect to the database
conn = sqlite3.connect('sports_data.db')
c = conn.cursor()

# Create a table if it doesn't exist
c.execute('''CREATE TABLE IF NOT EXISTS LiveScores (data TEXT)''')

# Insert JSON data
c.execute("INSERT INTO LiveScores (data) VALUES (?)", (json.dumps(live_scores),))

# Commit changes and close the connection
conn.commit()
conn.close()
                        
```

##### 3. Store in a Cache

Use a caching service like Redis for quick retrieval:

```

import redis
import json

r = redis.Redis()

# Cache JSON data
r.set('live_scores', json.dumps(live_scores))
                        
```

These examples provide a starting point for accessing API endpoints and storing the retrieved data on your server. With these foundational steps, you can build out a personal sports application or use the data to serve content to a web or mobile app for your users. For complete details on all available endpoints and response examples, please refer to our [full API documentation](https://statpal.io/docs/). This resource will guide you through the extensive capabilities of our API and help you unlock the full potential of the data available.