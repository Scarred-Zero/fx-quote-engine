from decimal import Decimal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Real-Time FX & Cross-Border Quote Engine"
    app_version: str = "1.0.0"
    database_url: str = (
        "postgresql+asyncpg://fx_user:fx_password@localhost:5432/fx_quote_engine"
    )
    auto_create_tables: bool = True

    spread_percentage: Decimal = Decimal("1.50")
    fee_percentage: Decimal = Decimal("0.50")
    quote_ttl_seconds: int = 60
    rate_refresh_seconds: int = 15
    flat_fee_usd: Decimal = Decimal("2.50")
    flat_fee_gbp: Decimal = Decimal("2.00")
    flat_fee_eur: Decimal = Decimal("2.00")
    flat_fee_ngn: Decimal = Decimal("1500.00")

    @property
    def flat_fees_by_source(self) -> dict[str, Decimal]:
        return {
            "USD": self.flat_fee_usd,
            "GBP": self.flat_fee_gbp,
            "EUR": self.flat_fee_eur,
            "NGN": self.flat_fee_ngn,
        }


settings = Settings()
