"""Módulo de notificaciones al propietario por Email (SMTP) y WhatsApp."""

import asyncio
import logging
import os
import smtplib
from email.message import EmailMessage
from urllib.parse import quote

from app.models import Reservation

logger = logging.getLogger(__name__)

# Datos oficiales del propietario (pueden sobrescribirse con variables de entorno)
OWNER_EMAIL: str = os.getenv("OWNER_EMAIL", "hernandezvalladaresj75@gmail.com")
OWNER_WHATSAPP: str = os.getenv("OWNER_WHATSAPP", "+584127396612")

# Configuración SMTP para envío automático por correo
SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = os.getenv("SMTP_USER", "")
SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")


def _normalize_whatsapp_number(phone: str) -> str:
    """Extrae únicamente los dígitos del número telefónico para enlaces wa.me."""
    return "".join(ch for ch in phone if ch.isdigit())


def format_reservation_summary(reservation: Reservation) -> str:
    """Construye el mensaje estructurado con los datos de la reserva y del cliente."""
    start_str = reservation.start_time.strftime("%d/%m/%Y %H:%M")
    end_str = reservation.end_time.strftime("%H:%M")
    notes = reservation.special_notes or "Ninguna"

    return (
        f"🏟️ NUEVA RESERVA #{reservation.id} - ARENASPORT\n"
        f"----------------------------------------\n"
        f"📌 Espacio: {reservation.facility.name}\n"
        f"🏷️ Categoría: {reservation.facility.category.value.upper()}\n"
        f"👤 Cliente: {reservation.customer_name}\n"
        f"📞 Teléfono cliente: {reservation.customer_phone}\n"
        f"📧 Email cliente: {reservation.customer_email}\n"
        f"🗓️ Horario: {start_str} a {end_str}\n"
        f"👥 Asistentes: {reservation.guests_count} personas\n"
        f"💰 Total estimado: ${reservation.total_price:.2f}\n"
        f"📝 Notas: {notes}\n"
        f"📲 Destino propietario: {OWNER_WHATSAPP}\n"
    )


def build_owner_whatsapp_link(reservation: Reservation) -> str:
    """Genera un enlace directo de WhatsApp hacia el número del propietario."""
    clean_phone = _normalize_whatsapp_number(OWNER_WHATSAPP)
    message = format_reservation_summary(reservation)
    encoded_text = quote(message)
    return f"https://wa.me/{clean_phone}?text={encoded_text}"


def _send_smtp_sync(subject: str, body: str, recipient: str) -> None:
    """Envía un correo electrónico usando SMTP con STARTTLS."""
    if not SMTP_USER or not SMTP_PASSWORD:
        logger.warning(
            "SMTP no configurado (faltan SMTP_USER / SMTP_PASSWORD). "
            "Simulando envío de correo a %s:\n%s",
            recipient,
            body,
        )
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = recipient
    msg.set_content(body)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)

    logger.info("Correo de notificación enviado exitosamente a %s", recipient)


async def notify_owner_new_booking(reservation: Reservation) -> None:
    """Ejecuta la notificación al propietario en segundo plano sin bloquear la reserva."""
    summary = format_reservation_summary(reservation)
    subject = f"Nueva Reserva #{reservation.id} - {reservation.facility.name}"
    wa_link = build_owner_whatsapp_link(reservation)

    logger.info("Enlace de WhatsApp para %s: %s", OWNER_WHATSAPP, wa_link)

    try:
        await asyncio.to_thread(_send_smtp_sync, subject, summary, OWNER_EMAIL)
    except Exception as exc:
        logger.error(
            "Error al enviar notificación por correo a %s: %s",
            OWNER_EMAIL,
            exc,
        )