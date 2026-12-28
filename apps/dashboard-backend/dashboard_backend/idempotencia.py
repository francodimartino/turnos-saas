"""Idempotencia de las altas del panel: la clave de cada intento (ARCHITECTURE.md §7.1). Sin FastAPI.

Un doble clic o un reintento tras un corte de red no tiene que crear dos veces lo mismo. Quien llama genera un UUID por
intento (la cabecera `Idempotency-Key`, que lee `idempotencia_http`); si el alta ya se hizo con esa clave y el mismo
pedido, se devuelve la misma respuesta sin repetir nada. Es el mismo esquema que las reservas de la web pública, con la
clave atada al negocio y a la persona (usuario de Auth) que la usa. Los errores propios son `ErrorIdempotencia`:

  - la misma clave con otro pedido o en otra operación: `ClaveReutilizada` (nunca se devuelve la respuesta ajena);
  - la misma clave mientras el primer pedido sigue en curso: `PedidoEnCurso` (reintentable).

Dos formas de usarla, con la misma tabla (`claves_idempotencia_panel`):

  - En la transacción del alta (`ejecutar`, o `reclamar` y `guardar` por separado): la clave, el alta y la respuesta
    guardada nacen juntos o no nace nada. Si dos pedidos con la misma clave llegan a la vez, el segundo espera en la
    base a que el primero cierre su transacción; si el primero falla, el segundo hace el alta.
  - En transacciones cortas propias (`ejecutar_aparte`), para lo que tiene un paso externo que no cabe en una
    transacción (la invitación espera a la Auth Admin API): la clave queda tomada con el pedido en curso; al terminar se
    guarda la respuesta y, si el alta falla, se libera para que el reintento vuelva a intentarlo. Un pedido que quedó en
    curso y no terminó (el servicio cayó a la mitad) se retoma pasados `ESPERA_EN_CURSO_SEGUNDOS`; cada toma lleva su
    token (`toma`) y solo esa toma puede guardar o soltar la clave.

Respuesta provisional (el turno manual): el turno se crea en la transacción y la etapa posterior al COMMIT (Calendar,
avisos) espera a la red. Con el turno ya creado se guarda una respuesta PROVISIONAL (`ESTADO_PROVISIONAL`) y, al
terminar, se la reemplaza por la completa. Una provisional nunca se devuelve como repetición: mientras es
reciente (el primer pedido sigue trabajando) la repetición es `PedidoEnCurso`, y jamás se crea un segundo turno. Si
pasan `ESPERA_EN_CURSO_SEGUNDOS` sin que se complete (el proceso murió después del COMMIT), quien repite reconstruye
la respuesta real a partir del turno ya creado y de lo que consta en la base (`reconstruir`), la guarda como completa
y la devuelve; si no se puede reconstruir, sigue siendo `PedidoEnCurso`.

Retención: la base conserva la clave y la respuesta `VENTANA_HORAS` horas; cada alta con clave borra las vencidas de su
negocio, la poda global del job de vencimiento las de todos, anonimizar o unir fichas borra las que mencionan a la
persona (`olvidar_personas`) y la purga del negocio las borra todas. La huella del pedido es un HMAC-SHA256 con un
secreto del servidor que la base no ve (`configurar_secreto`): sin ese secreto no permite volver a los datos ni
comprobar una conjetura sobre ellos.
"""

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from pydantic import TypeAdapter

_log = logging.getLogger("dashboard_backend.idempotencia")

# Secreto de las huellas. La app lo fija al arrancar (`configurar_secreto`); mientras tanto, uno al azar del proceso.
_secreto = secrets.token_bytes(32)


def configurar_secreto(secreto: str) -> None:
    """Fija el secreto del servidor con el que se calcula la huella de cada pedido (HMAC-SHA256)."""
    global _secreto  # noqa: PLW0603 - un único secreto por proceso, igual que la clave de los eventos de seguridad
    _secreto = secreto.encode()


