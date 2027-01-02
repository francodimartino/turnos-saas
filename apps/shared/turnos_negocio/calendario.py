"""Textos de turnos para el calendario externo (ARCHITECTURE.md §4.3, §7.1).

`platform_calendar` es de plataforma y no sabe de turnos: recibe un `EventoCalendario` ya armado y, para anonimizar,
un `TextoNeutro`. Lo propio de turnos (qué dice el título, qué lleva la descripción, cómo se muestra un cliente que
pidió borrar sus datos) vive acá, para que el dashboard, el bot y la purga escriban lo mismo.
"""

import hashlib
import re
import uuid
from datetime import datetime

from platform_calendar import EventoCalendario, TextoNeutro

CLIENTE_ANONIMIZADO = "(cliente anonimizado)"
CLIENTE_SIN_NOMBRE = "Cliente"

# Con lo que se reescribe un evento cuando se borran los datos del cliente o se purga el tenant.
TEXTO_EVENTO_ANONIMIZADO = TextoNeutro("Turno (cliente anonimizado)", "Datos del cliente eliminados.")


# Lo que Google acepta como id de un evento que se crea con id propio: de 5 a 1024 caracteres entre `a-v` y `0-9`.
_ID_DE_EVENTO_VALIDO = re.compile(r"[0-9a-v]{5,1024}")


def id_evento_de_turno(turno_id: uuid.UUID, evento_anterior: str | None = None) -> str:
    """El id con el que se crea el evento de un turno, el mismo cada vez que se pide: así crearlo dos veces (la primera
    murió antes de guardar el resultado, o dos procesos a la vez) deja un solo evento.

    Sin `evento_anterior` es el id del turno sin guiones. Si el evento que había se borró a mano, Google no deja reusar
    su id: `evento_anterior` (el id borrado) da otro distinto y estable, y otra pérdida a mano da otro más.
    """
    if not evento_anterior:
        return turno_id.hex
    return hashlib.sha256(f"{turno_id.hex}:{evento_anterior}".encode()).hexdigest()[:32]


def id_para_crear(turno_id: uuid.UUID, id_de_traspaso: str | None = None) -> str:
    """El id con el que se crea el evento de un turno: el que quedó en su `calendar_id_traspaso` o, si no tiene, el del
    turno. Lo pone la base en un traspaso y en cualquier retiro de la conexión que saca sus eventos (baja, pérdida del
    permiso, cambio de la cuenta del perfil o de la cuenta de Google). Lo usan todos los que crean, así nadie puede
    dejar un evento con otro id."""
    return id_de_traspaso or id_evento_de_turno(turno_id)


def es_id_de_evento_valido(texto: str) -> bool:
    """El texto cumple lo que Google acepta como id de un evento nuevo."""
    return _ID_DE_EVENTO_VALIDO.fullmatch(texto) is not None


def evento_de_turno(
    *,
    servicio: str,
    cliente_nombre: str | None,
    cliente_anonimizado: bool,
    inicio: datetime,
    fin: datetime,
    id_externo: str | None = None,
    id_a_crear: str | None = None,
) -> EventoCalendario:
    """Evento de calendario de un turno: servicio y nombre del cliente, nunca su teléfono.

    Un cliente anonimizado no tiene datos: el evento no los inventa. Sin nombre se muestra `Cliente`.
    """
    cliente = CLIENTE_ANONIMIZADO if cliente_anonimizado else (cliente_nombre or CLIENTE_SIN_NOMBRE)
    return EventoCalendario(
        titulo=f"{servicio} — {cliente}",
        descripcion=f"Servicio: {servicio}\nCliente: {cliente}",
        inicio=inicio,
        fin=fin,
        id_externo=id_externo,
        id_a_crear=id_a_crear,
    )
