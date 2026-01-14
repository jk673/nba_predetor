##### ![](https://statpal.io/static/img/icons/icon-python.png)Rate Limits

This section helps you manage rate limits and interpret common response messages, ensuring your application runs smoothly and efficiently. Here's what you need to know:

##### 1. Rate Limits Overview

- **Live Scores & Play-by-Play Endpoints:** These endpoints are refreshed every 15 seconds. Ensure your requests do not exceed this update frequency to avoid hitting rate limits.
- **Other Endpoints:** Generally updated several times an hour. You can typically access these endpoints a little over 10 times per hour without hitting rate limits. Plan your calls accordingly to stay within this limit.

##### 2. Handling Rate Limit Errors

- **Symptoms:** If you exceed the allowed request limits, you may receive a rate limit error.
- **Recommended Action:** Implement a retry mechanism with exponential backoff. This means gradually increasing the delay between retries after each failed attempt due to rate limits.

##### 3. Best Practices

- **Batch Requests:** Where possible, consolidate multiple data retrieval calls into fewer, comprehensive requests.
- **Caching Strategy:** Implement a local caching strategy to minimize unnecessary API requests for data that hasn't changed since the last call.

##### ![](https://statpal.io/static/img/icons/icon-python.png)Interpreting Error Messages

Understanding our API responses is vital to debugging and developing efficiently:

##### 1. Common Responses

- **HTTP 200 with 'invalid-request':** This indicates that your request was not properly formed or was invalid. Despite returning a 200 status code, the request needs correction.

##### 2. Troubleshooting Invalid Requests

- **Check request format:** Ensure that your request adheres to the correct parameters and data formats as specified in the [documentation](https://statpal.io/docs/).
- **Inspect API Key/Token:** Verify that your authentication credentials are correctly implemented and valid.
- **Review endpoint and method:** Confirm that you're using the correct endpoint and HTTP method for your request.

##### 3. Further Assistance

- **Logs:** Review your server or application logs to trace the exact request and context.
- **Contact Support:** If issues persist, reach out to our support team with details of the request and any received messages for further assistance.