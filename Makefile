.PHONY: help install install-dev test lint format clean run-predict run-dashboard

help:
	@echo "Available commands:"
	@echo "  make install         - Install production dependencies"
	@echo "  make install-dev     - Install development dependencies"
	@echo "  make test            - Run tests with coverage"
	@echo "  make lint            - Run linting checks"
	@echo "  make format          - Format code with black"
	@echo "  make clean           - Clean up cache and build files"
	@echo "  make run-predict     - Run tomorrow's prediction"
	@echo "  make run-dashboard   - Run Streamlit dashboard"

install:
	pip install -e .

install-dev:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check src/ tests/
	mypy src/

format:
	black src/ tests/
	ruff check --fix src/ tests/

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type f -name "*.pyo" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	rm -rf build/ dist/ .pytest_cache/ .coverage htmlcov/

run-predict:
	python -m src.predict

run-dashboard:
	streamlit run dashboard/app.py
