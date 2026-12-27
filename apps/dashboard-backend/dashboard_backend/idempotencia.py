"""Idempotencia de las altas del panel: la cabecera `Idempotency-Key` (ARCHITECTURE.md §7.1).

Un doble clic o un reintento tras un corte de red no tiene que crear dos veces lo mismo. Quien llama genera un UUID por
intento y lo manda en `Idempotency-Key`; si el alta ya se hizo con esa clave y el mismo pedido, el servidor devuelve la
misma respuesta (con `Idempotent-Replayed: true`) sin repetir nada. Es el mismo esquema que las reservas de la web
pública, con la clave atada al negocio y a la persona (usuario de Auth) que la usa.

  - Sin la cabecera todo funciona como siempre. Con una clave que no es un UUID: 422 `clave_idempotencia_invalida`.
  - La misma clave con otro pedido o en otra operación: 409 `clave_reutilizada` (nunca se devuelve la respuesta ajena).
  - Una misma clave mientras el primer pedido sigue en curso: 409 `pedido_en_curso`, reintentable.

Dos formas de usarla, con la misma tabla (`claves_idempotencia_panel`):

  - En la transacción del alta (`ejecutar`, o `reclamar` y `guardar` por separado): la clave, el alta y la respuesta
    guardada nacen juntos o no nace nada. Si dos pedidos con la misma clave llegan a la vez, el segundo espera en la
    base a que el primero cierre su transacción y recibe su respuesta; si el primero falla, el segundo hace el alta.
  - En transacciones cortas propias (`reclamar_aparte`, `guardar_aparte`, `liberar_aparte`), para lo que tiene un paso
    externo que no cabe en una transacción (la invitación espera a la Auth Admin API): la clave queda tomada con el
    pedido en curso; al terminar se guarda la respuesta y, si el alta falla, se libera para que el reintento vuelva
    a intentarlo. Un pedido que quedó en curso y no terminó (el servicio cayó a la mitad) se retoma pasados
    `ESPERA_EN_CURSO_SEGUNDOS`.

Retención: la base conserva la clave y la respuesta `VENTANA_HORAS` horas; cada alta con clave borra las vencidas de su
negocio y la purga del negocio las borra todas. La huella del pedido es un SHA-256 salado con la propia clave: no
permite volver a los datos.
"""

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Header
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter
from turnos_http import error_http

_log = logging.getLogger("dashboard_backend.idempotencia")

CABECERA = "Idempotency-Key"
CABECERA_REPETIDA = "Idempotent-Replayed"
VENTANA_HORAS = 24
ESPERA_EN_CURSO_SEGUNDOS = 120

# UUID en texto (8-4-4-4-12 hexadecimales). `[0-9a-fA-F]` y no `\d`: el motor de expresiones acepta otros dígitos.
_PATRON_CLAVE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

OPERACION_PACK = "pack"
OPERACION_TURNO = "turno"
OPERACION_SERVICIO = "servicio"
OPERACION_PROFESIONAL = "profesional"
OPERACION_CLIENTE = "cliente"
OPERACION_INVITACION = "invitacion"

# Los tiempos del SQL (24 horas, 120 segundos) son `VENTANA_HORAS` y `ESPERA_EN_CURSO_SEGUNDOS`: un test las compara.
SQL_PODAR = """
delete from public.claves_idempotencia_panel
 where tenant_id = $1 and created_at < now() - interval '24 hours'
"""
SQL_RECLAMAR = """
insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella, toma)
values ($1, $2, $3, $4, $5, $6)
on conflict (tenant_id, auth_user_id, clave) do nothing
returning clave
"""
SQL_LEER = """
select operacion, huella, estado_http, respuesta, extract(epoch from (now() - created_at))::float8 as segundos
  from public.claves_idempotencia_panel
 where tenant_id = $1 and auth_user_id = $2 and clave = $3
"""
SQL_GUARDAR = """
update public.claves_idempotencia_panel set estado_http = $4, respuesta = $5::jsonb
 where tenant_id = $1 and auth_user_id = $2 and clave = $3 and toma = $6
"""
SQL_LIBERAR = """
delete from public.claves_idempotencia_panel
 where tenant_id = $1 and auth_user_id = $2 and clave = $3 and toma = $4 and respuesta is null
"""
SQL_RETOMAR = """
update public.claves_idempotencia_panel set created_at = now(), toma = $4
 where tenant_id = $1 and auth_user_id = $2 and clave = $3 and respuesta is null
   and created_at < now() - make_interval(secs => 120)
returning clave
"""


