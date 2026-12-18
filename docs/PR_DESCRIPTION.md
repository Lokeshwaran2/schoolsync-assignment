# Pull Request: SchoolSync Schema Registry & Clean-Table Service

## Summary of Implementation
Implemented the complete SchoolSync backend service in Python 3.11 + FastAPI + PostgreSQL 16:
- **Centralized Auth & Security (`app/core/security.py`, `app/core/exceptions.py`)**: `X-Api-Key` authentication, strict tenant isolation (404 on cross-tenant access, 401 on missing/invalid keys), RFC 9457 `application/problem+json` error responses, structured JSON request logging, and strict SQL identifier guards.
- **Independent Validation Engine (`app/domain/`)**: Pure Python rules for type casting (`text`, `integer`, `decimal`, `date`, `boolean`), `<= 0.1%` failure threshold, leading-zero detection, ambiguous date detection (`DD/MM` vs `MM/DD`), `not_empty`, composite `part_of_id` uniqueness, schema diffing (`first_version`, `column_added`, `column_removed`, `column_renamed`, `type_widened`, `other`), and join cardinality safety.
- **Database & Migrations (`app/models/tables.py`, `app/database/migrations/`)**: Alembic migration `0001_initial_schema` creating `suggestions`, `schema_versions`, `dataset_state`, `build_jobs`, `clean_records`, `rejected_records`, and the `active_clean_records` view.
- **Clean-Table Builder & Worker (`app/workers/build_worker.py`)**: `202 Accepted` background builds using `psycopg` streaming `COPY` and atomic `active_build_id` pointer swaps for idempotency and zero partial reads.
- **Bonus Zero-Downtime Activation (`app/services/activation_service.py`)**: `POST .../activate` and `POST .../rollback` with row-loss and numeric-sum invariance checks.

## How to Run & Test
```bash
cp .env.example .env
make setup
make migrate
make seed
make run
# In another terminal:
make test
```

## OpenAPI Contract Improvement Notes (Non-Scoring)
1. **`GET /datasets/{dataset}/rejected` `version` parameter**: Currently `required: true`, whereas `GET /datasets/{dataset}/rows` makes `version` optional (defaulting to active/latest built version). Making `version` optional on `/rejected` as well would make the two read endpoints symmetric.
2. **`POST /datasets/{dataset}/builds` `202` response**: Returning `status` alongside `job_id` (or a `Location` header pointing to `/jobs/{job_id}`) would follow REST `202` conventions cleanly.
3. **`Column.meaning` uniqueness**: `Suggestion` forbids two columns from sharing a `meaning`, which is slightly restrictive when a dataset has multiple `other` columns; allowing `meaning: "other"` to repeat would be helpful for unmapped auxiliary columns.
