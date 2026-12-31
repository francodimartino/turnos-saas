"""Los textos de los mensajes de WhatsApp que el negocio manda a mano y su enlace `wa.me` (ARCHITECTURE.md §7.1).

Sin FastAPI ni base. Lo que viene de la base (nombres de la persona, del negocio, del servicio y del profesional) se
limpia antes de entrar al texto: sin caracteres de control ni de formato y en una sola línea. Las notas internas de la
ficha no llegan acá: ninguna función de este módulo las recibe.
"""

import unicodedata
from datetime import datetime
from urllib.parse import quote

from turnos_negocio import ZONA_HORARIA

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def limpio(valor: str | None) -> str:
    """`valor` en una sola línea y sin caracteres de control ni invisibles (cadena vacía si no hay nada)."""
    visibles = "".join(
        " " if c.isspace() else c for c in valor or "" if c.isspace() or not unicodedata.category(c).startswith("C")
    )
    return " ".join(visibles.split())


def _saludo(nombre: str | None) -> str:
    partes = limpio(nombre).split()
    return f"Hola {partes[0]}." if partes else "Hola."


def _cuando(inicio: datetime) -> str:
    local = inicio.astimezone(ZONA_HORARIA)
    return f"{_DIAS[local.weekday()]} {local.day}/{local.month} a las {local:%H:%M}"


def recordatorio(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{_saludo(nombre)} Te recordamos tu turno en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Confirmalo, cambialo o cancelalo acá: {enlace}"
    )


def cambio(nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str) -> str:
    return (
        f"{_saludo(nombre)} Tu turno en {limpio(negocio)} quedó así: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Podés confirmarlo, cambiarlo o cancelarlo acá: {enlace}"
    )


def aviso_hueco(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{_saludo(nombre)} Se liberó un horario en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. El primero que confirme se lo queda: {enlace}"
    )


def recuperacion(nombre: str | None, negocio: str, enlace: str) -> str:
    return (
        f"{_saludo(nombre)} Hace un tiempo que no te vemos en {limpio(negocio)}. "
        f"Cuando quieras, reservá tu turno acá: {enlace}"
    )


def url_de_whatsapp(telefono_e164: str, texto: str) -> str:
    """El enlace que abre el chat de ese teléfono con el texto escrito (no lo manda)."""
    return f"https://wa.me/{telefono_e164.lstrip('+')}?text={quote(texto, safe='')}"
