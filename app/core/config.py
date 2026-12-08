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
    rag_enabled: bool = False
    rag_embedding_provider: Literal["sentence_transformers", "openai"] = "sentence_transformers"
    rag_embedding_model: str | None = Field(default=None, min_length=1, max_length=200)
    rag_embedding_base_url: str | None = None
    rag_embedding_api_key: SecretStr | None = None
    rag_max_results: int = Field(default=5, ge=1, le=10)
    rag_min_similarity: float = Field(default=0.3, ge=-1, le=1)
    multi_agent_enabled: bool = False
    multi_agent_max_output_tokens: int = Field(default=1200, ge=128, le=4000)
    multi_agent_run_stale_seconds: int = Field(default=1200, ge=60, le=7200)
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    otel_service_name: str = Field(default="energia-review-hub", min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_llm_configuration(self):
        if self.llm_provider == "openai" and (
            self.openai_api_key is None
            or not self.openai_api_key.get_secret_value().strip()
        ):
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai.")
        if self.rag_enabled and self.rag_embedding_provider == "openai":
            embedding_api_key = self.rag_embedding_api_key or self.openai_api_key
            if (
                embedding_api_key is None
                or not embedding_api_key.get_secret_value().strip()
            ):
                raise ValueError(
                    "RAG_EMBEDDING_API_KEY or OPENAI_API_KEY is required when "
                    "RAG_EMBEDDING_PROVIDER=openai and RAG_ENABLED=true."
                )
        if self.multi_agent_enabled and self.llm_provider == "disabled":
            raise ValueError(
                "LLM_PROVIDER must be configured when MULTI_AGENT_ENABLED=true."
            )
        return self
