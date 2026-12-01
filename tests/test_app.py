"""Pruebas automatizadas para ArenaSport Complex."""

import json
import ssl
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import main as main_module
from app.config import Settings, settings
from app.database import Base, get_db, normalize_database_url
from app.services import seed_initial_facilities


async def asgi_request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    query_string: str = "",
) -> tuple[int, dict[str, str], bytes]:
    """Ejecuta una petición HTTP directa contra la app ASGI sin dependencias externas."""
    raw_headers: list[tuple[bytes, bytes]] = []
    payload_bytes = b""

    if body is not None:
        payload_bytes = json.dumps(body).encode("utf-8")
        raw_headers.append((b"content-type", b"application/json"))
        raw_headers.append((b"content-length", str(len(payload_bytes)).encode("ascii")))

    if headers:
        for key, value in headers.items():
            raw_headers.append((key.lower().encode("latin-1"), value.encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("ascii"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }

    sent_body = False
    response_status = 500
    response_headers: dict[str, str] = {}
    response_chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": payload_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal response_status, response_headers
        if message["type"] == "http.response.start":
            response_status = message["status"]
            response_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            response_chunks.append(message.get("body", b""))

    await main_module.app(scope, receive, send)
    return response_status, response_headers, b"".join(response_chunks)


@pytest_asyncio.fixture
async def isolated_db(tmp_path: Path):
    """Configura una base SQLite temporal aislada por cada prueba."""
    db_file = tmp_path / "test_arenasport.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    test_session_maker = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with test_session_maker() as session:
        await seed_initial_facilities(session)

    async def override_get_db():
        async with test_session_maker() as session:
            yield session

    main_module.app.dependency_overrides[get_db] = override_get_db
    main_module.booking_rate_limiter.reset()

    try:
        yield
    finally:
        main_module.app.dependency_overrides.clear()
        await test_engine.dispose()


def test_normalize_database_url_variants() -> None:
    """Verifica la normalización de URLs SQLite y PostgreSQL de Render."""
    url_pg, args_pg = normalize_database_url(
        "postgres://user:pass@db.render.com:5432/arenasport?sslmode=require"
    )
    assert url_pg == "postgresql+asyncpg://user:pass@db.render.com:5432/arenasport"
    assert isinstance(args_pg["ssl"], ssl.SSLContext)
    assert args_pg["ssl"].verify_mode == ssl.CERT_NONE

    url_pg2, args_pg2 = normalize_database_url(
        "postgresql://user:pass@localhost:5432/arenasport"
    )
    assert url_pg2 == "postgresql+asyncpg://user:pass@localhost:5432/arenasport"
    assert args_pg2 == {}

    url_sqlite, args_sqlite = normalize_database_url("sqlite:///./local.db")
    assert url_sqlite == "sqlite+aiosqlite:///./local.db"
    assert args_sqlite == {"check_same_thread": False}


def test_settings_handles_empty_numeric_env_vars(monkeypatch) -> None:
    """Verifica que variables vacías en Render no rompan la carga de Settings."""
    monkeypatch.setenv("SMTP_PORT", "")
    monkeypatch.setenv("APP_PORT", "")
    monkeypatch.setenv("PORT", "")
    loaded = Settings(_env_file=None)
    assert loaded.SMTP_PORT == 587
    assert loaded.APP_PORT == 8000
    assert loaded.PORT is None


@pytest.mark.asyncio
async def test_health_home_and_facilities(isolated_db) -> None:
    """Valida health check, cabeceras de seguridad, home y catálogo inicial."""
    status_code, headers, body = await asgi_request("GET", "/health")
    assert status_code == 200
    assert json.loads(body)["status"] == "ok"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"

    home_status, _, home_body = await asgi_request("GET", "/")
    assert home_status == 200
    assert b"ArenaSport Complex" in home_body

    fac_status, _, fac_body = await asgi_request("GET", "/api/facilities")
    assert fac_status == 200
    facilities = json.loads(fac_body)
    assert len(facilities) == 5


@pytest.mark.asyncio
async def test_booking_conflict_and_admin_cancel(isolated_db, monkeypatch) -> None:
    """Valida creación, rechazo por choque horario y cancelación con X-Admin-Key."""
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "super-secret-key")
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")

    start = settings.current_local_datetime() + timedelta(days=1, hours=2)
    end = start + timedelta(hours=2)

    payload = {
        "facility_id": 1,
        "customer_name": "Carlos Mendoza",
        "customer_email": "carlos@example.com",
        "customer_phone": "+584141234567",
        "start_time": start.isoformat(timespec="minutes"),
        "end_time": end.isoformat(timespec="minutes"),
        "guests_count": 10,
        "special_notes": "Partido amistoso",
    }

    create_status, _, create_body = await asgi_request(
        "POST", "/api/reservations", body=payload
    )
    assert create_status == 201
    created = json.loads(create_body)
    assert created["total_price"] == 90.0
    assert "https://wa.me/584127396612?text=" in created["owner_whatsapp_url"]
    decoded_msg = parse_qs(urlsplit(created["owner_whatsapp_url"]).query)["text"][0]
    assert "NUEVA RESERVA #" in decoded_msg
    assert "%20" not in decoded_msg

    index_html = Path("app/templates/index.html").read_text(encoding="utf-8")
    assert "encodeURI(" not in index_html

    conflict_status, _, _ = await asgi_request(
        "POST", "/api/reservations", body=payload
    )
    assert conflict_status == 409

    res_id = created["id"]
    unauth_status, _, _ = await asgi_request(
        "PATCH", f"/api/reservations/{res_id}/cancel"
    )
    assert unauth_status == 401

    wrong_status, _, _ = await asgi_request(
        "PATCH",
        f"/api/reservations/{res_id}/cancel",
        headers={"X-Admin-Key": "wrong-key"},
    )
    assert wrong_status == 403

    ok_status, _, ok_body = await asgi_request(
        "PATCH",
        f"/api/reservations/{res_id}/cancel",
        headers={"X-Admin-Key": "super-secret-key"},
    )
    assert ok_status == 200
    assert json.loads(ok_body)["status"] == "cancelada"

    rebook_status, _, _ = await asgi_request(
        "POST", "/api/reservations", body=payload
    )
    assert rebook_status == 201


@pytest.mark.asyncio
async def test_rate_limit_enforced_by_ip(isolated_db, monkeypatch) -> None:
    """Verifica que el limitador de tasa devuelva 429 al superar la cuota."""
    monkeypatch.setattr(main_module.booking_rate_limiter, "max_requests", 2)
    monkeypatch.setattr(main_module.booking_rate_limiter, "window_seconds", 60)

    bad_payload = {"facility_id": 1}
    headers = {"X-Forwarded-For": "203.0.113.10"}

    r1, _, _ = await asgi_request("POST", "/api/reservations", body=bad_payload, headers=headers)
    r2, _, _ = await asgi_request("POST", "/api/reservations", body=bad_payload, headers=headers)
    r3, _, _ = await asgi_request("POST", "/api/reservations", body=bad_payload, headers=headers)

    assert r1 == 422
    assert r2 == 422
    assert r3 == 429
