"""Verificación de Cloudflare Turnstile (captcha) contra `siteverify`.

- Sin `TURNSTILE_SECRET_KEY` (vacía o ausente) el verificador está apagado: `verificar` devuelve siempre True y
  no hace llamadas de red (desarrollo local, entornos sin Turnstile).
- Con clave: token ausente o vacío -> False sin llamar a la red; token inválido -> False; error de red, timeout,
  respuesta distinta de 200 (5xx, 4xx por un secreto mal configurado, 3xx) o respuesta ilegible ->
  `TurnstileNoDisponible` (falla cerrado: el llamador debe rechazar el login, y puede distinguirlo de un token
  inválido para responder 503 en vez de 400).

Con `hostname_esperado` y/o `action`, un token válido solo vale si el `hostname` de la respuesta es el del frontend
esperado (sin distinguir mayúsculas) y la `action` es la del formulario: un token generado en otro sitio, o en otro
formulario del mismo sitio, se rechaza. Si se esperaba un valor y la respuesta no lo trae, también.

Con `validar_action=False` no se compara la action: los backends lo usan fuera de producción, donde las claves de
prueba de Cloudflare no devuelven la action del formulario (igual que el hostname, solo se compara en producción).

Por defecto cada consulta abre su propio cliente HTTP. Un servicio que atiende pedidos públicos pasa
`reutilizar_cliente=True`: el cliente (con su `TIMEOUT_SEG` explícito) se crea una vez al construir el verificador, se
reutiliza en cada consulta y se cierra con `cerrar()` al apagar.

Nunca se loguea el token, la IP ni el secreto.
"""

import logging
import os

import httpx
from turnos_seguridad_http import transporte_seguro_para

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT_SEG = 5.0


class TurnstileNoDisponible(Exception):
    """No se pudo consultar a Cloudflare (red, timeout, 5xx o respuesta ilegible)."""


class VerificadorTurnstile:
    def __init__(
        self,
        secret: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        reutilizar_cliente: bool = False,
        hostname_esperado: str | None = None,
        validar_action: bool = True,
    ) -> None:
        self._validar_action = validar_action
        self._hostname = (hostname_esperado or "").strip().lower()
        self._secret = (secret if secret is not None else os.environ.get("TURNSTILE_SECRET_KEY", "")).strip()
        self._transport = transport
        self._http: httpx.AsyncClient | None = (
            httpx.AsyncClient(transport=self._transporte(), timeout=TIMEOUT_SEG) if reutilizar_cliente else None
        )

    def _transporte(self) -> httpx.AsyncBaseTransport:
        """El transporte inyectado o, por defecto, el seguro con el host de Turnstile (uno nuevo por cliente)."""
        if self._transport is not None:
            return self._transport
        return transporte_seguro_para(SITEVERIFY_URL)

    async def cerrar(self) -> None:
        """Cierra el cliente reutilizado, si lo hay."""
        if self._http is not None:
            await self._http.aclose()

    @property
    def activo(self) -> bool:
        return bool(self._secret)

    async def verificar(self, token: str | None, ip: str | None = None, action: str | None = None) -> bool:
        if not self.activo:
            return True
        if not token:
            return False
        datos = {"secret": self._secret, "response": token}
        if ip:
            datos["remoteip"] = ip
        try:
            if self._http is not None:
                resp = await self._http.post(SITEVERIFY_URL, data=datos)
            else:
                async with httpx.AsyncClient(transport=self._transporte(), timeout=TIMEOUT_SEG) as cliente:
                    resp = await cliente.post(SITEVERIFY_URL, data=datos)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            logger.warning("turnstile_error_de_red tipo=%s", type(exc).__name__)
            raise TurnstileNoDisponible("error de red consultando Turnstile") from None
        if resp.status_code != 200:
            # Solo un 200 es una respuesta de verificación: un 4xx es un pedido o un secreto mal armado, un 5xx es de
            # Cloudflare y un 3xx no se sigue. En ningún caso un cuerpo con `success` vale como visto bueno.
            logger.warning("turnstile_respuesta_inesperada status=%s", resp.status_code)
            raise TurnstileNoDisponible("Turnstile no respondió con una verificación")
        try:
            cuerpo = resp.json()
        except (ValueError, RecursionError):
            logger.warning("turnstile_respuesta_ilegible status=%s", resp.status_code)
            raise TurnstileNoDisponible("respuesta ilegible de Turnstile") from None
        exito = isinstance(cuerpo, dict) and cuerpo.get("success") is True
        if not exito:
            logger.info("turnstile_token_rechazado")
            return False
        if self._hostname and not _mismo_texto(cuerpo.get("hostname"), self._hostname):
            logger.info("turnstile_hostname_no_coincide")
            return False
        if self._validar_action and action is not None and cuerpo.get("action") != action:
            logger.info("turnstile_action_no_coincide")
            return False
        return True


def _mismo_texto(recibido: object, esperado: str) -> bool:
    return isinstance(recibido, str) and recibido.strip().lower() == esperado
