"""Aplicación principal FastAPI que expone la interfaz web y la API REST."""

import hmac
import logging
import time
from collections import defaultdict, deque
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal, Base, engine, get_db
from app.models import CategoryType, Facility
from app.notifications import build_owner_whatsapp_link, notify_owner_new_booking
from app.schemas import FacilityOut, ReservationCreate, ReservationOut
from app.services import (
    BookingConflictError,
    FacilityNotFoundError,
    cancel_reservation,
    create_reservation,
    get_reservations_filtered,
    seed_initial_facilities,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class InMemoryRateLimiter:
    """Limitador de tasa por IP en ventana deslizante para proteger endpoints públicos."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        """Limpia los registros acumulados (útil en pruebas unitarias)."""
        self._hits.clear()

    def check(self, client_ip: str) -> None:
        """Valida si la IP aún tiene cuota disponible; lanza 429 si excede el límite."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        timestamps = self._hits[client_ip]

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if len(timestamps) >= self.max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Demasiadas solicitudes de reserva. Intenta nuevamente en unos segundos.",
            )

        timestamps.append(now)


booking_rate_limiter = InMemoryRateLimiter(
    max_requests=settings.RATE_LIMIT_MAX_REQUESTS,
    window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
)


def _extract_client_ip(request: Request) -> str:
    """Obtiene la IP real del cliente considerando proxies inversos (`X-Forwarded-For`)."""
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        first_hop = forwarded_for.split(",")[0].strip()
        if first_hop:
            return first_hop
    return request.client.host if request.client else "unknown"


async def enforce_booking_rate_limit(request: Request) -> None:
    """Dependencia FastAPI que aplica rate limiting a la creación de reservas."""
    client_ip = _extract_client_ip(request)
    booking_rate_limiter.check(client_ip)


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def verify_admin_key(
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> None:
    """Valida la cabecera `X-Admin-Key` en tiempo constante para acciones administrativas."""
    configured_key = settings.ADMIN_API_KEY.strip()
    if not configured_key:
        if settings.is_production:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="ADMIN_API_KEY no configurada en el entorno de producción.",
            )
        logger.warning(
            "ADMIN_API_KEY no definida: permitiendo cancelación en modo desarrollo."
        )
        return

    if not x_admin_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere la cabecera X-Admin-Key para cancelar reservas.",
        )

    if not hmac.compare_digest(x_admin_key, configured_key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Clave administrativa inválida.",
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Gestiona el ciclo de vida de inicialización y cierre de la aplicación."""
    logger.info(
        "Iniciando ArenaSport (env=%s, db_dialect=%s)...",
        settings.ENVIRONMENT,
        engine.dialect.name,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await seed_initial_facilities(session)
    logger.info("Base de datos y catálogo inicial listos.")
    yield
    await engine.dispose()
    logger.info("Motor de base de datos cerrado correctamente.")


app = FastAPI(
    title="ArenaSport - Sistema Integral de Reservas",
    description="Plataforma para gestión de canchas, eventos, cumpleaños y fiestas infantiles.",
    version="1.2.0",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next) -> Response:
    """Inyecta cabeceras HTTP de seguridad en todas las respuestas."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if settings.is_production:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    return response


@app.get("/health", tags=["Sistema"])
async def health_check(db: DbSession) -> JSONResponse:
    """Verifica que el servicio web y la base de datos respondan correctamente."""
    try:
        await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        logger.error("Fallo en health check de base de datos: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "database": "unavailable"},
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "database": "connected",
            "environment": settings.ENVIRONMENT,
        },
    )


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def render_home(request: Request) -> HTMLResponse:
    """Renderiza la página principal de reservas."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={},
    )


@app.get("/api/facilities", response_model=list[FacilityOut])
async def list_facilities(
    db: DbSession,
    category: Annotated[CategoryType | None, Query(description="Filtrar por categoría")] = None,
) -> list[Facility]:
    """Lista todas las canchas y salones disponibles."""
    stmt = select(Facility)
    if category:
        stmt = stmt.where(Facility.category == category)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@app.get("/api/reservations", response_model=list[ReservationOut])
async def list_reservations(
    db: DbSession,
    date_filter: Annotated[
        date | None, Query(description="Filtrar por fecha (YYYY-MM-DD)")
    ] = None,
) -> list[ReservationOut]:
    """Obtiene las reservas registradas, con filtro opcional por fecha."""
    reservations = await get_reservations_filtered(db, target_date=date_filter)
    output: list[ReservationOut] = []
    for res in reservations:
        item = ReservationOut.model_validate(res)
        item.owner_whatsapp_url = build_owner_whatsapp_link(res)
        output.append(item)
    return output


@app.post(
    "/api/reservations",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_booking_rate_limit)],
)
async def book_facility(
    payload: ReservationCreate,
    background_tasks: BackgroundTasks,
    db: DbSession,
) -> ReservationOut:
    """Registra una reserva y dispara las notificaciones al propietario en segundo plano."""
    try:
        reservation = await create_reservation(db, payload)
    except FacilityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except BookingConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    background_tasks.add_task(notify_owner_new_booking, reservation)

    response_data = ReservationOut.model_validate(reservation)
    response_data.owner_whatsapp_url = build_owner_whatsapp_link(reservation)
    return response_data


@app.patch(
    "/api/reservations/{reservation_id}/cancel",
    response_model=ReservationOut,
    dependencies=[Depends(verify_admin_key)],
)
async def cancel_booking(
    reservation_id: int,
    db: DbSession,
) -> ReservationOut:
    """Cancela una reserva existente y libera su horario."""
    try:
        reservation = await cancel_reservation(db, reservation_id)
        item = ReservationOut.model_validate(reservation)
        item.owner_whatsapp_url = build_owner_whatsapp_link(reservation)
        return item
    except FacilityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
