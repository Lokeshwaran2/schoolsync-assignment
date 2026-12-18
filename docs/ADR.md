# Architecture Decision Record (ADR): SchoolSync Backend

## 1. Clean-Table Storage Strategy
**Decision:** Store clean rows in a single relational `clean_records` table (`build_id`, `tenant_id`, `dataset`, `version`, `source_file`, `source_row`, `data JSONB`) keyed by `meaning`, with a composite `UNIQUE (build_id, source_file, source_row)` constraint and covering B-tree index `(build_id, source_file, source_row)`.
**Alternatives Considered:** Creating dynamic physical tables per `(tenant, dataset, version)` via DDL (`CREATE TABLE clean_gv_students_v1 ...`). Dynamic DDL complicates Alembic migrations, increases catalog bloat with 50+ tenants × many versions, and expands the SQL-injection surface. `JSONB` keyed by validated `Meaning` enum values eliminates dynamic DDL completely while preserving typed JSON values (numbers, booleans, ISO dates, nulls) and supporting keyset pagination via the B-tree index.

## 2. Versioning & Concurrency Strategy
**Decision:** Maintain immutable `schema_versions` rows per `(tenant_id, dataset, version)` with a `UNIQUE (tenant_id, dataset, version)` constraint. Version creation and activation acquire `pg_advisory_xact_lock(hashtext('schoolsync:' || tenant_id || ':' || dataset))` inside the transaction.
**Why:** Prevents race conditions when two approvals arrive concurrently for the same dataset, guarantees sequential numbering (`1, 2, 3...`), and ensures identical schemas return the existing version without duplicates.

## 3. Atomic Build & Idempotency Strategy
**Decision:** Every build writes to a unique `build_id` inside a single PostgreSQL transaction using `psycopg` streaming `COPY ... FROM STDIN`. Only upon completion does the transaction atomically update `schema_versions.active_build_id = :build_id` and delete rows from superseded builds of that same version.
**Why:** Readers of a version always query `WHERE build_id = active_build_id`, so a half-built or failed build is never visible, rebuilding the same version twice never duplicates rows, and 250,000 rows stream via `COPY` in seconds rather than 250k ORM `INSERT`s.

## 4. Background Processing Strategy
**Decision:** Use a PostgreSQL-backed `build_jobs` table paired with an in-process `ThreadPoolExecutor` (`BUILD_WORKERS=2`), returning `202 Accepted` immediately with `job_id`.
**Production Path:** Without Docker/Redis/Celery, an in-process executor satisfies the single-process constraint cleanly. In production, the `build_jobs` table acts as an outbox/queue that dedicated worker processes can poll using `SELECT ... FOR UPDATE SKIP LOCKED`.

## 5. Tenant Isolation & Dynamic SQL Safety
**Decision:** Enforce `X-Api-Key` resolution and path-tenant matching in a single FastAPI dependency (`get_current_tenant`). Any cross-tenant access returns `404` (`application/problem+json`), never `403`. All SQL queries use bound parameters; no user-supplied column or table name is ever interpolated into SQL, and `validate_sql_identifier` / `quote_sql_identifier` guard any identifier operations.

## 6. Zero-Downtime Version Switching (Bonus)
**Decision:** Track `active_version` and `previous_version` in `dataset_state` and expose an `active_clean_records` PostgreSQL view joining `dataset_state -> schema_versions -> clean_records`. `activate` builds the target version in the background while readers stay on the old version, verifies no active rows are lost and no numeric `SUM` changes, and flips `dataset_state.active_version` in one transaction.
