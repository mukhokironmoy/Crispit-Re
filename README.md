# Crispit

Crispit converts YouTube content into structured summaries and delivers them through on-demand and automated workflows.

## V1 Architecture

Crispit V1 is being developed as a Python-first modular monolith using:

- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic for version-controlled database migrations
- Supabase (optional managed PostgreSQL and planned authentication)
- Telegram
- A database-backed job queue
- A standalone Python worker and scheduler

Summaries use a **versioned structured JSON** design: validated content will be stored in PostgreSQL `JSONB`, then rendered separately for Telegram text, PDF, and the website. Rendering the same saved content does not require another LLM call.

See `docs/architecture-decisions.md` for the architectural baseline and decisions D-014 through D-020.

## Project Structure

Application code uses a `src` layout and is organised by responsibility:

- `api` — FastAPI routes, webhooks, and external request handling.
- `core` — Configuration, logging, exceptions, and shared infrastructure.
- `db` — SQLAlchemy engine, sessions, declarative base, and database dependencies.
- `integrations` — Telegram, YouTube, LLM, and other external services.
- `models` — SQLAlchemy database models.
- `repositories` — Database-access operations.
- `services` — Application workflows and business logic.
- `scheduling` — Source-discovery and delivery scheduling.
- `workers` — Background job processing.
- `tests` — Automated tests for the application.
- `tests/integration` — Tests that require external infrastructure such as PostgreSQL.

Database setup and verification files include:

- `alembic.ini` — Alembic configuration and migration directory location.
- `alembic/` — Migration environment and revision template.
- `alembic/versions/` — Versioned schema revisions.
- `src/crispit/db/seed.py` — Built-in summary-mode seed command.
- `tests/integration/test_seed.py` — Seed insertion, idempotency and preservation checks.
- `tests/integration/test_persistence.py` — PostgreSQL round trips across all 12 models.
- `tests/integration/test_constraints.py` — Constraint and foreign-key delete behaviour checks.

## Local Development

Crispit requires:

- Python 3.12 or newer.
- Docker Desktop with Docker Compose.

### Create the virtual environment

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell prevents the activation script from running, temporarily allow locally created scripts for the current terminal session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

### Install the project

Upgrade Pip and install Crispit with its development dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

The editable installation allows changes inside `src/crispit` to take effect without reinstalling the project after every edit.

### Configure the environment

Create a local environment file from the safe template:

```powershell
Copy-Item .env.example .env
```

The current local-development configuration variables are:

```dotenv
CRISPIT_APP_NAME=Crispit
CRISPIT_APP_ENVIRONMENT=development
CRISPIT_LOG_LEVEL=INFO

CRISPIT_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/crispit_dev
CRISPIT_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5433/crispit_test
```

`CRISPIT_DATABASE_URL` selects the active database for the application, Alembic and the seed CLI. In the local setup it targets `localhost:5432/crispit_dev`. A process environment variable takes precedence over the value in `.env`.

`CRISPIT_TEST_DATABASE_URL` points to `localhost:5433/crispit_test`. The integration-test setup selects it for the test process. To run Alembic against it, use the explicit override below.

