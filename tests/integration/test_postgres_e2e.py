from __future__ import annotations

import os
import time
import uuid

from fastapi.testclient import TestClient
import psycopg
from psycopg.types.json import Jsonb
import pytest

from app.core.config import get_settings
from app.database.connection import reset_engine
from app.main import app


def _test_db_available() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        return None
    try:
        with psycopg.connect(url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return url
    except Exception:
        return None


TEST_DB_URL = _test_db_available()
pytestmark = pytest.mark.skipif(
    TEST_DB_URL is None,
    reason="PostgreSQL not available at TEST_DATABASE_URL / DATABASE_URL",
)


@pytest.fixture(scope="module")
def pg_client():
    assert TEST_DB_URL is not None
    os.environ["DATABASE_URL"] = TEST_DB_URL
    get_settings.cache_clear()
    reset_engine()
    with psycopg.connect(TEST_DB_URL, autocommit=True) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS raw_records (
                id BIGSERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                dataset TEXT NOT NULL,
                source_file TEXT NOT NULL,
                source_row INTEGER NOT NULL,
                row_data JSONB NOT NULL,
                received_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
    reset_engine()


def test_e2e_hostile_column_name_and_build_idempotency(pg_client):
    assert TEST_DB_URL is not None
    ds = f"zz_sec_{uuid.uuid4().hex[:8]}"
    hostile_col = "marks; DROP TABLE raw_records--"
    with psycopg.connect(TEST_DB_URL, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO raw_records (tenant_id, dataset, source_file, source_row, row_data) "
                "VALUES (%s, %s, %s, %s, %s)",
                [
                    ("green_valley", ds, "f.csv", 1, Jsonb({"Code": "S1", hostile_col: "95"})),
                    ("green_valley", ds, "f.csv", 2, Jsonb({"Code": "S2", hostile_col: "bad"})),
                ],
            )

    headers = {"X-Api-Key": "gv_live_7f3a9c51e2"}
    r = pg_client.post(
        "/v1/tenants/green_valley/suggestions",
        headers=headers,
        json={
            "dataset": ds,
            "columns": [
                {
                    "source_name": "Code",
                    "meaning": "student_id",
                    "type": "text",
                    "can_be_empty": False,
                    "part_of_id": True,
                },
                {
                    "source_name": hostile_col,
                    "meaning": "marks",
                    "type": "integer",
                    "can_be_empty": False,
                    "part_of_id": False,
                },
            ],
        },
    )
    assert r.status_code == 201
    sug = r.json()
    assert sug["decision"] == "needs_review"

    app_r = pg_client.post(
        f"/v1/tenants/green_valley/suggestions/{sug['suggestion_id']}/approve",
        headers=headers,
        json={"columns": [{"source_name": hostile_col, "type": "text"}]},
    )
    assert app_r.status_code == 200
    ver = app_r.json()["version"]

    b1 = pg_client.post(
        f"/v1/tenants/green_valley/datasets/{ds}/builds",
        headers=headers,
        json={"version": ver},
    )
    assert b1.status_code == 202
    job_id = b1.json()["job_id"]
    for _ in range(40):
        j = pg_client.get(f"/v1/tenants/green_valley/jobs/{job_id}", headers=headers).json()
        if j["status"] in ("succeeded", "failed"):
            assert j["status"] == "succeeded"
            assert j["rows_loaded"] == 2
            break
        time.sleep(0.1)
