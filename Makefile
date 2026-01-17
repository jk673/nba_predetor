.PHONY: venv lint format test

venv:
	python3.12 -m venv .venv
	. .venv/bin/activate && pip install -U pip

lint:
	. .venv/bin/activate && ruff check .

format:
	. .venv/bin/activate && ruff format .

test:
	. .venv/bin/activate && pytest -q
