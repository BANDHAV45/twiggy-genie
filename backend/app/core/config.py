from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    APP_NAME: str = "Twiggy Genie"
    APP_ENV: str = "development"

    # Database configuration
    DATABASE_URL: str = "sqlite:///./twiggy.db"

    # Authentication configuration
    JWT_SECRET_KEY: SecretStr
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    # Order security configuration
    CONFIRMATION_EXPIRE_SECONDS: int = 300
    ORDER_RECONFIRM_THRESHOLD: int = 2000

    # Application timezone
    TIMEZONE: str = "Asia/Kolkata"

    # Gemini LLM configuration
    GEMINI_API_KEY: SecretStr | None = None

    GEMINI_MODEL: str = Field(
        default="gemini-3.5-flash-lite",
        min_length=1,
    )

    GEMINI_TEMPERATURE: float = Field(
        default=0.2,
        ge=0,
        le=2,
    )

    GEMINI_MAX_OUTPUT_TOKENS: int = Field(
        default=2048,
        gt=0,
    )

    # Agent execution configuration
    AGENT_MAX_ITERATIONS: int = Field(
        default=8,
        ge=1,
        le=30,
    )

    AGENT_TIMEOUT_SECONDS: int = Field(
        default=90,
        ge=10,
        le=300,
    )

    # MCP client configuration
    MCP_SERVER_URL: str = "http://127.0.0.1:8000/mcp"

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
