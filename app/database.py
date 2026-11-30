"""Módulo de configuración de la conexión asíncrona a la base de datos."""

import logging
import ssl
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_SQLITE_URL = "sqlite+aiosqlite:///./complejo_deportivo.db"


def _build_ssl_context(mode: str) -> ssl.SSLContext:
    """Construye un `SSLContext` compatible con `asyncpg` según el modo SSL solicitado."""
    normalized = mode.strip().lower()
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    if normalized in {"verify-ca", "verify-full"}:
        ctx.check_hostname = normalized == "verify-full"
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def normalize_database_url(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Normaliza la URL de base de datos para SQLAlchemy asíncrono y extrae connect_args.

    Convierte URLs estándar de Render (`postgres://`, `postgresql://`) al driver
    asíncrono `postgresql+asyncpg://` y traduce parámetros incompatibles con
    `asyncpg` como `sslmode` a un `ssl.SSLContext` en `connect_args`.

    Args:
        raw_url: Cadena de conexión configurada en el entorno.

    Returns:
        Tupla `(url_normalizada, connect_args)`.
    """
    cleaned = raw_url.strip() if raw_url else DEFAULT_SQLITE_URL
    if not cleaned:
        cleaned = DEFAULT_SQLITE_URL

    if cleaned.startswith("postgres://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgres://"):]
    elif cleaned.startswith("postgresql://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql://"):]
    elif cleaned.startswith("postgresql+psycopg2://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql+psycopg2://"):]
    elif cleaned.startswith("postgresql+psycopg://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql+psycopg://"):]
    elif cleaned.startswith("sqlite:///"):
        cleaned = "sqlite+aiosqlite:///" + cleaned[len("sqlite:///"):]

    if cleaned.startswith("sqlite"):
        return cleaned, {"check_same_thread": False}

    connect_args: dict[str, Any] = {}
    parsed = urlsplit(cleaned)
    if parsed.query:
        filtered_params: list[tuple[str, str]] = []
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            lowered = key.lower()
            if lowered in {"sslmode", "ssl"}:
                if value.strip().lower() != "disable":
                    connect_args["ssl"] = _build_ssl_context(value)
            elif lowered == "channel_binding":
                continue
            else:
                filtered_params.append((key, value))
        cleaned = urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                urlencode(filtered_params),
                parsed.fragment,
            )
        )

    return cleaned, connect_args


DATABASE_URL, CONNECT_ARGS = normalize_database_url(settings.DATABASE_URL)
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=not IS_SQLITE,
    connect_args=CONNECT_ARGS,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Clase base declarativa para todos los modelos SQLAlchemy."""


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Provee una sesión de base de datos asíncrona por petición HTTP.

    Yields:
        AsyncSession: Sesión activa de SQLAlchemy.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception as exc:
            logger.error("Error en la transacción de base de datos: %s", exc)
            await session.rollback()
            raise
        finally:
            await session.close()