@dataclass(frozen=True)
class RespuestaGuardada:
    """La respuesta de un alta ya hecha: su estado HTTP y su cuerpo JSON."""

    estado_http: int
    cuerpo: Any


def clave_de_la_cabecera(idempotency_key: Annotated[str | None, Header()] = None) -> str | None:
    """La clave de la cabecera en minúsculas, o `None` si no se mandó. Tiene que ser un UUID: 422 si no lo es."""
    if idempotency_key is None:
        return None
    if not _PATRON_CLAVE.fullmatch(idempotency_key):
        raise error_http(
            422, "clave_idempotencia_invalida", "La clave de idempotencia no es válida: tiene que ser un UUID."
        )
    return idempotency_key.lower()


ClaveIdempotencia = Annotated[str | None, Depends(clave_de_la_cabecera)]


def huella_del_pedido(clave: str, operacion: str, pedido: Any) -> str:
    """Identifica el contenido de un pedido: SHA-256 de la clave, la operación y el pedido en JSON canónico."""
    cuerpo = json.dumps(pedido, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str)
    return hashlib.sha256("\x00".join((clave, operacion, cuerpo)).encode()).hexdigest()


def serializar(modelo: Any, resultado: Any) -> Any:
    """El resultado de un alta como JSON, igual que lo serializa la respuesta con `modelo` como `response_model`."""
    adaptador = TypeAdapter(modelo)
    return adaptador.dump_python(adaptador.validate_python(resultado, from_attributes=True), mode="json", by_alias=True)


def respuesta_repetida(previa: RespuestaGuardada) -> JSONResponse:
    return JSONResponse(status_code=previa.estado_http, content=previa.cuerpo, headers={CABECERA_REPETIDA: "true"})


def _clave_reutilizada() -> Exception:
    return error_http(
        409,
        "clave_reutilizada",
        "Esa clave ya se usó con otro pedido. Para un pedido distinto, generá una clave nueva.",
    )


def _pedido_en_curso() -> Exception:
    return error_http(
        409,
        "pedido_en_curso",
        "Ese pedido todavía se está procesando. Esperá unos segundos y volvé a intentar con la misma clave.",
        reintentable=True,
    )


def _como_texto(valor: Any) -> Any:
    return json.loads(valor) if isinstance(valor, (str, bytes)) else valor


async def reclamar(
    conn: Any, sesion: Any, clave: str, operacion: str, huella: str, *, retomar: bool = False
) -> RespuestaGuardada | uuid.UUID:
    """Toma la clave en la transacción de `conn`. Nueva: devuelve la `toma` (un token de esta toma, que `guardar` y
    `liberar` exigen: un pedido que otro retomó no pisa ni borra la clave del nuevo) y el alta sigue. Repetida con el
    mismo pedido: su respuesta. Con otro pedido: 409. Sin respuesta todavía: 409 `pedido_en_curso`, salvo con `retomar`
    si lleva más de `ESPERA_EN_CURSO_SEGUNDOS` (se toma de nuevo con otra `toma`)."""
    tenant, usuario = sesion.tenant_id, sesion.user_id
    toma = uuid.uuid4()
    await conn.execute(SQL_PODAR, tenant)
    for _ in range(2):
        if await conn.fetchrow(SQL_RECLAMAR, tenant, usuario, clave, operacion, huella, toma) is not None:
            return toma
        previa = await conn.fetchrow(SQL_LEER, tenant, usuario, clave)
        if previa is None:  # la borró otra transacción entre el insert y la lectura: se vuelve a intentar
            continue
        if previa["operacion"] != operacion or previa["huella"] != huella:
            raise _clave_reutilizada()
        if previa["respuesta"] is None:
            if retomar and await conn.fetchrow(SQL_RETOMAR, tenant, usuario, clave, toma) is not None:
                return toma
            raise _pedido_en_curso()
        return RespuestaGuardada(int(previa["estado_http"]), _como_texto(previa["respuesta"]))
    raise _pedido_en_curso()


