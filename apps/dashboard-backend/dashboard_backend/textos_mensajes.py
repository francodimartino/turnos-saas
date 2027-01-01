"""Los textos de los mensajes de WhatsApp que el negocio manda a mano y su enlace `wa.me` (ARCHITECTURE.md §7.1).

Sin FastAPI ni base. Lo que viene de la base (nombres de la persona, del negocio, del servicio y del profesional) se
limpia antes de entrar al texto (`turnos_negocio.texto`): sin caracteres de control ni de formato y en una sola línea.
Las notas internas de la ficha no llegan acá: ninguna función de este módulo las recibe.

El nombre de la persona lo escribe quien reserva y WhatsApp vuelve clickeable lo que parezca una dirección: si tiene
forma de enlace o de dominio, una arroba, barras o dos puntos, el texto saluda sin nombre. También saluda sin nombre si
el campo trae un teléfono (seis o más cifras en total, aunque haya además un nombre) o si la primera palabra, sin los
signos de sus bordes, es un rótulo suelto ("Cel", "Tel", "Wa", "Nro") o lleva algo que no sea letras, apóstrofos,
guiones o puntos. Los puntos repetidos o que se ven igual cuentan como uno. Es solo para el saludo: la ficha y lo que
muestra el panel no cambian.
"""

from datetime import datetime
from urllib.parse import quote

from turnos_negocio import ZONA_HORARIA
from turnos_negocio.texto import limpio, saludo

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _cuando(inicio: datetime) -> str:
    local = inicio.astimezone(ZONA_HORARIA)
    return f"{_DIAS[local.weekday()]} {local.day}/{local.month} a las {local:%H:%M}"


def recordatorio(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{saludo(nombre)} Te recordamos tu turno en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Confirmalo, cambialo o cancelalo acá: {enlace}"
    )


def cambio(nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str) -> str:
    return (
        f"{saludo(nombre)} Tu turno en {limpio(negocio)} quedó así: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Podés confirmarlo, cambiarlo o cancelarlo acá: {enlace}"
    )


def aviso_hueco(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{saludo(nombre)} Se liberó un lugar en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, {_cuando(inicio)}. Tomalo acá: {enlace}. Es para el primero que lo pida."
    )


def recuperacion(nombre: str | None, negocio: str, enlace: str) -> str:
    return (
        f"{saludo(nombre)} Hace un tiempo que no te vemos en {limpio(negocio)}. "
        f"Cuando quieras, reservá tu turno acá: {enlace}"
    )


def url_de_whatsapp(telefono_e164: str, texto: str) -> str:
    """El enlace que abre el chat de ese teléfono con el texto escrito (no lo manda)."""
    return f"https://wa.me/{telefono_e164.lstrip('+')}?text={quote(texto, safe='')}"
