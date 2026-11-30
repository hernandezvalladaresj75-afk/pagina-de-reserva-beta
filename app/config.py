"""Configuración centralizada de la aplicación mediante variables de entorno."""

from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic_settings import BaseSettings, SettingsConfigDict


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

    RATE_LIMIT_MAX_REQUESTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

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
