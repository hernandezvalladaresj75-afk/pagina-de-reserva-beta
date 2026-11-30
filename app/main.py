"""Aplicación principal FastAPI que expone la interfaz web y la API REST."""

import logging
from contextlib import asynccontextmanager
from datetime import date
from typing import AsyncGenerator, List, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Gestiona el ciclo de vida de la aplicación."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await seed_initial_facilities(session)
    yield


app = FastAPI(
    title="ArenaSport - Sistema Integral de Reservas",
    description="Plataforma para gestión de canchas, eventos, cumpleaños y fiestas infantiles.",
    version="1.1.0",
    lifespan=lifespan,
)

templates = Jinja2Templates(directory="app/templates")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def render_home(request: Request) -> HTMLResponse:
    """Renderiza la página principal de reservas (compatible con Starlette reciente)."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={},
    )


@app.get("/api/facilities", response_model=List[FacilityOut])
async def list_facilities(
    category: Optional[CategoryType] = Query(None, description="Filtrar por categoría"),
    db: AsyncSession = Depends(get_db),
) -> List[Facility]:
    """Lista todas las canchas y salones disponibles."""
    stmt = select(Facility)
    if category:
        stmt = stmt.where(Facility.category == category)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@app.get("/api/reservations", response_model=List[ReservationOut])
async def list_reservations(
    date_filter: Optional[date] = Query(None, description="Filtrar por fecha (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
) -> List[ReservationOut]:
    """Obtiene las reservas registradas, con filtro opcional por fecha."""
    reservations = await get_reservations_filtered(db, target_date=date_filter)
    output: List[ReservationOut] = []
    for res in reservations:
        item = ReservationOut.model_validate(res)
        item.owner_whatsapp_url = build_owner_whatsapp_link(res)
        output.append(item)
    return output


@app.post(
    "/api/reservations",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
)
async def book_facility(
    payload: ReservationCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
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

    # Ejecutar notificación por email sin frenar la respuesta al usuario
    background_tasks.add_task(notify_owner_new_booking, reservation)

    response_data = ReservationOut.model_validate(reservation)
    response_data.owner_whatsapp_url = build_owner_whatsapp_link(reservation)
    return response_data


@app.patch("/api/reservations/{reservation_id}/cancel", response_model=ReservationOut)
async def cancel_booking(
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
) -> ReservationOut:
    """Cancela una reserva existente y libera su horario."""
    try:
        reservation = await cancel_reservation(db, reservation_id)
        item = ReservationOut.model_validate(reservation)
        item.owner_whatsapp_url = build_owner_whatsapp_link(reservation)
        return item
    except FacilityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))