async def guardar(conn: Any, sesion: Any, clave: str, toma: uuid.UUID, estado_http: int, cuerpo: Any) -> None:
    """Guarda la respuesta del alta junto a su clave (solo si la clave sigue siendo de esta `toma`)."""
    await conn.execute(
        SQL_GUARDAR, sesion.tenant_id, sesion.user_id, clave, estado_http, json.dumps(cuerpo, default=str), toma
    )


async def ejecutar(
    tx: Any,
    clave: str | None,
    operacion: str,
    pedido: Any,
    accion: Callable[[], Awaitable[Any]],
    *,
    modelo: Any,
    estado_http: int,
) -> Any:
    """Corre `accion` (el alta, en la transacción `tx`) una sola vez por clave. Sin clave, solo la corre."""
    if clave is None:
        return await accion()
    toma = await reclamar(tx.conn, tx.sesion, clave, operacion, huella_del_pedido(clave, operacion, pedido))
    if isinstance(toma, RespuestaGuardada):
        return respuesta_repetida(toma)
    resultado = await accion()
    await guardar(tx.conn, tx.sesion, clave, toma, estado_http, serializar(modelo, resultado))
    return resultado


# --- en transacciones cortas propias (altas con un paso externo) -----------------------------------------------------


async def reclamar_aparte(
    abrir_tx: Callable[[], Any],
    sesion: Any,
    clave: str,
    operacion: str,
    pedido: Any,
    *,
    verificar: Callable[[Any, Any], Awaitable[Any]] | None = None,
) -> RespuestaGuardada | uuid.UUID:
    """Como `reclamar`, en una transacción propia que se confirma enseguida (el pedido queda en curso). `verificar`
    corre antes, en esa misma transacción, y puede rechazar: quien no puede hacer el alta no deja ninguna clave."""
    huella = huella_del_pedido(clave, operacion, pedido)
    async with abrir_tx() as conn:
        if verificar is not None:
            await verificar(conn, sesion)
        return await reclamar(conn, sesion, clave, operacion, huella, retomar=True)


async def guardar_aparte(
    abrir_tx: Callable[[], Any], sesion: Any, clave: str, toma: uuid.UUID, estado_http: int, cuerpo: Any
) -> None:
    """Guarda la respuesta. Si no se puede, el alta ya está hecha: se deja el rastro y se sigue."""
    try:
        async with abrir_tx() as conn:
            await guardar(conn, sesion, clave, toma, estado_http, cuerpo)
    except Exception as error:  # noqa: BLE001 - el alta ya se hizo; no se la oculta por no poder guardar la respuesta
        _log.error("idempotencia_respuesta_sin_guardar", extra={"error_tipo": type(error).__name__})


async def liberar_aparte(abrir_tx: Callable[[], Any], sesion: Any, clave: str, toma: uuid.UUID) -> None:
    """Suelta la clave de un alta que falló, para que el reintento la haga (solo si sigue siendo de esta `toma`). Si no
    se puede, el pedido se retoma solo pasados `ESPERA_EN_CURSO_SEGUNDOS`."""
    try:
        async with abrir_tx() as conn:
            await conn.execute(SQL_LIBERAR, sesion.tenant_id, sesion.user_id, clave, toma)
    except Exception as error:  # noqa: BLE001
        _log.error("idempotencia_clave_sin_liberar", extra={"error_tipo": type(error).__name__})
