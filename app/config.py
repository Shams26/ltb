"""Validated application settings with safe trading defaults."""

from decimal import Decimal
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from environment variables and an optional .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: SecretStr = Field(default=SecretStr(""), repr=False)
    trading_mode: Literal["paper", "live"] = "paper"
    live_trading_enabled: bool = False
    paper_starting_balance: Decimal = Field(default=Decimal("100"), ge=Decimal("70"))
    max_open_positions: int = Field(default=2, ge=1, le=2)
    max_risk_per_trade: Decimal = Field(default=Decimal("0.01"), gt=0, le=Decimal("0.01"))
    min_setup_quality: int = Field(default=80, ge=0, le=100)
    minimum_net_profit_other: Decimal = Field(default=Decimal("2.00"), gt=0)
    minimum_net_profit_ftf_rftf: Decimal = Field(default=Decimal("0.65"), gt=0)
    minimum_managed_equity: Decimal = Field(default=Decimal("70"), ge=Decimal("70"))
    supabase_url: str = ""
    supabase_publishable_key: SecretStr = Field(default=SecretStr(""), repr=False)

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: SecretStr) -> SecretStr:
        """Translate Supabase's standard PostgreSQL URL for async SQLAlchemy."""
        raw = value.get_secret_value()
        if raw.startswith("postgresql://"):
            raw = raw.replace("postgresql://", "postgresql+asyncpg://", 1)
        elif raw.startswith("postgres://"):
            raw = raw.replace("postgres://", "postgresql+asyncpg://", 1)
        return SecretStr(raw)

    @property
    def database_configured(self) -> bool:
        value = self.database_url.get_secret_value()
        return value.startswith("postgresql+asyncpg://")


settings = Settings()
