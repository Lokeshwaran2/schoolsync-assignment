# SchoolSync – Schema Registry & Clean-Table Service

A production-quality FastAPI + PostgreSQL 16 backend service that validates AI-generated schema suggestions against raw school records, manages immutable schema versions, builds typed clean tables asynchronously with full row accounting, and verifies join safety across datasets.

---

## Architecture

The codebase is organized into clear, decoupled layers:

- **API Layer (`app/api/routers/`, `app/main.py`)**: FastAPI routers, request/response Pydantic validation, request-ID & JSON logging middleware, and RFC 9457 `application/problem+json` error handlers.
- **Core (`app/core/`)**: Environment-based settings (`config.py`), centralized `X-Api-Key` tenant authentication & identifier safety (`security.py`), structured JSON logging (`logging.py`), and problem+json exceptions (`exceptions.py`).
- **Domain / Rules Layer (`app/domain/`)**: Database-independent pure Python functions for type casting (`types.py`), schema diffing (`schema_diff.py`), suggestion validation (`validation.py`), and join cardinality analysis (`joins.py`).
- **Service Layer (`app/services/`)**: Transaction-coordinated business workflows for suggestions/approvals, immutable versioning, clean-table builds, join safety checks, and zero-downtime version activation/rollback.
- **Repository & Database Layer (`app/repositories/`, `app/models/`, `app/database/`)**: SQLAlchemy 2.0 ORM models, Alembic migrations, advisory-lock-protected version creation, and keyset-paginated queries.
- **Workers (`app/workers/build_worker.py`)**: In-process `ThreadPoolExecutor` worker executing streaming `psycopg` `COPY` clean-table builds.

---

## Prerequisites

- Python 3.11+
- PostgreSQL 16 (running locally or accessible via `DATABASE_URL` / `TEST_DATABASE_URL`)
- No Docker or external services required

---

## Setup & Installation

```bash
cp .env.example .env
# Edit .env with your PostgreSQL credentials
make setup
```

### Environment Variables

| Variable | Description | Default |
| --- | --- | --- |
| `DATABASE_URL` | Primary PostgreSQL connection URL | `postgresql://schoolsync:schoolsync@localhost:5432/schoolsync` |
| `TEST_DATABASE_URL` | PostgreSQL connection URL for integration tests | `postgresql://schoolsync:schoolsync@localhost:5432/schoolsync_test` |
| `BASE_URL` | Running API URL for `tests/public` | `http://localhost:8000` |
| `LOG_LEVEL` | Logging verbosity (`INFO`, `DEBUG`, etc.) | `INFO` |
| `BUILD_WORKERS` | Number of in-process background build threads | `2` |
| `BUILD_BATCH_SIZE` | Raw row fetch batch size during builds | `10000` |

---

## Database Migrations & Seeding

Apply all Alembic migrations on an empty database:

```bash
make migrate
```

Load Term 1 seed data (~371,000 rows across `green_valley` and `sunrise`):

```bash
make seed
```

To load Term 2 seed data later:

```bash
.venv/bin/python seed/load_seed.py --term 2
```

---

## Running the Application

```bash
make run
```

The API will be available at `http://localhost:8000` (health check at `GET /health`).

---

## Testing

Run unit, security, and PostgreSQL integration tests:

```bash
make test
```

To run the supplied public suite against a running server:

```bash
BASE_URL=http://localhost:8000 DATABASE_URL=$DATABASE_URL .venv/bin/pytest tests/public -v
```

> **Note on local verification:** In the build environment where this repository was authored, PostgreSQL 16 was not installed/running on `localhost:5432`, so the 68 unit and security tests ran and passed while the PostgreSQL integration test was skipped and `tests/public` + the 250,000-row live benchmark await execution against a live PostgreSQL 16 instance.

---

## Design Decisions & Known Limitations

See [docs/ADR.md](docs/ADR.md) for the one-page Architecture Decision Record covering storage, versioning, transactions, background jobs, tenant isolation, dynamic SQL safety, and performance trade-offs.

**Known Limitations:**
- Background build jobs run in an in-process `ThreadPoolExecutor`; if the API process restarts mid-build, in-flight `running` jobs are not automatically re-queued on startup (safe because staging writes are transactional and never expose partial data).
- Clean records are stored as typed `JSONB` keyed by `meaning` rather than per-version dynamic DDL tables; at 10x scale, partitioning `clean_records` by `(tenant_id, dataset)` or using dedicated per-version tables can be introduced behind the repository layer.
