import json
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="CUAS_",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origins: list[str] = ["http://localhost", "http://127.0.0.1"]
    log_level: str = "INFO"
    database_url: str = "sqlite:///./cuas.db"
    mock_daemon: bool = False
    daemon_socket_path: str = "/run/cuas/device-daemon.sock"
    daemon_timeout_seconds: float = 1.0

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()

