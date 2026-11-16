.PHONY: install lint format typecheck test check up down migrate

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy src tests scripts

test:
	uv run pytest

check: lint typecheck test

up:
	docker compose up --build

down:
	docker compose down

migrate:
	uv run alembic upgrade head

