from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RELATIVE_SQLITE_PREFIX = "sqlite:///./"


class Settings(BaseSettings):
    app_name: str = "CBSE Question Bank API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    # MySQL, for example mysql+pymysql://qbank_app:PASSWORD@127.0.0.1:3306/qbank?charset=utf8mb4
    # SQLite also works, for a quick local trial or for tests.
    database_url: str = "sqlite:///./qbank.db"
    log_level: str = "INFO"
    # The API checks at startup that the database's structure is current, and refuses to
    # start if not. It never changes the structure itself; run Alembic for that.
    check_database_on_startup: bool = True

    google_api_key: str | None = None
    cbse_text_model: str = "gemini-2.5-flash-lite"
    cbse_pdf_vision_model: str = "gemini-2.5-flash-lite"
    cbse_generator_timeout_seconds: float = 240.0

    # Cost controls. Prices are USD per 1M tokens for the configured model.
    cbse_pdf_context_char_limit: int = 12000
    cbse_ocr_max_pages: int = 60
    cbse_generation_max_retries: int = 2
    # An independent check of each answer, at about $0.0001 per question.
    cbse_verify_answers: bool = True
    cbse_max_questions_per_run: int = 50
    question_bank_max_batch_size: int = 10
    gemini_input_usd_per_million: float = 0.10
    gemini_cached_input_usd_per_million: float = 0.01
    gemini_output_usd_per_million: float = 0.40
    # Rupees per US dollar, used only to show costs in INR. Google bills Indian accounts in INR
    # at its own rate; set this to match your Google Cloud bill.
    usd_to_inr: float = 88.0

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def anchor_relative_sqlite_path(self) -> "Settings":
        """Point a relative SQLite URL at the project root, whatever the working directory."""
        if self.database_url.startswith(_RELATIVE_SQLITE_PREFIX):
            relative_path = self.database_url.removeprefix(_RELATIVE_SQLITE_PREFIX)
            self.database_url = f"sqlite:///{(PROJECT_ROOT / relative_path).as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
