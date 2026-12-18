from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql://schoolsync:schoolsync@localhost:5432/schoolsync"
    test_database_url: str = "postgresql://schoolsync:schoolsync@localhost:5432/schoolsync_test"
    tenants_file: str = str(BASE_DIR / "seed" / "tenants.json")
    log_level: str = "INFO"
    build_workers: int = 2
    build_batch_size: int = 10000

    @property
    def sqlalchemy_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        return url

    def load_tenant_keys(self) -> dict[str, str]:
        path = Path(self.tenants_file)
        if not path.is_absolute():
            path = BASE_DIR / path
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
