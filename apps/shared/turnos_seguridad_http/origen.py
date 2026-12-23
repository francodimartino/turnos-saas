"""Origen exclusivo de Cloudflare: los backends públicos solo atienden pedidos que traen una cabecera secreta.

Cloudflare agrega la cabecera (nombre y valor propios del proyecto) a todo pedido que reenvía al origen; quien le
pega directo al servicio de Render no la conoce y recibe un 403 sin información. Así el pedido directo no esquiva ni
el proxy ni los topes por IP: `CF-Connecting-IP` solo se confía si el pedido pasó esta verificación (ver
`turnos_proteccion_login.ip`, que lee `origen_verificado` del estado del pedido).

Variables:
  ORIGEN_CABECERA_NOMBRE   nombre de la cabecera (letras, dígitos y guiones).
  ORIGEN_CABECERA_SECRETO  valor secreto: entre 32 y 256 caracteres ASCII imprimibles, sin espacios.
  ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO=1  desactiva la verificación; se rechaza en producción (mismo criterio que
                           `turnos_config.es_produccion`). Sin las dos primeras y sin esta, el servicio no arranca.

El secreto nunca se registra: no está en el `repr` de la configuración, el middleware no loguea valores de cabeceras
y la cabecera se quita del pedido antes de que llegue a las rutas. Eso no alcanza para Sentry, cuyo SDK puede capturar
el pedido original: por eso `para_sentry` entrega (nombre, secreto) a `iniciar_sentry`, y su `before_send` quita esa
cabecera y todo valor igual al secreto.
Un rechazo emite `acceso_denegado` (recurso `origen`, ver `rechazos.py`) sin el valor de la cabecera.
`/health` queda exento (solo GET/HEAD, ruta exacta): la plataforma lo consulta directo, sin pasar por Cloudflare.
"""

import hmac
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from turnos_config import ConfigInvalida, es_produccion
from turnos_proteccion_login import ConfigIp

from .rechazos import (
    MOTIVO_CABECERA_AUSENTE,
    MOTIVO_CABECERA_INCORRECTA,
    MOTIVO_CABECERA_REPETIDA,
    emitir_rechazo_de_origen,
)

VARIABLE_NOMBRE = "ORIGEN_CABECERA_NOMBRE"
VARIABLE_SECRETO = "ORIGEN_CABECERA_SECRETO"
VARIABLE_EXCEPCION = "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"

LARGO_MINIMO_SECRETO = 32
LARGO_MAXIMO_SECRETO = 256
_NOMBRE_VALIDO = re.compile(r"[A-Za-z0-9-]{1,64}")
_SECRETO_VALIDO = re.compile(r"[\x21-\x7e]+")
_RESERVADAS = frozenset(
    {
        "host",
        "content-length",
        "content-type",
        "authorization",
        "cookie",
        "origin",
        "connection",
        "transfer-encoding",
        "cf-connecting-ip",
        "x-forwarded-for",
    }
)
_CUERPO_403 = json.dumps({"detail": {"codigo": "origen_no_permitido", "mensaje": "Acceso no permitido."}}).encode()


@dataclass(frozen=True)
class ConfigOrigen:
    nombre: str = ""
    secreto: str = field(default="", repr=False)
    activo: bool = False

    @property
    def para_sentry(self) -> tuple[str, str] | None:
        """(nombre, secreto) para que Sentry los quite de los eventos; `None` con la verificación desactivada."""
        return (self.nombre, self.secreto) if self.activo else None

    @classmethod
    def desactivada(cls) -> "ConfigOrigen":
        return cls()

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str]) -> "ConfigOrigen":
        excepcion = (entorno.get(VARIABLE_EXCEPCION) or "") == "1"
        if excepcion and es_produccion(entorno):
            raise ConfigInvalida(
                f"{VARIABLE_EXCEPCION} no se admite en producción: configurá {VARIABLE_NOMBRE} y {VARIABLE_SECRETO}"
            )
        if excepcion:
            return cls()
        nombre = (entorno.get(VARIABLE_NOMBRE) or "").strip()
        secreto = entorno.get(VARIABLE_SECRETO) or ""
        if not nombre:
            raise ConfigInvalida(
                f"Falta la variable de entorno {VARIABLE_NOMBRE} "
                f"(en desarrollo, {VARIABLE_EXCEPCION}=1 desactiva la verificación)"
            )
        if not secreto:
            raise ConfigInvalida(f"Falta la variable de entorno {VARIABLE_SECRETO}")
        if not _NOMBRE_VALIDO.fullmatch(nombre) or nombre.lower() in _RESERVADAS:
            raise ConfigInvalida(f"{VARIABLE_NOMBRE} debe ser un nombre de cabecera propio (letras, dígitos y guiones)")
        if not (LARGO_MINIMO_SECRETO <= len(secreto) <= LARGO_MAXIMO_SECRETO) or not _SECRETO_VALIDO.fullmatch(secreto):
            raise ConfigInvalida(
                f"{VARIABLE_SECRETO} debe tener entre {LARGO_MINIMO_SECRETO} y {LARGO_MAXIMO_SECRETO} caracteres "
                "ASCII imprimibles, sin espacios"
            )
        return cls(nombre=nombre.lower(), secreto=secreto, activo=True)


class MiddlewareOrigenVerificado:
    """ASGI puro. Responde 403 genérico si falta, se repite o no coincide la cabecera secreta (comparación en
    tiempo constante) y marca `origen_verificado` en el estado del pedido cuando coincide."""

    def __init__(
        self,
        app,
        config: ConfigOrigen,
        rutas_exentas: Iterable[str] = ("/health",),
        config_ip: ConfigIp | None = None,
    ):
        self.app = app
        self._config_ip = config_ip
        self._activo = config.activo
        self._nombre = config.nombre.encode("ascii")
        self._secreto = config.secreto.encode("ascii")
        self._exentas = frozenset(rutas_exentas)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not self._activo:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http" and scope.get("method") in ("GET", "HEAD") and scope.get("path") in self._exentas:
            await self.app(scope, receive, send)
            return

        valores = [v for n, v in scope["headers"] if n.lower() == self._nombre]
        motivo = self._motivo_de_rechazo(valores)
        if motivo is not None:
            emitir_rechazo_de_origen(scope, motivo, self._config_ip)
            await self._rechazar(scope, send)
            return

        resto = [(n, v) for n, v in scope["headers"] if n.lower() != self._nombre]
        estado = {**(scope.get("state") or {}), "origen_verificado": True}
        await self.app({**scope, "headers": resto, "state": estado}, receive, send)

    def _motivo_de_rechazo(self, valores: list[bytes]) -> str | None:
        if not valores:
            return MOTIVO_CABECERA_AUSENTE
        if len(valores) > 1:
            return MOTIVO_CABECERA_REPETIDA
        return None if hmac.compare_digest(valores[0], self._secreto) else MOTIVO_CABECERA_INCORRECTA

    @staticmethod
    async def _rechazar(scope, send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(_CUERPO_403)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": _CUERPO_403})
