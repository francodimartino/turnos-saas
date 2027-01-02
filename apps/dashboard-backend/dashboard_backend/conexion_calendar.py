"""Dominio de la conexión del Google Calendar de cada profesional (ARCHITECTURE.md §7.1, §2.11.5, §3.2): sin FastAPI.

Cada profesional conecta su propio calendario por OAuth2 y el sync es unidireccional (lo hace `platform_calendar`).

La conexión es por negocio: quien trabaja en dos conecta su calendario en cada uno. Desconectar (o borrar al
profesional) no habla con Google: en la misma transacción que borra la conexión deja la revocación en la cola de retiros
(`desconectar_calendar_en_cola`), así un reinicio del proceso no la pierde. La termina el enviador, y la base decide al
ejecutarla si el permiso lo sigue usando otra conexión (`retiro_calendar_permiso_en_uso`).

Permiso: el profesional vinculado (`professionals.tenant_user_id` = el usuario de la sesión) ve y desconecta SU
calendario sin permisos extra; para CONECTARLO necesita `view_bookings`, porque los eventos muestran sus turnos (el
owner lo tiene siempre). Para el de cualquier otro profesional del tenant: ver su estado y desconectarlo pide
`manage_staff`, pero CONECTARLO (o reemplazar su conexión) pide owner vivo: con `manage_staff` alguien podría apuntar
los turnos de otra persona (con el nombre de sus clientes) a su propia cuenta de Google. `autorizar` devuelve `None`
si el profesional no existe en el tenant y deja subir `ErrorAuth` si existe pero la sesión no puede.

Flujo del callback, sin conexión del pool tomada durante la espera a Google:
  1. transacción corta de validación (`validar`): sesión viva, `state` firmado, permisos y nonce de un solo uso;
  2. canje del `code` (red);
  3. guardado del refresh token en otra transacción corta (lo hace `completar_autorizacion` a través de la conexión
     corta que entrega `abrir_conexion`).

El `state` va atado al tenant, al profesional y al usuario de la sesión que inició la conexión: se rechaza como
`state_invalido`, sin llamar a Google, si no coinciden, si venció o si fue alterado. El nonce se consume en la base
(`consume_oauth_state_nonce`) después de revisar permisos y antes de canjear el código: un replay devuelve
`state_invalido` y nunca gasta un `code`. Ni el `code`, ni el `state`, ni los tokens van a logs.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone  # noqa: UP017 (el entorno local puede ser 3.10)
from typing import Any, cast

from platform_auth import (
    ErrorAuth,
    IdentidadDashboard,
    NoEsOwner,
    Permiso,
    Prohibido,
    verificar_owner_vivo,
    verificar_permiso,
)
from platform_calendar import (
    ErrorApiCalendar,
    ErrorCalendar,
    ErrorConfiguracionCalendar,
    ErrorEstadoOAuth,
    ErrorOAuth,
    ErrorRedCalendar,
)
from platform_secrets import AccesoSecretoDenegado, ErrorSecretos

_log = logging.getLogger("dashboard_backend.calendar")

PERMISO_GESTION = Permiso.GESTIONAR_PERSONAL


class SoloOwnerOProfesional(Prohibido):
    """403: el calendario de un profesional lo conecta el owner o el propio profesional, no cualquier gestor."""

    codigo = "sin_permiso_calendar"
    mensaje = "Solo el owner o el propio profesional pueden conectar ese calendario."


# Una sola consulta: ¿existe en este tenant?, ¿está activo?, ¿es el profesional vinculado a la sesión?
SQL_PROFESIONAL = """
select p.id, p.is_active, coalesce(u.auth_user_id = $3, false) as es_el_propio
from public.professionals p
left join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
where p.tenant_id = $1 and p.id = $2
"""
# `dashboard_service` lee de `tenant_integrations` solo columnas sin secretos.
TIPO_INTEGRACION = "google_calendar"

SQL_INTEGRACION = """
select created_at from public.tenant_integrations
where tenant_id = $1 and integration_type = 'google_calendar' and professional_id = $2
"""

# El último retiro automático (ver `enviador_app/retiro_calendario.py`): cómo terminó, sin secretos ni ids de eventos.
SQL_RETIRO = """
select estado, eventos_sin_borrar, creado_at, cerrado_at from public.calendar_retiros
where tenant_id = $1 and professional_id = $2 and not sin_eventos
order by creado_at desc
limit 1
"""

# Borra la conexión y deja su revocación en la cola, en una sola sentencia; devuelve el id de la integración o nulo.
SQL_DESCONECTAR_EN_COLA = "select public.desconectar_calendar_en_cola($1)"

# Nonce de un solo uso del `state`: true la primera vez; false si ya se consumió o venció (ver la migración).
SQL_CONSUMIR_NONCE = "select public.consume_oauth_state_nonce($1, $2)"


async def autorizar(conn: Any, sesion: Any, professional_id: uuid.UUID, *, para_conectar: bool = False) -> Any | None:
    """La fila del profesional si existe en el tenant y la sesión puede gestionarlo; `None` si no existe.

    Levanta `ErrorAuth` (403) si existe pero no es el vinculado ni tiene `manage_staff`. Con `para_conectar` exige
    además ser un owner vivo o el propio profesional con `view_bookings`: `manage_staff` no alcanza
    (`SoloOwnerOProfesional`).
    """
    fila = await conn.fetchrow(SQL_PROFESIONAL, sesion.tenant_id, professional_id, sesion.user_id)
    if fila is None:
        return None
    if fila["es_el_propio"] is not True:
        if para_conectar:
            try:
                await verificar_owner_vivo(conn, sesion)
            except NoEsOwner:
                raise SoloOwnerOProfesional() from None
        else:
            await verificar_permiso(conn, sesion, PERMISO_GESTION)
    elif para_conectar:
        await verificar_permiso(conn, sesion, Permiso.VER_TURNOS)
    return fila


async def puede_conectar(conn: Any, sesion: Any, fila: Any) -> bool:
    """¿Esta sesión puede conectar el calendario del profesional de `fila` (ya autorizada para verlo)?"""
    try:
        if fila["es_el_propio"] is True:
            await verificar_permiso(conn, sesion, Permiso.VER_TURNOS)
        else:
            await verificar_owner_vivo(conn, sesion)
    except ErrorAuth:
        return False
    return True


async def leer_integracion(conn: Any, sesion: Any, professional_id: uuid.UUID) -> Any:
    """La fila (sin secretos) de la integración del profesional, o `None` si no está conectado."""
    return await conn.fetchrow(SQL_INTEGRACION, sesion.tenant_id, professional_id)


async def leer_retiro(conn: Any, sesion: Any, professional_id: uuid.UUID) -> dict[str, Any] | None:
    """El último retiro del Calendar del profesional, o `None` si nunca hubo uno."""
    fila = await conn.fetchrow(SQL_RETIRO, sesion.tenant_id, professional_id)
    if fila is None:
        return None
    return {
        "estado": fila["estado"],
        "eventos_sin_borrar": fila["eventos_sin_borrar"],
        "desde": fila["creado_at"],
        "cerrado": fila["cerrado_at"],
    }


async def validar(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    identidad: IdentidadDashboard,
    servicio: Any,
    code: str,
    state: str,
    error: str,
) -> tuple[str | None, uuid.UUID | None]:
    """Transacción corta previa al canje: sesión viva, `state`, permisos y nonce de un solo uso.

    Devuelve `(resultado, profesional)`: `resultado` es `None` si se puede canjear el `code`. El nonce se consume
    acá, atómico con los permisos y confirmado antes de llamar a Google.
    """
    async with abrir_sesion(identidad) as tx:
        try:
            estado = servicio.verificar_state(state)
        except ErrorEstadoOAuth:
            return "state_invalido", None
        if estado.tenant_id != tx.sesion.tenant_id or estado.user_id != tx.sesion.user_id:
            return "state_invalido", None
        profesional = estado.professional_id
        if error or not code:
            return "cancelado", profesional
        try:
            fila = await autorizar(tx.conn, tx.sesion, profesional, para_conectar=True)
        except ErrorAuth:
            return "sin_permiso", profesional
        if fila is None or fila["is_active"] is not True:
            return "profesional_invalido", profesional
        vigente = await tx.conn.fetchval(
            SQL_CONSUMIR_NONCE,
            estado.nonce,
            datetime.fromtimestamp(estado.expira, tz=timezone.utc),  # noqa: UP017
        )
        if vigente is not True:
            return "state_invalido", None  # ya usado (replay) o vencido
        return None, profesional


async def completar(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    abrir_conexion: Callable[[], Any],
    fabrica: Callable[..., Any],
    identidad: IdentidadDashboard,
    code: str,
    state: str,
    error: str,
) -> tuple[str, uuid.UUID | None]:
    """Resultado del callback y el profesional del `state` (si el `state` era válido).

    `ErrorConfiguracionCalendar` (Calendar sin configurar) sube al router. `abrir_conexion` entrega una conexión que
    toma el pool solo durante cada consulta.
    """
    async with fabrica(abrir_conexion()) as servicio:
        resultado, profesional = await validar(abrir_sesion, identidad, servicio, code, state, error)
        if resultado is not None:
            return resultado, profesional
        try:
            # `validar` ya resolvió y validó en vivo el negocio del pedido (y que el `state` sea de ese negocio).
            tenant_id = cast(uuid.UUID, identidad.negocio_activo)
            await servicio.completar_autorizacion(code, state, tenant_id, identidad.user_id)
        except ErrorEstadoOAuth:
            return "state_invalido", None
        except ErrorConfiguracionCalendar:
            raise
        except ErrorOAuth:
            # Google no aceptó el canje: código vencido o ya usado, `code_verifier` o `redirect_uri` que no coinciden,
            # respuesta ilegible.
            return "google_rechazo", profesional
        except (ErrorRedCalendar, ErrorApiCalendar, ErrorCalendar):
            return "google_no_disponible", profesional
        except AccesoSecretoDenegado:
            # La base rechazó el guardado (p. ej. el profesional se desactivó justo ahora).
            return "profesional_invalido", profesional
        except ErrorSecretos:
            return "no_guardado", profesional
        return "ok", profesional


async def resolver(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    abrir_conexion: Callable[[], Any],
    fabrica: Callable[..., Any],
    identidad: IdentidadDashboard,
    code: str,
    state: str,
    error: str,
) -> tuple[str, uuid.UUID | None]:
    """`completar` más el log del resultado (solo el resultado y el id del profesional)."""
    resultado, profesional = await completar(abrir_sesion, abrir_conexion, fabrica, identidad, code, state, error)
    _log.info(
        "calendar_callback",
        extra={"resultado": resultado, "profesional_id": None if profesional is None else str(profesional)},
    )
    return resultado, profesional


async def configurado(fabrica: Callable[..., Any], abrir_conexion: Callable[[], Any]) -> bool:
    """¿Están las variables de Google? Abre y cierra el servicio sin tocar la base ni la red."""
    try:
        async with fabrica(abrir_conexion()):
            return True
    except ErrorConfiguracionCalendar:
        return False


async def retirar(conn: Any, fabrica: Callable[..., Any], professional_id: uuid.UUID) -> bool:
    """Dentro de la transacción: borra la conexión y deja la revocación del permiso en la cola. No llama a Google.

    Devuelve si había conexión. La base toma el lock por profesional, así dos desconexiones (o una desconexión y un
    borrado) simultáneas no anotan dos veces; y si el resto de la transacción falla, la anotación se deshace con ella.
    """
    integracion = await conn.fetchval(SQL_DESCONECTAR_EN_COLA, professional_id)
    if integracion is None:
        return False
    # El token de acceso que este proceso tenga en memoria sigue vigente hasta una hora: se olvida.
    try:
        async with fabrica(conn) as servicio:
            servicio.descartar_token(integracion)
    except Exception as error:  # noqa: BLE001 - sin Calendar configurado o roto no hay caché que olvidar
        _log.warning("calendar_revocacion", extra={"resultado": "token_sin_olvidar", "motivo": type(error).__name__})
    return True
