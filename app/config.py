"""Configuración centralizada de la aplicación mediante variables de entorno."""

from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INT_DEFAULTS = {
    "SMTP_PORT": 587,
    "APP_PORT": 8000,
    "RATE_LIMIT_MAX_REQUESTS": 10,
    "RATE_LIMIT_WINDOW_SECONDS": 60,
}


class Settings(BaseSettings):
    """Parámetros de configuración cargados desde el entorno o archivo `.env`."""

    ENVIRONMENT: str = "development"
    DATABASE_URL: str = "sqlite+aiosqlite:///./complejo_deportivo.db"
    ADMIN_API_KEY: str = ""
    APP_TIMEZONE: str = "America/Caracas"

    OWNER_EMAIL: str = "hernandezvalladaresj75@gmail.com"
    OWNER_WHATSAPP: str = "+584127396612"

    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""

    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000
    PORT: int | None = None

    RATE_LIMIT_MAX_REQUESTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator(
        "SMTP_PORT",
        "APP_PORT",
        "RATE_LIMIT_MAX_REQUESTS",
        "RATE_LIMIT_WINDOW_SECONDS",
        mode="before",
    )
    @classmethod
    def empty_str_to_int_default(cls, value: object, info: ValidationInfo) -> object:
        """Evita fallos de arranque si una variable numérica queda vacía en Render."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return _INT_DEFAULTS[info.field_name]
        return value

    @field_validator("PORT", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: object) -> object:
        """Convierte `PORT=""` en `None`."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @property
    def is_production(self) -> bool:
        """Indica si la aplicación corre en modo producción."""
        return self.ENVIRONMENT.strip().lower() == "production"

    def current_local_datetime(self) -> datetime:
        """Retorna la fecha y hora actual sin tzinfo en la zona horaria configurada."""
        try:
            tz = ZoneInfo(self.APP_TIMEZONE)
            return datetime.now(tz).replace(tzinfo=None)
        except (ZoneInfoNotFoundError, ValueError):
            return datetime.now()


@lru_cache
def get_settings() -> Settings:
    """Retorna la instancia cacheada de configuración."""
    return Settings()


settings = get_settings()
