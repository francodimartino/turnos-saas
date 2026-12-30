"""Eventos de seguridad estructurados, con un formato fijo y sin datos personales (ARCHITECTURE.md §6.3).

Un servicio que quiere dejar constancia de un hecho de seguridad llama a `emitir_evento_seguridad` con un tipo del
catálogo cerrado `TipoEvento`. Sale un log JSON con siempre los mismos campos:

  evento      el tipo (`login_ok`, `acceso_denegado`...)
  actor_id    seudónimo de quien actuó: HMAC con clave del identificador, nunca el identificador (ver abajo)
  tenant_id   el negocio, o `null` si el hecho no es de un negocio
  recurso     qué se tocó: un tipo en minúsculas (`sesion`, `reserva`) y, si hace falta, `tipo:id` con un uuid
  resultado   `ok`, `fallido` o `denegado`
  request_id  el identificador del pedido (`fijar_id_de_pedido`), para unir los eventos de un mismo pedido
  huella_ip   seudónimo de la IP (HMAC con clave), nunca la IP; sirve para ver si dos eventos vienen de la misma
  motivo      un código corto y estable (`codigo_incorrecto`), nunca un texto libre

Qué nunca sale: email, teléfono, IP, tokens ni nombres. El seudónimo se escribe solo con letras (`a` a `p`) para que
el filtro de teléfonos de los logs jamás lo confunda con un número. La clave se fija una vez al arrancar con
`configurar_clave_eventos`; sin ella se usa una clave al azar del proceso (los seudónimos no se pueden comparar entre
procesos, pero tampoco se pueden revertir).

Quién es el actor (`actor_id`)
------------------------------
Un evento nombra a su actor con `ActorEvento(tipo, valor)`, donde el `tipo` (`TipoIdentidad`) dice qué identificador
es, y `actor_id_de` es la única función que lo convierte en seudónimo. Nadie arma un `actor_id` a mano ni le pasa un
valor suelto: el evento se descarta (`actor_invalido`) si el actor no es un `ActorEvento`.

  USUARIO_AUTH   el id de usuario de Supabase Auth (el `sub` del token): quien tiene cuenta, o sea el personal del
                 negocio y los administradores de la plataforma. Es estable (no cambia si cambia el email) y ya existe
                 en cuanto el token verifica, así que es el actor de todo evento de un usuario con sesión.
  FICHA_CLIENTE  el id de la ficha (`end_customers.id`) de un cliente final del negocio, el mismo para la web y el bot:
                 nunca el id del chat de Telegram ni el teléfono. Es el actor de todo evento de un cliente con ficha.
  EMAIL          el email normalizado, solo cuando todavía no hay identificador estable: un login fallido por
                 credenciales incorrectas, el límite de intentos por email, el pedido de un código de ingreso
                 (`pedido_codigo`) y
                 el `login_fallido` de la web (código incorrecto, tope de intentos o captcha rechazado). En
                 cuanto el login tiene éxito, el evento ya usa el identificador estable del actor (usuario o ficha),
                 de modo que el `login_ok` y los eventos que siguen comparten `actor_id`. El email de un intento
                 fallido nunca coincide con el seudónimo de un uuid: es la única discontinuidad, y es inevitable.

Por qué un identificador estable y no el email en todos los casos: el email puede cambiar, no existe para un evento
anterior al login y es un dato personal más sensible que un uuid. Por qué un seudónimo con clave y no el valor: un log
con un uuid o un email en claro es un dato personal en un archivo con otra retención.

El seudónimo depende solo del tipo y del valor (normalizado: un uuid en su forma canónica, un email en minúsculas y sin
espacios sobrantes) y de la clave del proceso.
Cada servicio tiene su propia clave (`configurar_clave_eventos`), a propósito: así
un log filtrado de un servicio no permite reconocer a una persona en los demás (compartimentación). Por eso el mismo
actor da un `actor_id` distinto en cada servicio, y es estable solo dentro de un mismo servicio. Los tipos nunca
colisionan entre sí (el tipo entra en el cálculo). El detector de alertas agrupa por este mismo `actor_id`.

Cada evento emitido también lo ve el detector de alertas de comportamiento de ataque (`alertas_seguridad`).

`emitir_evento_seguridad` nunca levanta: un dato inválido descarta el evento y deja un aviso con el código del error
(`campos_invalidos`), para que un bug de quien emite no rompa el pedido. `construir_evento` es la versión estricta:
levanta `ErrorEventoSeguridad` con su `codigo`.
"""

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from typing import Any, NamedTuple

from . import alertas_seguridad
from .logs import _tenant_id

_log = logging.getLogger("turnos_observabilidad.seguridad")

_LARGO_MINIMO_CLAVE = 16
_LARGO_MAXIMO_IDENTIFICADOR = 320
_TIPO_RECURSO = re.compile(r"[a-z][a-z0-9_]{0,39}")
_ID_RECURSO = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_MOTIVO = re.compile(r"[a-z][a-z0-9_]{0,59}")
_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


