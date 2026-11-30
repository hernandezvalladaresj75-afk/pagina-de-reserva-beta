"""Modelos ORM para la gestión de instalaciones y reservas del complejo."""

import enum
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utc_now_naive() -> datetime:
    """Retorna la fecha y hora UTC actual sin tzinfo para compatibilidad ORM."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CategoryType(str, enum.Enum):
    """Categorías principales de servicios del complejo deportivo."""

    CANCHA = "cancha"
    EVENTO = "evento"
    CUMPLEANOS = "cumpleanos"
    FIESTA_INFANTIL = "fiesta_infantil"


class ReservationStatus(str, enum.Enum):
    """Estados posibles de una reserva."""

    PENDIENTE = "pendiente"
    CONFIRMADA = "confirmada"
    CANCELADA = "cancelada"


class Facility(Base):
    """Representa un espacio físico o paquete reservable dentro del complejo."""

    __tablename__ = "facilities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[CategoryType] = mapped_column(Enum(CategoryType), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    price_per_hour: Mapped[float] = mapped_column(Float, nullable=False)
    includes_catering: Mapped[bool] = mapped_column(default=False)

    reservations: Mapped[list["Reservation"]] = relationship(
        "Reservation", back_populates="facility", cascade="all, delete-orphan"
    )


class Reservation(Base):
    """Representa una reserva confirmada o pendiente hecha por un cliente."""

    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facilities.id"), nullable=False
    )
    customer_name: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_email: Mapped[str] = mapped_column(String(120), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(30), nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    guests_count: Mapped[int] = mapped_column(Integer, default=1)
    special_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_price: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[ReservationStatus] = mapped_column(
        Enum(ReservationStatus), default=ReservationStatus.CONFIRMADA
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now_naive)

    facility: Mapped["Facility"] = relationship("Facility", back_populates="reservations")
