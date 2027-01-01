"""Dominio de la conexión del Google Calendar de cada profesional (ARCHITECTURE.md §7.1, §2.11.5, §3.2): sin FastAPI.

Cada profesional conecta su propio calendario por OAuth2 y el sync es unidireccional (lo hace `platform_calendar`).

La conexión es por negocio: quien trabaja en dos conecta su calendario en cada uno. Pero Google anula al revocar el
permiso entero de esa cuenta de Google, también el token que se use en el otro negocio: por eso no se revoca (se borra
solo el secret) mientras
- la cuenta del panel que hizo la conexión o la vinculada al profesional tengan algún calendario conectado, en
  cualquiera de sus negocios y aunque hoy no pueda entrar a él; o
- otra conexión (o un retiro con eventos por borrar) de cualquier negocio use la misma cuenta de Google, aunque la
  haya hecho otra cuenta del panel. La base contesta solo sí o no, y eso no llega a la respuesta, al log ni a la
  auditoría: un negocio no se entera de que otro usa esa cuenta.
Límite: de una conexión sin cuenta de Google guardada (`config.cuenta_google`) solo se miran las cuentas del panel.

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
from dataclasses import dataclass, field
from datetime import datetime, timezone  # noqa: UP017 (el entorno local puede ser 3.10)
from typing import Any, cast

from platform_audit import registrar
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
from platform_secrets import AccesoSecretoDenegado, ErrorSecretos, Secreto, crear_almacen
from platform_tenancy import actor_tx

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

# El último retiro (ver `enviador_app/retiro_calendario.py`): cómo terminó, sin secretos ni ids de eventos.
SQL_RETIRO = """
select estado, eventos_sin_borrar, creado_at, cerrado_at from public.calendar_retiros
where tenant_id = $1 and professional_id = $2
order by creado_at desc
limit 1
"""

# Las cuentas cuyo permiso puede usar la conexión: quien la hizo y la vinculada al profesional (la RLS acota al negocio
# de la transacción).
SQL_CUENTAS_DE_LA_CONEXION = """
select i.conectada_por as autora, u.auth_user_id as vinculada
from public.tenant_integrations i
join public.professionals p on p.id = i.professional_id and p.tenant_id = i.tenant_id
left join public.tenant_users u on u.id = p.tenant_user_id and u.tenant_id = p.tenant_id
where i.integration_type = 'google_calendar' and i.professional_id = $1
"""
# La cuenta de Google de una conexión del negocio, que el panel no puede leer de `config`, y si en el negocio queda otra
# conexión (o un retiro con eventos por borrar) con esa misma cuenta. El identificador no va a logs ni a respuestas.
SQL_CUENTA_GOOGLE_DE_LA_CONEXION = "select public.calendar_cuenta_google_de($1)"
SQL_CUENTA_GOOGLE_EN_USO = "select public.calendar_cuenta_google_en_uso($1)"
# ¿La cuenta del actor tiene algún calendario conectado? Función definer: mira todas sus fichas, en cualquier estado.
SQL_CUENTA_USA_CALENDAR = "select public.cuenta_tiene_calendar_conectado()"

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


ACCION_REVOCACION_FALLIDA = "google_calendar_revocation_failed"

# Lock de la transacción por profesional: serializa las desconexiones y los borrados del mismo profesional, así la
# integración la retira (y revoca) uno solo y el otro la encuentra ya borrada. No necesita permisos sobre la tabla.
SQL_BLOQUEO_PROFESIONAL = "select pg_advisory_xact_lock(hashtextextended($1, 0))"


@dataclass(frozen=True)
class Retiro:
    """Lo que quedó de una integración retirada: su id (para la caché), su refresh token, leído antes de borrarla, las
    cuentas que hicieron la conexión y está vinculada al profesional (las que haya) y la cuenta de Google, si se
    conocía."""

    integracion: uuid.UUID
    refresh_token: Secreto | None = field(default=None, repr=False)
    cuentas: tuple[uuid.UUID, ...] = ()
    cuenta_google: str | None = field(default=None, repr=False)


def _motivo_de_fallo(error: Exception) -> str:
    """Motivo corto y sin datos del fallo de la revocación (nunca el texto del error: podría traer detalles)."""
    if isinstance(error, ErrorApiCalendar):
        return f"http_{error.status}"
    if isinstance(error, ErrorRedCalendar):
        return "error_red"
    return "error_inesperado"


async def _leer_refresh_token(conn: Any, fabrica: Callable[..., Any], integracion: uuid.UUID) -> Secreto | None:
    """El refresh token de la integración, o `None` si no se puede leer. Nunca levanta.

    La lectura va en un savepoint: si la base la rechaza, la transacción sigue sana y el retiro continúa.
    """
    try:
        async with conn.transaction(), fabrica(conn) as servicio:
            return await servicio.credencial_de_renovacion_de(integracion)
    except ErrorConfiguracionCalendar:
        _log.warning("calendar_revocacion", extra={"resultado": "sin_configurar"})
    except Exception:
        _log.warning("calendar_revocacion", extra={"resultado": "lectura_fallida", "motivo": "error_base"})
    return None


async def retirar(conn: Any, fabrica: Callable[..., Any], professional_id: uuid.UUID) -> tuple[bool, Retiro | None]:
    """Dentro de la transacción: lee el refresh token y borra la integración (y su secret). No llama a Google.

    Devuelve `(había_conexión, retiro)`; sin conexión, `(False, None)`. Toma un lock por profesional, así dos
    desconexiones (o una desconexión y un borrado del profesional) simultáneas no retiran dos veces la misma
    integración: el segundo no encuentra nada. La revocación en Google la hace `revocar_retiro` **después** de
    confirmar la transacción: si el resto de la transacción falla y se deshace, el token no se revocó.
    """
    await conn.fetchval(SQL_BLOQUEO_PROFESIONAL, f"google_calendar:{professional_id}")
    almacen = crear_almacen(conn)
    integracion = await almacen.buscar(TIPO_INTEGRACION, professional_id)
    if integracion is None:
        return False, None
    refresh = await _leer_refresh_token(conn, fabrica, integracion)
    fila = await conn.fetchrow(SQL_CUENTAS_DE_LA_CONEXION, professional_id)
    cuentas = () if fila is None else tuple(c for c in dict.fromkeys((fila["autora"], fila["vinculada"])) if c)
    cuenta_google = await conn.fetchval(SQL_CUENTA_GOOGLE_DE_LA_CONEXION, professional_id)
    habia = await almacen.eliminar_profesional(professional_id)
    return habia, Retiro(integracion, refresh, cuentas, cuenta_google)


async def _auditar_fallo(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    identidad: IdentidadDashboard,
    professional_id: uuid.UUID,
    motivo: str,
) -> None:
    """Deja la falla de la revocación en `audit_log`, en una transacción aparte. Nunca levanta."""
    try:
        async with abrir_sesion(identidad) as tx:
            await registrar(tx.conn, ACCION_REVOCACION_FALLIDA, "professionals", professional_id, {"motivo": motivo})
    except Exception:
        _log.error("calendar_revocacion", extra={"resultado": "auditoria_fallida", "motivo": motivo})


async def _el_permiso_sigue_en_uso(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    identidad: IdentidadDashboard,
    obtener_pool: Callable[[], Any],
    retiro: Retiro,
) -> bool:
    """¿Queda quien use el permiso (ver el encabezado)? Solo un "no" claro a cada pregunta habilita a revocar.

    Se pregunta con la desconexión ya confirmada: de dos a la vez, la segunda en preguntar ya no ve a la primera.
    """
    if retiro.cuenta_google is not None:
        async with abrir_sesion(identidad) as tx:
            if await tx.conn.fetchval(SQL_CUENTA_GOOGLE_EN_USO, retiro.cuenta_google) is not False:
                return True
    for cuenta in retiro.cuentas:
        async with actor_tx(obtener_pool(), cuenta) as conn:
            if await conn.fetchval(SQL_CUENTA_USA_CALENDAR) is not False:
                return True
    return False


async def revocar_retiro(
    abrir_sesion: Callable[[IdentidadDashboard], Any],
    abrir_conexion: Callable[[], Any],
    fabrica: Callable[..., Any],
    identidad: IdentidadDashboard,
    professional_id: uuid.UUID,
    retiro: Retiro | None,
    obtener_pool: Callable[[], Any],
) -> None:
    """Revoca en Google el token de una integración ya retirada y confirmada. Nunca levanta.

    No revoca si el permiso lo sigue usando otro calendario (ver el encabezado). Si no se puede comprobar, tampoco, y
    queda como una revocación fallida. Si Google no responde bien (red, 400, 5xx) no se reintenta: queda en
    el log (solo resultado, motivo e id del profesional) y en la auditoría para revocarlo a mano. Sin Calendar
    configurado no hay con qué hablar con Google.
    """
    if retiro is None:
        return
    try:
        async with fabrica(abrir_conexion()) as servicio:
            # El token de acceso cacheado sigue vigente en memoria hasta una hora: se descarta siempre.
            servicio.descartar_token(retiro.integracion)
            token = retiro.refresh_token
            if token is not None and not await _el_permiso_sigue_en_uso(abrir_sesion, identidad, obtener_pool, retiro):
                await servicio.revocar_credencial(token)
    except ErrorConfiguracionCalendar:
        _log.warning(
            "calendar_revocacion", extra={"resultado": "sin_configurar", "profesional_id": str(professional_id)}
        )
    except Exception as e:
        motivo = _motivo_de_fallo(e)
        _log.warning(
            "calendar_revocacion",
            extra={"resultado": "revocacion_fallida", "motivo": motivo, "profesional_id": str(professional_id)},
        )
        await _auditar_fallo(abrir_sesion, identidad, professional_id, motivo)