class TipoEvento(str, Enum):  # noqa: UP042 - StrEnum no existe en Python 3.10
    """El catálogo cerrado de eventos. Agregar uno es agregar una línea acá y su test."""

    LOGIN_OK = "login_ok"
    LOGIN_FALLIDO = "login_fallido"
    MFA_FALLIDO = "mfa_fallido"
    SESION_REFRESCADA = "sesion_refrescada"
    SESION_CERRADA = "sesion_cerrada"
    ACCESO_DENEGADO = "acceso_denegado"
    CAMBIO_PERMISOS = "cambio_permisos"
    BAJA_STAFF = "baja_staff"
    CAMBIO_CREDENCIALES = "cambio_credenciales"
    BORRADO_DATOS = "borrado_datos"
    ACCESO_ADMIN_NEGOCIO = "acceso_admin_negocio"
    FALLO_INTEGRACION = "fallo_integracion"
    EJECUCION_JOB = "ejecucion_job"
    PEDIDO_CODIGO = "pedido_codigo"
    LECTURA_CLIENTE = "lectura_cliente"


class Resultado(str, Enum):  # noqa: UP042 - StrEnum no existe en Python 3.10
    OK = "ok"
    FALLIDO = "fallido"
    DENEGADO = "denegado"


# Los campos del log, en su orden fijo. Todos están en `CAMPOS_EXTRA_PERMITIDOS`.
CAMPOS_DEL_EVENTO = ("evento", "actor_id", "tenant_id", "recurso", "resultado", "request_id", "huella_ip", "motivo")


class ErrorEventoSeguridad(ValueError):
    """Un dato del evento no es válido. `codigo` es estable; el mensaje nunca repite el valor recibido."""

    def __init__(self, codigo: str):
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class EventoSeguridad:
    evento: str
    actor_id: str | None
    tenant_id: str | None
    recurso: str
    resultado: str
    request_id: str | None
    huella_ip: str | None
    motivo: str | None

    def campos(self) -> dict[str, str | None]:
        return {c: getattr(self, c) for c in CAMPOS_DEL_EVENTO}


_clave: bytes = secrets.token_bytes(32)
_request_id: ContextVar[str | None] = ContextVar("request_id_seguridad", default=None)


def configurar_clave_eventos(clave: str | bytes) -> None:
    """Fija la clave de los seudónimos (la de cada servicio, de su configuración). Mínimo 16 caracteres."""
    datos = clave.encode() if isinstance(clave, str) else bytes(clave)
    if len(datos) < _LARGO_MINIMO_CLAVE:
        raise ErrorEventoSeguridad("clave_invalida")
    global _clave
    _clave = datos


def nuevo_id_de_pedido() -> str:
    """Un identificador de pedido: un uuid canónico, que el filtro de teléfonos de los logs deja intacto."""
    return str(uuid.uuid4())


@contextmanager
def fijar_id_de_pedido(request_id: str | None) -> Iterator[None]:
    """Los eventos emitidos dentro del bloque llevan este `request_id` (el del pedido en curso)."""
    marca = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(marca)


def id_de_pedido_actual() -> str | None:
    return _request_id.get()


def _seudonimo(etiqueta: bytes, valor: bytes) -> str:
    resumen = hmac.new(_clave, etiqueta + b"\0" + valor, hashlib.sha256).digest()[:8]
    # Solo letras: 16 letras de la `a` a la `p`, una por cada mitad de byte.
    return "".join(chr(97 + (b >> 4)) + chr(97 + (b & 15)) for b in resumen)[:16]


class TipoIdentidad(str, Enum):  # noqa: UP042 - StrEnum no existe en Python 3.10
    """Qué identificador es el `valor` de un actor (ver la sección "Quién es el actor" del módulo)."""

    USUARIO_AUTH = "usuario_auth"
    FICHA_CLIENTE = "ficha_cliente"
    EMAIL = "email"


class ActorEvento(NamedTuple):
    tipo: TipoIdentidad
    valor: object


def _normalizar_actor(tipo: TipoIdentidad, valor: object) -> str:
    if tipo in (TipoIdentidad.USUARIO_AUTH, TipoIdentidad.FICHA_CLIENTE):
        if not isinstance(valor, (str, uuid.UUID)):
            raise ErrorEventoSeguridad("actor_invalido")
        try:
            return str(uuid.UUID(str(valor).strip()))
        except ValueError:
            raise ErrorEventoSeguridad("actor_invalido") from None
    if not isinstance(valor, str):
        raise ErrorEventoSeguridad("actor_invalido")
    texto = valor.strip()
    if not texto or len(texto) > _LARGO_MAXIMO_IDENTIFICADOR or any(ord(c) < 32 or ord(c) == 127 for c in texto):
        raise ErrorEventoSeguridad("actor_invalido")
    return texto.lower()


