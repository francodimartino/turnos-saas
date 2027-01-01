"""Modelos de respuesta de `/clientes` (ARCHITECTURE.md §7.1): lo que sale por HTTP, sin FastAPI.

Siguen la convención de `respuestas_turnos`: `<Entidad>Out` y `Lista<Entidades>Out`, todos los campos obligatorios.
`tenant_id` no se declara: nunca sale.
"""

from datetime import date
from typing import Any

from pydantic import BaseModel

from dashboard_backend.respuestas_comunes import FechaHora


class CanalClienteOut(BaseModel):
    """Un canal de la ficha: solo el tipo y si está verificado, nunca el identificador del chat."""

    canal: str
    verificado: bool


class ClienteBaseOut(BaseModel):
    """Los datos de la ficha que salen en todas las respuestas de clientes."""

    id: str
    channel: str | None
    phone: str | None
    name: str | None
    email: str | None
    canales: list[CanalClienteOut]
    deleted_at: FechaHora | None
    created_at: FechaHora | None
    sin_cliente_identificable: bool


class VisitasDeFilaOut(BaseModel):
    """Lo de visitas que lleva cada fila del listado; las reglas están en `turnos_dominio.visitas`."""

    # Fecha en la zona horaria del negocio.
    ultima_visita: date | None
    # El primer turno en pie (confirmado, o pendiente sin vencer) por empezar o en curso.
    proximo_turno: FechaHora | None
    para_recuperar: bool


class ClienteListadoOut(VisitasDeFilaOut, ClienteBaseOut):
    """Un cliente en `GET /clientes`: la consulta compartida del listado no trae `extra_data`."""


class ClienteOut(ClienteBaseOut):
    """La ficha que devuelven el alta, la edición y la unión."""

    # Datos personales que el negocio define por tenant (§2.11): su forma no se puede fijar de antemano, por eso `Any`.
    extra_data: dict[str, Any] | None
    # Notas internas del negocio: nunca salen en la web de reservas ni en el bot.
    notas: str | None
    # Tiene teléfono y nadie lo comprobó (se escribió en la web): el bot no reconoce a la persona por él.
    telefono_sin_comprobar: bool


class ClienteFichaOut(VisitasDeFilaOut, ClienteOut):
    """`GET /clientes/{id}`: la ficha con sus visitas."""

    visitas: int
    # Mediana de los días entre visitas; null con menos de tres.
    intervalo_dias: int | None


class ListaClientesOut(BaseModel):
    clientes: list[ClienteListadoOut]
    limite: int
    offset: int


class UnionClientesOut(BaseModel):
    """Resultado de unir dos fichas: la que quedó y cuánto pasó a ella desde la absorbida."""

    cliente: ClienteOut
    absorbida_id: str
    turnos: int
    packs: int
    canales: int
    avisos: int
    registros_envio: int


class UnionAnticipadaOut(BaseModel):
    """Lo que pasaría al unir dos fichas, antes de unirlas."""

    # El único email con el que se va a poder entrar desde la web; null si no hay ninguno o si no se pueden unir.
    email: str | None
    en_conflicto: bool


class CalendarioLimpiezaOut(BaseModel):
    """Resultado de limpiar Google Calendar tras anonimizar; `eventos` y `no_limpiados` son null si la etapa falló."""

    estado: str
    eventos: int | None
    no_limpiados: int | None


class AnonimizacionOut(BaseModel):
    id: str
    sin_cliente_identificable: bool
    calendario: CalendarioLimpiezaOut
