.PHONY: venv lint format test evening

venv:
	python3.12 -m venv .venv
	. .venv/bin/activate && pip install -U pip

lint:
	. .venv/bin/activate && ruff check .

format:
	. .venv/bin/activate && ruff format .

test:
	. .venv/bin/activate && pytest -q -m "not integration"

install:
	.venv/bin/python -m pip install -e .

install-dev:
	.venv/bin/python -m pip install -e ".[dev]"

run-predict:
	.venv/bin/python -m src.predict

run-dashboard:
	.venv/bin/python -m streamlit run dashboard/app.py

# Collect today's Proto odds every 15 minutes until 22:00 KST (PRD section 4).
# Games and results come from the daily ESPN timer (scripts/install_daily_timer.sh).
evening:
	.venv/bin/python -m scripts.collect_proto --loop --every 900 --until 22:00