def actor_de(tipo: TipoIdentidad, valor: object) -> ActorEvento | None:
    """El actor de un evento, o `None` si el valor es `None` (todavía no se sabe quién es: ni usuario ni ficha)."""
    return None if valor is None else ActorEvento(tipo, valor)


def actor_id_de(actor: object) -> str:
    """El `actor_id` de un `ActorEvento`: la única forma de armarlo. Mismo tipo y valor, mismo seudónimo.

    `ErrorEventoSeguridad("actor_invalido")` si no es un `ActorEvento`, si su tipo no es un `TipoIdentidad` o si el
    valor no corresponde al tipo (un uuid mal formado, un email vacío, con caracteres de control o de más de 320).
    """
    if not isinstance(actor, ActorEvento):
        raise ErrorEventoSeguridad("actor_invalido")
    try:
        tipo = TipoIdentidad(actor.tipo)
    except ValueError:
        raise ErrorEventoSeguridad("actor_invalido") from None
    return _seudonimo(b"actor:" + tipo.value.encode(), _normalizar_actor(tipo, actor.valor).encode())


def huella_de_ip(ip: str) -> str:
    """La `huella_ip` de una IP válida (v4 o v6); una IPv4 escrita como IPv6 da la misma que la v4."""
    try:
        direccion = ipaddress.ip_address(ip.strip())
    except ValueError:
        raise ErrorEventoSeguridad("ip_invalida") from None
    if isinstance(direccion, ipaddress.IPv6Address) and direccion.ipv4_mapped is not None:
        direccion = direccion.ipv4_mapped
    return _seudonimo(b"ip", direccion.compressed.encode())


def _tenant(valor: object) -> str | None:
    if valor is None:
        valor = _tenant_id.get()
        if valor is None:
            return None
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError:
        raise ErrorEventoSeguridad("tenant_invalido") from None


def _recurso(tipo: object, recurso_id: object) -> str:
    if not isinstance(tipo, str) or not _TIPO_RECURSO.fullmatch(tipo):
        raise ErrorEventoSeguridad("recurso_invalido")
    if recurso_id is None:
        return tipo
    texto = str(recurso_id).lower()
    if not _ID_RECURSO.fullmatch(texto):
        raise ErrorEventoSeguridad("recurso_id_invalido")
    return f"{tipo}:{texto}"


def construir_evento(
    tipo: "TipoEvento | str",
    *,
    resultado: "Resultado | str",
    recurso: str,
    recurso_id: object = None,
    actor: ActorEvento | None = None,
    tenant_id: object = None,
    ip: str | None = None,
    motivo: str | None = None,
    request_id: str | None = None,
) -> EventoSeguridad:
    """Arma y valida el evento. `ErrorEventoSeguridad` (con `codigo`) ante cualquier dato inválido."""
    try:
        tipo_ok = TipoEvento(tipo)
    except ValueError:
        raise ErrorEventoSeguridad("evento_desconocido") from None
    try:
        resultado_ok = Resultado(resultado)
    except ValueError:
        raise ErrorEventoSeguridad("resultado_invalido") from None
    if motivo is not None and not (isinstance(motivo, str) and _MOTIVO.fullmatch(motivo)):
        raise ErrorEventoSeguridad("motivo_invalido")
    rid = request_id if request_id is not None else _request_id.get()
    if rid is not None and not (isinstance(rid, str) and _REQUEST_ID.fullmatch(rid)):
        raise ErrorEventoSeguridad("request_id_invalido")
    return EventoSeguridad(
        evento=tipo_ok.value,
        actor_id=None if actor is None else actor_id_de(actor),
        tenant_id=_tenant(tenant_id),
        recurso=_recurso(recurso, recurso_id),
        resultado=resultado_ok.value,
        request_id=rid,
        huella_ip=None if ip is None else huella_de_ip(ip),
        motivo=motivo,
    )


def emitir_evento_seguridad(tipo: "TipoEvento | str", **datos: Any) -> bool:
    """Emite el evento una vez. Devuelve `False` (con un aviso con el código) si el dato es inválido; nunca levanta."""
    try:
        evento = construir_evento(tipo, **datos)
    except ErrorEventoSeguridad as error:
        _log.warning("evento_seguridad_descartado", extra={"codigo_error": error.codigo})
        return False
    except TypeError:
        # Un argumento que `construir_evento` no conoce: es un bug de quien llama, pero no puede romper su pedido.
        _log.warning("evento_seguridad_descartado", extra={"codigo_error": "argumentos_invalidos"})
        return False
    nivel = logging.INFO if evento.resultado == Resultado.OK.value else logging.WARNING
    _log.log(nivel, "evento_seguridad", extra=evento.campos())
    alertas_seguridad.observar(evento.campos())  # nunca levanta: un fallo del detector no rompe el pedido
    return True
