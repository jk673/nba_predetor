# Repository workflow

- Develop with Git/GitHub and pytest. Jira integration is retired; do not require issue keys or update external issue trackers.
- Preserve existing uncommitted work.
- Keep the offline Elo baseline working before adding ML models. Do not describe unimplemented models as available.
- Use internal team primary keys for database relationships. Use external game IDs when storing predictions.
- Prediction features and Elo history must use only games strictly before the prediction date.
- Run `.venv/bin/python -m pytest -m "not integration" -q` for offline checks. External API tests and live ingestion are separate, explicit operations.
