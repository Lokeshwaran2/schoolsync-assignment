from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.core.security import quote_sql_identifier, validate_sql_identifier
from app.database.connection import get_db
from app.main import app


class _DummySession:
    pass


def _override_db():
    yield _DummySession()


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


def test_missing_api_key_returns_401_problem_json(client):
    r = client.get("/v1/tenants/green_valley/datasets/students/versions")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert {"type", "title", "status", "detail"} <= body.keys()


def test_invalid_api_key_returns_401(client):
    r = client.get(
        "/v1/tenants/green_valley/datasets/students/versions",
        headers={"X-Api-Key": "invalid_key_123"},
    )
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_cross_tenant_returns_404_not_403(client):
    r = client.get(
        "/v1/tenants/sunrise/datasets/students/versions",
        headers={"X-Api-Key": "gv_live_7f3a9c51e2"},
    )
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")


def test_body_tenant_mismatch_returns_422(client):
    r = client.post(
        "/v1/tenants/green_valley/suggestions",
        headers={"X-Api-Key": "gv_live_7f3a9c51e2"},
        json={
            "tenant_id": "sunrise",
            "dataset": "students",
            "columns": [
                {
                    "source_name": "Roll_No",
                    "meaning": "student_id",
                    "type": "text",
                    "can_be_empty": False,
                    "part_of_id": True,
                }
            ],
        },
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize(
    "bad_dataset",
    [
        "students; DROP TABLE raw_records",
        "students--bad",
        "Students",
        "123bad",
    ],
)
def test_hostile_dataset_name_rejected_422(client, bad_dataset):
    r = client.get(
        f"/v1/tenants/green_valley/datasets/{bad_dataset}/versions",
        headers={"X-Api-Key": "gv_live_7f3a9c51e2"},
    )
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")


def test_sql_identifier_guard_blocks_injection():
    with pytest.raises(ValueError):
        validate_sql_identifier("marks; DROP TABLE raw_records")
    with pytest.raises(ValueError):
        quote_sql_identifier('marks" OR 1=1--')
    assert quote_sql_identifier("valid_col_1") == '"valid_col_1"'
