"""Esquemas Pydantic v2 para validación de entradas y serialización de respuestas."""

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.config import settings
from app.models import CategoryType, ReservationStatus


class FacilityOut(BaseModel):
    """Esquema de salida para mostrar instalaciones disponibles."""

    id: int
    name: str
    category: CategoryType
    description: str
    capacity: int
    price_per_hour: float
    includes_catering: bool

    model_config = {"from_attributes": True}


class ReservationCreate(BaseModel):
    """Esquema de entrada para crear una nueva reserva."""

    facility_id: int = Field(..., gt=0, description="ID de la cancha o salón")
    customer_name: str = Field(..., min_length=3, max_length=100)
    customer_email: EmailStr
    customer_phone: str = Field(..., min_length=7, max_length=30)
    start_time: datetime
    end_time: datetime
    guests_count: int = Field(default=10, ge=1, le=500)
    special_notes: str | None = Field(default=None, max_length=500)

    @field_validator("customer_name", "customer_phone", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        """Elimina espacios innecesarios al inicio y final de textos obligatorios."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("special_notes", mode="before")
    @classmethod
    def normalize_optional_notes(cls, value: object) -> object:
        """Limpia notas opcionales y convierte cadenas vacías en None."""
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def validate_time_range(self) -> "ReservationCreate":
        """Normaliza fechas y valida que el rango horario sea coherente y futuro."""
        if self.start_time.tzinfo is not None:
            self.start_time = self.start_time.replace(tzinfo=None)
        if self.end_time.tzinfo is not None:
            self.end_time = self.end_time.replace(tzinfo=None)

        if self.start_time < settings.current_local_datetime():
            raise ValueError("No se pueden registrar reservas en fechas u horas pasadas.")

        if self.end_time <= self.start_time:
            raise ValueError("La hora de finalización debe ser posterior a la hora de inicio.")

        duration_hours = (self.end_time - self.start_time).total_seconds() / 3600
        if duration_hours < 1:
            raise ValueError("La reserva mínima debe ser de al menos 1 hora.")
        if duration_hours > 12:
            raise ValueError("La reserva máxima continua es de 12 horas.")
        return self


class ReservationOut(BaseModel):
    """Esquema de salida con los detalles completos de la reserva creada."""

    id: int
    facility_id: int
    customer_name: str
    customer_email: str
    customer_phone: str
    start_time: datetime
    end_time: datetime
    guests_count: int
    special_notes: str | None = None
    total_price: float
    status: ReservationStatus
    facility: FacilityOut
    owner_whatsapp_url: str | None = None

    model_config = {"from_attributes": True}