VENTANA_HORAS = 24
ESPERA_EN_CURSO_SEGUNDOS = 120
ESTADO_PROVISIONAL = 202  # una respuesta guardada con este estado todavía no es la definitiva: no es una repetición
ESTADO_ALTA = 201  # el estado de la respuesta completa de un alta con respuesta provisional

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
SQL_COMPLETAR_ABANDONADA = """
update public.claves_idempotencia_panel set estado_http = $4, respuesta = $5::jsonb
 where tenant_id = $1 and auth_user_id = $2 and clave = $3 and estado_http = 202
"""
SQL_OLVIDAR_PERSONAS = """
delete from public.claves_idempotencia_panel c
 where c.tenant_id = $1 and c.respuesta is not null
   and exists (select 1 from unnest($2::text[]) p(id) where position(p.id in c.respuesta::text) > 0)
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


@dataclass(frozen=True)
class Resultado:
    """Lo que dejó un alta con clave: su valor, o la respuesta guardada de la vez anterior (`repetida`)."""

    valor: Any = None
    repetida: RespuestaGuardada | None = None


class ErrorIdempotencia(Exception):
    """Error de dominio de la idempotencia: `estado` HTTP, `codigo` estable y `texto` para la persona."""

    estado = 409
    codigo = "error_idempotencia"
    texto = "No se pudo procesar la clave de idempotencia."
    extra: ClassVar[dict[str, Any]] = {}


class ClaveReutilizada(ErrorIdempotencia):
    codigo = "clave_reutilizada"
    texto = "Esa clave ya se usó con otro pedido. Para un pedido distinto, generá una clave nueva."


class PedidoEnCurso(ErrorIdempotencia):
    codigo = "pedido_en_curso"
    texto = "Ese pedido todavía se está procesando. Esperá unos segundos y volvé a intentar con la misma clave."
    extra: ClassVar[dict[str, Any]] = {"reintentable": True}


def huella_del_pedido(clave: str, operacion: str, pedido: Any) -> str:
    """Identifica el contenido de un pedido: HMAC-SHA256, con el secreto del servidor, de la clave, la operación y el
    pedido en JSON canónico."""
    cuerpo = json.dumps(pedido, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str)
    return hmac.new(_secreto, "\x00".join((clave, operacion, cuerpo)).encode(), hashlib.sha256).hexdigest()


def serializar(modelo: Any, resultado: Any) -> Any:
    """El resultado de un alta como JSON, igual que lo serializa la respuesta con `modelo` como `response_model`."""
    adaptador = TypeAdapter(modelo)
    return adaptador.dump_python(adaptador.validate_python(resultado, from_attributes=True), mode="json", by_alias=True)


def _como_texto(valor: Any) -> Any:
    return json.loads(valor) if isinstance(valor, (str, bytes)) else valor


Reconstructor = Callable[[Any], Awaitable[Any | None]]


async def reclamar(
    conn: Any,
    sesion: Any,
    clave: str,
    operacion: str,
    huella: str,
    *,
    retomar: bool = False,
    reconstruir: Reconstructor | None = None,
) -> RespuestaGuardada | uuid.UUID:
    """Toma la clave en la transacción de `conn`. Nueva: devuelve la `toma` (un token de esta toma, que `guardar` y
    `liberar` exigen: un pedido que otro retomó no pisa ni borra la clave del nuevo) y el alta sigue. Repetida con el
    mismo pedido: su respuesta definitiva. Con otro pedido: `ClaveReutilizada`. Sin respuesta: `PedidoEnCurso`, salvo
    con `retomar` si lleva más de `ESPERA_EN_CURSO_SEGUNDOS` (se toma de nuevo con otra `toma`). Con una respuesta
    provisional: `PedidoEnCurso` mientras es reciente; pasado ese tiempo el alta ya está hecha y `reconstruir`
    (recibe la provisional) arma la respuesta real, que se guarda como completa y se devuelve; sin `reconstruir`, o
    si devuelve `None`, sigue siendo `PedidoEnCurso`. Nunca se devuelve una provisional."""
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
            raise ClaveReutilizada
        if previa["respuesta"] is None:
            if retomar and await conn.fetchrow(SQL_RETOMAR, tenant, usuario, clave, toma) is not None:
                return toma
            raise PedidoEnCurso
        if previa["estado_http"] == ESTADO_PROVISIONAL:
            if previa["segundos"] < ESPERA_EN_CURSO_SEGUNDOS or reconstruir is None:
                raise PedidoEnCurso
            completa = await reconstruir(_como_texto(previa["respuesta"]))
            if completa is None:
                raise PedidoEnCurso
            await conn.execute(
                SQL_COMPLETAR_ABANDONADA, tenant, usuario, clave, ESTADO_ALTA, json.dumps(completa, default=str)
            )
            return RespuestaGuardada(ESTADO_ALTA, completa)
        return RespuestaGuardada(int(previa["estado_http"]), _como_texto(previa["respuesta"]))
    raise PedidoEnCurso


async def guardar(conn: Any, sesion: Any, clave: str, toma: uuid.UUID, estado_http: int, cuerpo: Any) -> None:
    """Guarda la respuesta del alta junto a su clave (solo si la clave sigue siendo de esta `toma`)."""
    await conn.execute(
        SQL_GUARDAR, sesion.tenant_id, sesion.user_id, clave, estado_http, json.dumps(cuerpo, default=str), toma
    )


async def guardar_provisional(conn: Any, sesion: Any, clave: str, toma: uuid.UUID, cuerpo: Any) -> None:
    """Guarda lo que se sabe del alta mientras falta su etapa posterior al COMMIT: no se devuelve como repetición."""
    await guardar(conn, sesion, clave, toma, ESTADO_PROVISIONAL, cuerpo)


async def ejecutar(
    conn: Any,
    sesion: Any,
    clave: str | None,
    operacion: str,
    pedido: Any,
    accion: Callable[[], Awaitable[Any]],
    *,
    modelo: Any,
    estado_http: int,
) -> Resultado:
    """Corre `accion` (el alta, en la transacción de `conn`) una sola vez por clave. Sin clave, solo la corre."""
    if clave is None:
        return Resultado(await accion())
    toma = await reclamar(conn, sesion, clave, operacion, huella_del_pedido(clave, operacion, pedido))
    if isinstance(toma, RespuestaGuardada):
        return Resultado(repetida=toma)
    resultado = await accion()
    await guardar(conn, sesion, clave, toma, estado_http, serializar(modelo, resultado))
    return Resultado(resultado)


async def olvidar_personas(conn: Any, tenant_id: Any, personas: Sequence[uuid.UUID]) -> None:
    """Borra las claves cuya respuesta menciona a alguna de estas personas (la respuesta guardada lleva su nombre,
    teléfono o email) y las vencidas del negocio. Va en la transacción de anonimizar o unir fichas."""
    await conn.execute(SQL_PODAR, tenant_id)
    await conn.execute(SQL_OLVIDAR_PERSONAS, tenant_id, [str(p) for p in personas])


# --- en transacciones cortas propias (altas con un paso externo) -----------------------------------------------------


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


async def ejecutar_aparte(
    abrir_tx: Callable[[], Any],
    sesion: Any,
    clave: str,
    operacion: str,
    pedido: Any,
    accion: Callable[[], Awaitable[tuple[int, Any]]],
    *,
    verificar: Callable[[Any, Any], Awaitable[Any]] | None = None,
) -> Resultado:
    """Un alta con un paso externo: toma la clave en una transacción corta que se confirma enseguida (el pedido queda
    en curso; `verificar` corre antes, en esa misma transacción, y puede rechazar: quien no puede hacer el alta no deja
    ninguna clave), corre `accion`
    (devuelve `(estado_http, cuerpo)`), y guarda la respuesta o, si falla, suelta la clave."""
    huella = huella_del_pedido(clave, operacion, pedido)
    async with abrir_tx() as conn:
        if verificar is not None:
            await verificar(conn, sesion)
        toma = await reclamar(conn, sesion, clave, operacion, huella, retomar=True)
    if isinstance(toma, RespuestaGuardada):
        return Resultado(repetida=toma)
    try:
        estado, cuerpo = await accion()
    except Exception:
        await liberar_aparte(abrir_tx, sesion, clave, toma)
        raise
    await guardar_aparte(abrir_tx, sesion, clave, toma, estado, cuerpo)
    return Resultado((estado, cuerpo))
