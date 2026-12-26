"""Lo que usan dos o más flujos del bot: texto del cliente, ids de botones, paginación y la acción de Calendar.

- `normalizar`: minúsculas, sin acentos y con los espacios colapsados, para comparar lo que escribe el cliente.
- `PALABRAS_CANCELAR` y `pide_cancelar_o_reprogramar`: la única lista de palabras que piden cancelar o reprogramar.
  La usan la reserva (descarta la reserva en curso), los cambios (descartan el movimiento en curso) y las consultas
  (llevan a "Mis turnos").
- `a_uuid`: el id de un botón, o `None` si no es un UUID.
- `HORIZONTE_DIAS` y `HORARIOS_POR_PAGINA`: cuántos días hacia adelante se ofrecen horarios y cuántos por página, en la
  reserva y al mover un turno.
- `horizonte_dias`, `fin_del_horizonte`, `supera_anticipacion_maxima`, `leer_anticipacion_maxima`, `texto_dias` y
  `texto_proximos_dias`: cómo el bot aplica la anticipación máxima del negocio. La regla y la lectura son de
  `turnos_dominio.limites` (las mismas de la web): el horizonte que ofrece es el menor entre `HORIZONTE_DIAS` y ese
  límite, y un horario en un día posterior al último reservable se rechaza.
- `accion_de_calendario`: el armado común de la acción posterior al commit que habla con Google Calendar.
"""

import logging
import re
import unicodedata
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, time, timedelta, timezone
from typing import Any

import httpx
from platform_calendar import ErrorCalendar
from platform_notifications import BASE_URL_OFICIAL
from turnos_dominio import limites as lim
from turnos_negocio import ZONA_HORARIA
from turnos_seguridad_http import transporte_seguro_para

from turnos_bot.despachador import AccionPosterior, Recursos

HORIZONTE_DIAS = 14
HORARIOS_POR_PAGINA = 8

PALABRAS_CANCELAR = frozenset(
    {"cancelar", "cancelo", "cancelacion", "reprogramar", "reprogramo", "posponer", "anular", "anulo"}
)


def crear_cliente_http(
    base_url_telegram: str = BASE_URL_OFICIAL, *, timeout: float = 15.0, **opciones_transporte: Any
) -> httpx.AsyncClient:
    """Único lugar donde el bot arma un cliente HTTP: sale por `TransporteSeguro` con los hosts de Telegram y Google.

    La base de la Bot API entra en la lista de hosts; una base `http` de loopback (simulador local) solo se admite
    fuera de producción y en producción lanza `ConfigInvalida` al construir. `opciones_transporte` se pasa tal cual a
    `transporte_seguro_para` (los tests inyectan el transporte interno y el resolvedor de DNS).
    """
    return httpx.AsyncClient(
        timeout=timeout, transport=transporte_seguro_para(base_url_telegram, **opciones_transporte)
    )


def normalizar(texto: str | None) -> str:
    if not texto:
        return ""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    return " ".join(sin_acentos.lower().split())


def pide_cancelar_o_reprogramar(texto: str | None) -> bool:
    """El texto trae alguna palabra de `PALABRAS_CANCELAR` (con o sin `/` delante)."""
    return bool(PALABRAS_CANCELAR & set(re.findall(r"\w+", normalizar(texto))))


def instante_de_boton(valor: str) -> datetime | None:
    """Instante UTC que trae el dato de un botón (segundos desde la época), o `None` si no sirve.

    El dato lo puede forjar cualquiera: se descarta lo que no es un entero y lo que queda en el borde del calendario,
    sin hora local del negocio (los mismos valores en cualquier plataforma, a diferencia de `fromtimestamp`).
    """
    try:
        instante = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=int(valor))  # noqa: UP017
        instante.astimezone(ZONA_HORARIA)
    except (ValueError, OverflowError):
        return None
    return instante


def horizonte_dias(maximo_dias: int) -> int:
    """Días hacia adelante que se ofrecen: el menor entre el horizonte del bot y la anticipación máxima del negocio."""
    return min(HORIZONTE_DIAS, maximo_dias)


def fin_del_horizonte(ahora: datetime, maximo_dias: int) -> datetime:
    """Hasta cuándo se ofrecen horarios: `HORIZONTE_DIAS` desde `ahora` o, si el límite del negocio llega antes, el
    final de su último día reservable (la regla del dominio es por día del calendario del negocio)."""
    ultimo = lim.ultimo_dia_reservable(ahora.astimezone(ZONA_HORARIA).date(), maximo_dias)
    fin_del_ultimo_dia = datetime.combine(ultimo + timedelta(days=1), time.min, tzinfo=ZONA_HORARIA)
    return min(ahora + timedelta(days=HORIZONTE_DIAS), fin_del_ultimo_dia)


def supera_anticipacion_maxima(inicio: datetime, ahora: datetime, maximo_dias: int) -> bool:
    """El horario queda en un día posterior al último que el negocio deja reservar (regla única del dominio)."""
    return lim.supera_anticipacion_maxima(inicio, ahora, maximo_dias)


async def leer_anticipacion_maxima(conn: Any, tenant_id: uuid.UUID) -> int:
    """Anticipación máxima del negocio (`turnos_dominio.limites.anticipacion_maxima_dias`).

    Un negocio inexistente sale como `AnticipacionMaximaNoDisponible("negocio_inexistente")` para que el flujo lo
    explique. Una falla de la base sale como `AnticipacionMaximaNoDisponible("anticipacion_maxima_no_disponible")`
    y el flujo NO la convierte en un texto: la transacción del mensaje puede haber quedado abortada y no podría ni
    guardar la sesión. La deja subir (`falla_de_la_base`) y el webhook responde 503 con `Retry-After`,
    nunca un 500.
    """
    return await lim.anticipacion_maxima_dias(conn, tenant_id)


def falla_de_la_base(error: lim.AnticipacionMaximaNoDisponible) -> bool:
    """La lectura falló por la base (no por un negocio inexistente): el flujo la deja subir hacia el webhook."""
    return error.codigo == lim.CODIGO_ANTICIPACION_NO_DISPONIBLE


def texto_dias(cantidad: int) -> str:
    return "1 día" if cantidad == 1 else f"{cantidad} días"


def texto_proximos_dias(cantidad: int) -> str:
    return "el próximo día" if cantidad == 1 else f"los próximos {cantidad} días"


def a_uuid(valor: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(valor)
    except ValueError:
        return None


def accion_de_calendario(
    sincronizar: Callable[[Recursos, Any], Awaitable[None]], registro: logging.Logger
) -> AccionPosterior:
    """Acción para `ctx.despues_del_commit`: abre el cliente HTTP (si el webhook no trae uno) y corre `sincronizar`.

    Un `ErrorCalendar` no se propaga: el cambio ya está confirmado. Solo se loguea el tipo de error, sin el mensaje
    ni datos del cliente.
    """

    async def accion(recursos: Recursos) -> None:
        propio = recursos.cliente_http is None
        cliente = crear_cliente_http(recursos.base_url_telegram) if propio else recursos.cliente_http
        try:
            await sincronizar(recursos, cliente)
        except ErrorCalendar as error:
            registro.warning("calendar_sync_fallido", extra={"error": type(error).__name__})
        finally:
            if propio:
                await cliente.aclose()

    return accion
