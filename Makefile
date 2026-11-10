.PHONY: venv lint format test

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