An optional `CRISPIT_SUPABASE_DATABASE_URL` can also be supplied for a managed PostgreSQL connection; see [Supabase Managed PostgreSQL](#supabase-managed-postgresql-optional).

Replace `USER` and `PASSWORD` with the credentials configured for each Compose service, or use the local defaults from `.env.example`. Git ignores `.env`. Keep private credentials in that file or a secret manager.

## Local PostgreSQL

Crispit uses Docker Compose to provide reproducible PostgreSQL instances for local development and integration testing.

The Compose configuration defines two isolated services:

- `postgres` — development PostgreSQL instance exposed on `localhost:5432`.
- `postgres-test` — integration-test PostgreSQL instance exposed on `localhost:5433`.

The development database is:

```text
Database: crispit_dev
Port:     5432
```

The integration-test database is:

```text
Database: crispit_test
Port:     5433
```

### Start PostgreSQL

Start both database services:

```powershell
docker compose up -d
```

Check their status:

```powershell
docker compose ps
```

Both services should eventually report a `healthy` status.

### Initialise the development database

1. Start the local PostgreSQL containers and wait for them to be healthy.
2. Configure `.env` as described above and confirm the active database points to `localhost:5432/crispit_dev`.
3. Activate the virtual environment and install the declared dependencies with `python -m pip install -e ".[dev]"`.
4. Apply the schema migrations from the repository root.

   ```powershell
   python -m alembic upgrade head
   ```

5. Populate the predefined summary-mode records.

   ```powershell
   python -m crispit.db.seed
   ```

Alembic creates and versions the schema. The seed command populates the built-in records after the schema is in place.

### Migrate the isolated test database

From the repository root, activate the virtual environment and wait for the `postgres-test` service to be healthy. The following PowerShell commands verify the configured target, select it for Alembic and restore the previous process setting even if the migration fails.

```powershell
$previousDatabaseUrl = [Environment]::GetEnvironmentVariable("CRISPIT_DATABASE_URL", "Process")
try {
    $testDatabaseUrl = @'
from sqlalchemy.engine import make_url
from crispit.core.config import get_settings

value = get_settings().test_database_url
url = make_url(value) if value else None
if (
    url is None
    or url.drivername != "postgresql+psycopg"
    or url.host not in {"localhost", "127.0.0.1", "::1"}
    or url.port != 5433
    or url.database != "crispit_test"
    or url.query
):
    raise SystemExit("Expected local crispit_test on port 5433.")
print(value)
'@ | python -
    if ($LASTEXITCODE -ne 0 -or -not $testDatabaseUrl) {
        throw "Could not verify the isolated PostgreSQL test target."
    }
    $env:CRISPIT_DATABASE_URL = $testDatabaseUrl
    python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "The test database migration failed."
    }
} finally {
    if ($null -eq $previousDatabaseUrl) {
        Remove-Item Env:\CRISPIT_DATABASE_URL -ErrorAction SilentlyContinue
    } else {
        $env:CRISPIT_DATABASE_URL = $previousDatabaseUrl
    }
}
```

The seed test creates and rolls back its own data, so a separate seed run is unnecessary for testing.

### Alembic commands

Run these commands from the repository root with the virtual environment active.

| Command | Purpose |
| --- | --- |
| `python -m alembic current` | Show the revision applied to the active database. |
| `python -m alembic heads` | Show the latest revision or revisions in the repository. |
| `python -m alembic history` | List the repository's migration history. |
| `python -m alembic check` | Compare the active, migrated database with ORM metadata and detect pending autogenerated changes. |
| `python -m alembic upgrade head` | Apply pending migrations to the active database. |
| `python -m alembic revision --autogenerate -m "describe the change"` | Draft a revision from differences between the active schema and ORM metadata. |

Review every autogenerated revision before applying it. Downgrades can delete data. Review their SQL and data impact before running them.

### Stop PostgreSQL

Stop the containers without deleting their data:

```powershell
docker compose stop
```

Start them again with:

```powershell
docker compose start
```

To remove the containers while preserving their Docker volumes:

```powershell
docker compose down
```

Avoid using `docker compose down -v` unless the local database data is intentionally being discarded, because `-v` also removes the associated volumes.

## Supabase Managed PostgreSQL (Optional)

Crispit can connect to a Supabase-hosted PostgreSQL database using the same SQLAlchemy and Psycopg 3 database layer used for local PostgreSQL. Managed schema deployment and seeding are future work. The local Docker services support development and integration testing.

### Create a Supabase project and obtain its connection URI

1. Create a project in the [Supabase dashboard](https://supabase.com/dashboard).
2. In the project, open **Connect** and select **Session pooler**.
3. Copy the PostgreSQL connection URI. The session pooler supports IPv4 connections and uses port `5432`.
4. Use the database password associated with the project. If the password contains URI-reserved characters (such as `@`, `/`, `:` or `#`), percent-encode the password portion before using it in a URI.

A Session pooler connection URI resembles:

```text
postgresql://postgres.PROJECT_REF:YOUR_PASSWORD@POOLER_HOST:5432/postgres
```

Keep the project-specific username, pooler host, and database name from the Supabase dashboard. Do not use the plain `postgres` username in place of the project-specific pooler username.

### Configure the optional Supabase URL

Add the following entry to the local `.env` file, replacing the placeholders with the actual connection details:

```dotenv
CRISPIT_SUPABASE_DATABASE_URL=postgresql+psycopg://postgres.PROJECT_REF:YOUR_PASSWORD@POOLER_HOST:5432/postgres
```

The `postgresql+psycopg://` prefix explicitly selects Psycopg 3 for SQLAlchemy.

The `CRISPIT_` prefix is required by the current Pydantic Settings configuration. The `supabase_database_url` field is optional, so Crispit can run without Supabase credentials.

**Do not change** `CRISPIT_DATABASE_URL` or `CRISPIT_TEST_DATABASE_URL` just to store the Supabase connection information. Adding `CRISPIT_SUPABASE_DATABASE_URL` alone does not switch the application to Supabase.

Document this variable in `.env.example` using a commented placeholder only, never real credentials:

```dotenv
# Optional Supabase managed PostgreSQL (Session pooler)
# CRISPIT_SUPABASE_DATABASE_URL=postgresql+psycopg://postgres.PROJECT_REF:YOUR_PASSWORD@POOLER_HOST:5432/postgres
```

### Choose which database the application uses

| Environment variable | Role |
| --- | --- |
| `CRISPIT_DATABASE_URL` | Active application database; local PostgreSQL by default. |
| `CRISPIT_TEST_DATABASE_URL` | Isolated local database used by integration tests. |
| `CRISPIT_SUPABASE_DATABASE_URL` | Optional stored connection URI for managed PostgreSQL. |

For a temporary Supabase readiness check in **Windows PowerShell**, set the active database URL for the current shell and run a fresh Python process:

```powershell
$env:CRISPIT_DATABASE_URL = (python -c "from crispit.core.config import get_settings; print(get_settings().supabase_database_url or '')")
```

This command copies the configured Supabase URL into a shell environment variable. Only use it after verifying that `CRISPIT_SUPABASE_DATABASE_URL` is configured. **Do not print the environment variable or include the URL in logs or screenshots.**

With the override active, use a fresh process to check database readiness:

```powershell
@'
from fastapi.testclient import TestClient
from crispit.main import app

response = TestClient(app).get("/health/ready")
print("Status code:", response.status_code)
print("Response:", response.json())
'@ | python -
```

A successful connection returns HTTP `200` with `{"status": "ready"}`.

After the check, remove the override:

```powershell
Remove-Item Env:\CRISPIT_DATABASE_URL
```

New Python processes will then use the local `CRISPIT_DATABASE_URL` value in `.env`, provided there is no other environment override. Do not run the integration test suite while intentionally overriding the application's database URL to the managed database.

### Security and testing boundaries

- Keep real passwords and connection URIs in `.env` or a secure deployment secret manager, never in source control or `.env.example`.
- Verify that Git ignores `.env` with `git check-ignore .env`.
- Keep routine integration tests pointed at the isolated local `crispit_test` database; avoid coupling them to Supabase availability.
- Do not run destructive tests, schema experiments, or seed operations against a production database.
- The `/health/ready` check verifies connectivity. Use `python -m alembic current` to verify the active database's migration revision.

## Running the Application

Make sure the development PostgreSQL service is running:

```powershell
docker compose up -d postgres
```

Then start the FastAPI development server:

```powershell
python -m uvicorn crispit.main:app --host 127.0.0.1 --port 8765 --reload
```

The `--reload` option restarts the server when Python source files change. It is intended for local development only.

The following endpoints are available:

- Liveness check: <http://127.0.0.1:8765/health/live>
- Readiness check: <http://127.0.0.1:8765/health/ready>
- Interactive API documentation: <http://127.0.0.1:8765/docs>
- OpenAPI schema: <http://127.0.0.1:8765/openapi.json>

### Liveness

`GET /health/live` returns:

```json
{
  "status": "ok"
}
```

The liveness endpoint confirms that the Crispit application process itself is running.

It does not depend on PostgreSQL.

### Readiness

`GET /health/ready` performs a real database connectivity check using SQLAlchemy against the active application database.

When the database is available, it returns:

```json
{
  "status": "ready"
}
```

When the database is unavailable, it returns HTTP `503 Service Unavailable` with:

```json
{
  "detail": "Database unavailable"
}
```

This allows Crispit to distinguish between:

- the application process being alive, and
- the application being ready to serve requests that depend on PostgreSQL.

## Database Layer

Crispit uses SQLAlchemy with the Psycopg PostgreSQL driver.

The connection flow is:

```text
Crispit application
        ↓
SQLAlchemy
        ↓
Psycopg 3
        ↓
PostgreSQL (local Docker or Supabase)
```

`src/crispit/db/session.py` provides:

- the shared SQLAlchemy engine.
- the `SessionLocal` session factory.

`src/crispit/db/base.py` provides the declarative SQLAlchemy `Base` class that ORM models inherit from.

`src/crispit/db/dependencies.py` provides the FastAPI database-session dependency and ensures sessions are closed after use.

### SQLAlchemy ORM Models (S0.M6–S0.M7)

Crispit currently defines **12 SQLAlchemy ORM models** in `src/crispit/models/`.

**Identity, modes, sources and videos (S0.M6)**

- `User` — Internal Crispit user identity, independent of external platforms.
- `TelegramIdentity` — Links a Telegram user account to a Crispit user.
- `SummaryMode` — Defines built-in and user-owned custom summarisation modes.
- `Source` — Represents a globally tracked YouTube channel.
- `SourceSubscription` — Connects a user to a source without duplicating channel records.
- `Video` — Represents a uniquely identified YouTube video associated with its source.

**Processing, summaries and delivery (S0.M7)**

- `ProcessingJob` — Records the video, selected mode, processing status, retries, and worker lease details.
- `Summary` — Stores a successfully generated summary as versioned structured JSONB, with links to its job, video and mode.
- `DeliveryPreference` — Holds a user's default immediate/daily policy, output format, timezone and local delivery time.
- `Delivery` — Represents one intended delivery to a user, with format, schedule and a unique delivery key.
- `DeliveryItem` — Links summaries to a delivery in a defined order; a daily digest can contain multiple summaries.
- `DeliveryAttempt` — Records individual send attempts and errors for a delivery without regenerating summaries.

The models use UUID primary keys, foreign keys, uniqueness/check constraints and SQLAlchemy relationships. Important design rules include:

- Generation and delivery are separate: a failed Telegram send does not require summary regeneration.
- The `Summary.content` JSONB field is the canonical summary content. Rendering and Pydantic content validation are planned for Sprint 1.
- A delivery may contain one or several summaries through `DeliveryItem`.
- Retry attempts reference `Delivery`, while their attempt numbers remain unique within that delivery.
- Delivery timing, output format and summary mode are independent concerns.

`src/crispit/models/__init__.py` imports all 12 models so their tables are registered in shared `Base.metadata`.

The initial Alembic revision `bfc77512b1de` creates all 12 application tables, including versioned JSONB summaries, ordered delivery-to-summary links and delivery attempts.

`tests/test_models.py` verifies registration, UUID keys, foreign keys, unique and check constraints, and ORM relationships at the metadata level. The PostgreSQL integration tests exercise the migrated schema.

### Built-in summary modes

| Key | Display name | Content guideline |
| --- | --- | --- |
| `crisp` | Crisp Summary | A maximum of 12 concise bullet points. |
| `medium` | Medium Summary | Structured content targeting approximately 1–1.5 pages. |
| `detailed` | Detailed Notes | Comprehensive, beginner-friendly structured notes. |

Summary depth is independent of delivery format. The medium page range is an approximate content-length guideline. The seed records store prompt text for future summarisation. Re-running the seed command inserts missing built-ins and preserves existing built-in and custom records, including edited names, prompts and enabled states.

## Automated Checks

### Fast tests

Run unit tests and ORM metadata checks without PostgreSQL:

```powershell
python -m pytest -m "not integration" -W error
```

These tests can run without PostgreSQL.

### Integration tests

Make sure the isolated test PostgreSQL service is healthy:

```powershell
docker compose up -d postgres-test
docker compose ps
```

Apply the migrations using [the isolated test database procedure](#migrate-the-isolated-test-database) before running the seed, persistence and constraint tests. Then run:

```powershell
python -m pytest -m integration -W error
```

Integration tests use `CRISPIT_TEST_DATABASE_URL` and connect to the isolated `crispit_test` PostgreSQL instance on port `5433`.

Database write tests roll back their transactions, preserving existing records and leaving no committed test data. Constraint tests use savepoints to recover from expected integrity violations and verify the PostgreSQL error code and constraint name.

### Entire test suite

With the isolated PostgreSQL test database running and migrated:

```powershell
python -m pytest -W error
```

The S0.M8 verification run passed **40 tests**.

### Code-quality checks

Run Ruff:

```powershell
python -m ruff check .
```

Run static type checking:

```powershell
python -m mypy src tests
```

Check installed dependency compatibility:

```powershell
python -m pip check
```

Check for whitespace errors in the Git diff:

```powershell
git diff --check
```

After starting and migrating the isolated test database, run the local verification checks:

```powershell
python -m pytest -W error
python -m ruff check .
python -m mypy src tests
python -m pip check
git diff --check
```

## Development Status

- **S0.M4 — Local PostgreSQL and SQLAlchemy Connection:** Completed.
- **S0.M5 — Supabase Project and Managed-Database Connection:** Completed. Supabase remains optional for local development.
- **S0.M6 — Identity, Mode, Source, and Video Models:** Completed (commit `7451db4`).
- **S0.M7 — Queue, Summary, Preference, and Delivery Models:** Completed (commit `c423ed8`).
- **S0.M8 — Initial Migration, Seed Data, and Repository Tests:** Completed. Includes Alembic migration infrastructure, initial revision `bfc77512b1de` covering 12 tables, idempotent built-in summary-mode seeding, and PostgreSQL persistence and constraint tests.

### Upcoming work

- CI and the foundation release gate belong to S0.M9.
- Telegram bot implementation, job claiming and worker execution, transcript retrieval, LLM summarisation, rendering and delivery, and managed database schema deployment remain future work.
