"""Capa de servicios con reglas de negocio, cálculo de tarifas y control de choques."""

import logging
from datetime import date, datetime, time
from typing import List, Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import CategoryType, Facility, Reservation, ReservationStatus
from app.schemas import ReservationCreate

logger = logging.getLogger(__name__)


class BookingConflictError(Exception):
    """Excepción lanzada cuando existe un solapamiento horario en la instalación."""
    pass


class FacilityNotFoundError(Exception):
    """Excepción lanzada cuando la instalación o reserva solicitada no existe."""
    pass


async def seed_initial_facilities(db: AsyncSession) -> None:
    """Inicializa el catálogo base del complejo si la base de datos está vacía."""
    result = await db.execute(select(Facility).limit(1))
    if result.scalar_one_or_none() is not None:
        return

    default_facilities = [
        Facility(
            name="Cancha Fútbol 7 - Césped Sintético FIFA",
            category=CategoryType.CANCHA,
            description="Iluminación LED profesional, vestuarios y balones incluidos.",
            capacity=16,
            price_per_hour=45.0,
            includes_catering=False,
        ),
        Facility(
            name="Cancha Pádel Panorámica #1",
            category=CategoryType.CANCHA,
            description="Cristal templado de 12mm, superficie oficial World Padel Tour.",
            capacity=4,
            price_per_hour=25.0,
            includes_catering=False,
        ),
        Facility(
            name="Pack Cumpleaños Deportivo (Cancha + Quincho)",
            category=CategoryType.CUMPLEANOS,
            description="2h de cancha privada + 2h de quincho con parrilla, sonido y decoración temática.",
            capacity=35,
            price_per_hour=85.0,
            includes_catering=True,
        ),
        Facility(
            name="Fiesta Infantil 'Mini Campeones'",
            category=CategoryType.FIESTA_INFANTIL,
            description="Inflables, animadores deportivos, menú infantil y zona segura climatizada.",
            capacity=50,
            price_per_hour=110.0,
            includes_catering=True,
        ),
        Facility(
            name="Salón Arena VIP & Torneos Corporativos",
            category=CategoryType.EVENTO,
            description="Ideal para torneos empresariales, entregas de premios, pantalla gigante y catering.",
            capacity=150,
            price_per_hour=180.0,
            includes_catering=True,
        ),
    ]

    db.add_all(default_facilities)
    await db.commit()
    logger.info("Catálogo inicial del complejo deportivo cargado exitosamente.")


async def create_reservation(
    db: AsyncSession, payload: ReservationCreate
) -> Reservation:
    """Crea una reserva validando capacidad y disponibilidad horaria."""
    facility = await db.get(Facility, payload.facility_id)
    if not facility:
        raise FacilityNotFoundError(f"La instalación ID {payload.facility_id} no existe.")

    if payload.guests_count > facility.capacity:
        raise ValueError(
            f"El espacio '{facility.name}' admite un máximo de {facility.capacity} personas."
        )

    conflict_query = select(Reservation).where(
        and_(
            Reservation.facility_id == payload.facility_id,
            Reservation.status != ReservationStatus.CANCELADA,
            Reservation.start_time < payload.end_time,
            Reservation.end_time > payload.start_time,
        )
    )
    existing = await db.execute(conflict_query)
    if existing.scalar_one_or_none() is not None:
        raise BookingConflictError(
            "El horario seleccionado ya se encuentra reservado para este espacio."
        )

    duration_hours = (payload.end_time - payload.start_time).total_seconds() / 3600
    total_price = round(duration_hours * facility.price_per_hour, 2)

    new_reservation = Reservation(
        facility_id=payload.facility_id,
        customer_name=payload.customer_name,
        customer_email=payload.customer_email,
        customer_phone=payload.customer_phone,
        start_time=payload.start_time,
        end_time=payload.end_time,
        guests_count=payload.guests_count,
        special_notes=payload.special_notes,
        total_price=total_price,
        status=ReservationStatus.CONFIRMADA,
    )

    db.add(new_reservation)
    await db.commit()

    stmt = (
        select(Reservation)
        .options(selectinload(Reservation.facility))
        .where(Reservation.id == new_reservation.id)
    )
    result = await db.execute(stmt)
    return result.scalar_one()


async def get_reservations_filtered(
    db: AsyncSession, target_date: Optional[date] = None
) -> List[Reservation]:
    """Lista las reservas confirmadas o canceladas, filtrando opcionalmente por día."""
    stmt = select(Reservation).options(selectinload(Reservation.facility))
    if target_date:
        day_start = datetime.combine(target_date, time.min)
        day_end = datetime.combine(target_date, time.max)
        stmt = stmt.where(
            and_(
                Reservation.start_time >= day_start,
                Reservation.start_time <= day_end,
            )
        )
    stmt = stmt.order_by(Reservation.start_time.asc()).limit(50)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def cancel_reservation(db: AsyncSession, reservation_id: int) -> Reservation:
    """Marca una reserva como CANCELADA para liberar su franja horaria."""
    stmt = (
        select(Reservation)
        .options(selectinload(Reservation.facility))
        .where(Reservation.id == reservation_id)
    )
    result = await db.execute(stmt)
    reservation = result.scalar_one_or_none()

    if not reservation:
        raise FacilityNotFoundError(f"La reserva #{reservation_id} no existe.")

    reservation.status = ReservationStatus.CANCELADA
    await db.commit()
    await db.refresh(reservation)
    return reservation