For setting up a server to pull data from our API, it's important to consider some configuration instructions for common server environments. Below are examples for three popular server environments: Node.js, Python, and PHP, along with guidance on how to make an API request using the provided `access_key` variable.

##### ![](https://statpal.io/static/img/icons/icon-nodejs.png)Node.js Installation & Setup

##### 1. Install Node.js and npm

Make sure Node.js and npm are installed on your server. If not, you can install them via your package manager or download them from the [Node.js website.](https://nodejs.org/\))

##### 2. Initialize a Node.js project

Make sure Node.js and npm are installed on your server. If not, you can install them via your package manager or download them from the [Node.js website.](https://nodejs.org/\))

```

bash
mkdir soccer-api-project
cd soccer-api-project
npm init -y
                        
```

##### 3. Install dependencies

Make sure Node.js and npm are installed on your server. If not, you can install them via your package manager or download them from the [Node.js website](https://nodejs.org/).

```

bash
npm install axios
                        
```

##### 4. Sample Code to Access the API

// index.js

```

const axios = require('axios');

const accessKey = 'YOUR_ACCESS_KEY_HERE'; // Replace with your actual access key
const url = `https://statpal.io/api/v2/soccer/matches/live?access_key=${accessKey}`;

axios.get(url)
  .then(response => {
    console.log('Live Scores:', response.data);
  })
  .catch(error => {
    console.error('Error fetching live scores:', error);
  });
                        
```

##### ![](https://statpal.io/static/img/icons/icon-python.png)Python and 'requests' library Installation & Setup

##### 1. Install Python and pip

Ensure Python and pip are installed. You can download Python from the [official site.](https://python.org/\))

##### 2. Set up a virtual environment

```

bash
mkdir soccer-api-project
cd soccer-api-project
python3 -m venv venv
source venv/bin/activate
                        
```

##### 3. Install dependencies

```

bash
pip install requests
                        
```

##### 4. Sample Code to Access the API

// app.py

```

import requests

def fetch_live_scores(access_key):
    # Define the endpoint for soccer live scores
    url = "https://statpal.io/api/v2/soccer/matches/live"

    # Set up the parameters with the API key
    params = {
        "access_key": access_key
    }

    try:
        # Make the GET request to the API endpoint with parameters
        response = requests.get(url, params=params)

        # Check if the request was successful and store the data
        if response.status_code == 200:
            live_scores = response.json()
            return live_scores
        else:
            return None
    except requests.exceptions.RequestException as e:
        # Handle exceptions and return None
        return None

# Replace 'YOUR_ACCESS_KEY' with the actual API key
access_key = 'YOUR_ACCESS_KEY'

# Fetch live scores and store in a dictionary for parsing
live_scores_data = fetch_live_scores(access_key)
                        
```

##### ![](https://statpal.io/static/img/icons/icon-php.png)PHP Installation & Setup

##### 1. Ensure PHP is installed

PHP is typically installed on most servers. If not, it can be installed via your package manager or from the [PHP website.](https://php.net/\))

##### 2. Install composer

(This step is optional for managing dependencies)  
Download and install Composer from [getcomposer.org](https://getcomposer.org/\))

##### 3. Sample Code to Access the API

// livescores.php

```

<?php

$access_key = 'YOUR_ACCESS_KEY_HERE'; // Replace with your actual access key
$url = "https://statpal.io/api/v2/soccer/matches/live?access_key=$access_key";

// Initialize a CURL session
$ch = curl_init();

curl_setopt($ch, CURLOPT_URL, $url);
curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);

$response = curl_exec($ch);
if($response === false) {
    echo "CURL Error: " . curl_error($ch);
} else {
    $data = json_decode($response, true);
    echo "<pre>";
    print_r($data);
    echo "</pre>";
}

curl_close($ch);
?>
                        
```

##### General Considerations

- **Environment Variables:** For security reasons, it’s recommended to store access keys in environment variables rather than hardcoding them in your scripts.
- **Security & Error Handling:** Ensure your application handles errors gracefully and that sensitive data is secured.
- **Testing:** Test the setup locally before deploying to production to ensure everything operates as expected.