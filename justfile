# List the commands
default:
    @just --list

# Install dependencies and Git hooks
setup:
    uv sync
    uv run prek install

# Start the local database
db:
    docker compose up -d --wait postgres

# Start the API with auto-reload
dev: db migrate
    uv run uvicorn app.main:app --reload --reload-dir src --no-access-log

# Apply migrations
migrate:
    uv run alembic upgrade head

# Create a migration from model changes: just migration "add posts"
migration message:
    uv run alembic revision --autogenerate -m "{{ message }}"

# Run the tests (needs Docker)
test *args:
    uv run pytest {{ args }}

# Run the tests with a coverage report
coverage:
    uv run pytest --cov

# Lint and check formatting
lint:
    uv run ruff check .
    uv run ruff format --check .

# Fix lint problems and format
format:
    uv run ruff check --fix .
    uv run ruff format .

# Type-check
typecheck:
    uv run mypy

# Run every check that CI runs, except the Docker build
check: lint typecheck test
