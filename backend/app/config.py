"""Configuration management for the AuditLens backend."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AuditLens Backend"
    app_version: str = "0.1.0"

    llm_provider: Literal["auto", "gemini", "openai", "none"] = "auto"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    llm_timeout_seconds: float = 45.0

    github_token: str = ""

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    public_base_url: str = ""

    playwright_headless: bool = True
    max_crawl_pages: int = Field(default=3, ge=1, le=10)
    crawl_timeout_ms: int = Field(default=20000, ge=3000, le=60000)
    max_js_files_per_page: int = Field(default=15, ge=1, le=50)
    max_js_bytes: int = Field(default=512_000, ge=10_000, le=5_000_000)

    artifact_dir: Path = Path(__file__).resolve().parent.parent / "artifacts"

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["*"]

    @property
    def active_llm_provider(self) -> Literal["gemini", "openai", "none"]:
        if self.llm_provider == "none":
            return "none"
        if self.llm_provider == "gemini":
            return "gemini" if self.gemini_api_key.strip() else "none"
        if self.llm_provider == "openai":
            return "openai" if self.openai_api_key.strip() else "none"
        # Auto mode: prefer Gemini, then OpenAI
        if self.gemini_api_key.strip():
            return "gemini"
        if self.openai_api_key.strip():
            return "openai"
        return "none"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    settings = Settings()
    settings.artifact_dir.mkdir(parents=True, exist_ok=True)
    return settings
