from pathlib import Path
from typing import Literal
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )
    database_url: str = "postgresql+psycopg://energia@localhost:5432/energia"
    upload_dir: Path = Path("data/uploads")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    jwt_secret_key: SecretStr | None = None
    access_token_minutes: int = Field(default=15, gt=0)
    refresh_token_days: int = Field(default=7, gt=0)
    llm_provider: Literal["disabled", "openai", "ollama"] = "disabled"
    llm_model: str | None = Field(default=None, min_length=1, max_length=120)
    llm_base_url: str | None = None
    openai_api_key: SecretStr | None = None
    llm_timeout_seconds: int = Field(default=90, gt=0, le=600)
    max_analysis_pages: int = Field(default=100, gt=0)
    max_analysis_text_chars: int = Field(default=40000, gt=0)
    ocr_languages: str = "por+eng"
    ocr_page_timeout_seconds: int = Field(default=30, gt=0, le=300)

    @model_validator(mode="after")
    def validate_llm_configuration(self):
        if self.llm_provider == "openai" and (
            self.openai_api_key is None
            or not self.openai_api_key.get_secret_value().strip()
        ):
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai.")
        return self
