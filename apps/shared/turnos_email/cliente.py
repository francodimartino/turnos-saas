"""Cliente de Resend por HTTP (httpx). Se crea una vez al arrancar y se reutiliza.

Reintenta solo ante 429 y 5xx. Un fallo de red o un timeout NO se reintenta acá: el email pudo haber sido aceptado y
el outbox decide más arriba qué hacer con ese `ErrorEmail`. Para que ese reintento no duplique el aviso, `enviar`
acepta una `clave_idempotencia` que viaja en el encabezado `Idempotency-Key` de Resend: con la misma clave, Resend
devuelve el resultado del primer envío en vez de mandar otro mail (la clave rige 24 horas, hasta 256 caracteres). La
clave es de quien llama: tiene que ser estable entre reintentos del mismo mensaje y distinta entre mensajes, y no debe
llevar datos personales. Sin clave, un reintento tras un timeout sí puede duplicar el email.
`timeout_total` es un plazo real de todo `enviar`, esperas de reintento incluidas (`asyncio.wait_for`). Si la espera
de un reintento (`Retry-After` o backoff) no entra en el plazo que queda, no se espera: se lanza enseguida el último
`ErrorEmail` real (429 o 5xx, reintentable). `tope_espera` por defecto es menor que `timeout_total` para que al
menos una espera entre en el plazo.

No loguea ni propaga el destino, el asunto, el cuerpo ni la API key; el cuerpo de error de Resend tampoco se refleja.
No lee el entorno: recibe una `ConfigEmail` ya validada.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable

import httpx
from turnos_seguridad_http import transporte_seguro_para

from .config import ConfigEmail
from .errores import ErrorEmail

_log = logging.getLogger(__name__)

Dormir = Callable[[float], Awaitable[None]]

MAX_CLAVE_IDEMPOTENCIA = 256  # el tope de Resend
_NOMBRE_CABECERA = re.compile(r"^[A-Za-z0-9-]+$")  # token de RFC 5322: sin espacios, ':' ni saltos de línea


def _clave_valida(clave: str) -> bool:
    return 0 < len(clave) <= MAX_CLAVE_IDEMPOTENCIA and clave.isascii() and clave.isprintable()


def _cabeceras_validas(cabeceras: dict[str, str]) -> bool:
    """Nombre de cabecera como token y valor de una sola línea: lo que se manda a Resend no puede inyectar otra."""
    return all(
        _NOMBRE_CABECERA.fullmatch(nombre) and valor.isprintable() and valor.strip() != ""
        for nombre, valor in cabeceras.items()
    )


class ClienteEmail:
    def __init__(
        self,
        config: ConfigEmail,
        *,
        transporte: httpx.AsyncBaseTransport | None = None,
        dormir: Dormir = asyncio.sleep,
    ) -> None:
        self._config = config
        self._dormir = dormir
        self._http = httpx.AsyncClient(
            base_url=config.url_base,
            headers={"Authorization": f"Bearer {config.api_key}"},
            timeout=httpx.Timeout(config.timeout_total, connect=config.timeout_conexion),
            transport=transporte if transporte is not None else transporte_seguro_para(config.url_base),
        )

    async def cerrar(self) -> None:
        await self._http.aclose()

    async def enviar(
        self,
        destino: str,
        asunto: str,
        texto: str,
        html: str | None = None,
        *,
        clave_idempotencia: str | None = None,
        cabeceras: dict[str, str] | None = None,
    ) -> None:
        """Envía un email. Lanza `ErrorEmail` si falla; reintenta solo ante 429 y 5xx, dentro del plazo total.

        `clave_idempotencia` (opcional) viaja igual en todos los intentos. Una clave que Resend no admitiría (vacía,
        de más de 256 caracteres o con caracteres no imprimibles) es un error de quien llama: `ValueError`, sin envío.

        `cabeceras` (opcional) son cabeceras del mensaje (el campo `headers` de Resend, p. ej. `Auto-Submitted`). Un
        nombre que no sea un token o un valor de más de una línea es `ValueError`, sin envío.
        """
        if clave_idempotencia is not None and not _clave_valida(clave_idempotencia):
            raise ValueError("clave_idempotencia inválida")
        if cabeceras is not None and not _cabeceras_validas(cabeceras):
            raise ValueError("cabeceras inválidas")
        cuerpo: dict[str, object] = {
            "from": self._config.remitente,
            "to": [destino],
            "subject": asunto,
            "text": texto,
        }
        if html is not None:
            cuerpo["html"] = html
        if cabeceras:
            cuerpo["headers"] = dict(cabeceras)
        encabezados = {} if clave_idempotencia is None else {"Idempotency-Key": clave_idempotencia}
        limite = time.monotonic() + self._config.timeout_total
        try:
            await asyncio.wait_for(self._con_reintentos(cuerpo, encabezados, limite), self._config.timeout_total)
        except asyncio.TimeoutError:  # noqa: UP041 - en 3.10 no es el mismo tipo que TimeoutError
            _log.warning("Falló el envío de email", extra={"motivo": "plazo_total", "reintentable": False})
            raise ErrorEmail() from None

    async def _con_reintentos(self, cuerpo: dict[str, object], cabeceras: dict[str, str], limite: float) -> None:
        intento = 0
        while True:
            error = await self._intentar(cuerpo, cabeceras)
            if error is None:
                return
            if not error.reintentable or intento >= self._config.max_reintentos:
                _log.warning(
                    "Falló el envío de email",
                    extra={"estado": error.estado_http, "intento": intento + 1, "reintentable": error.reintentable},
                )
                raise error
            intento += 1
            espera = error.retry_after if error.retry_after is not None else min(2.0**intento, self._config.tope_espera)
            if espera >= limite - time.monotonic():
                _log.warning(
                    "Falló el envío de email",
                    extra={"estado": error.estado_http, "intento": intento, "reintentable": True},
                )
                raise error
            await self._dormir(espera)

    async def _intentar(self, cuerpo: dict[str, object], cabeceras: dict[str, str]) -> ErrorEmail | None:
        try:
            respuesta = await self._http.post("/emails", json=cuerpo, headers=cabeceras)
        except httpx.HTTPError:
            # El mensaje de httpx puede traer datos del pedido: solo se conserva que no hubo respuesta.
            return ErrorEmail()
        if respuesta.is_success:
            return None
        return ErrorEmail(estado_http=respuesta.status_code, retry_after=self._retry_after(respuesta))

    def _retry_after(self, respuesta: httpx.Response) -> float | None:
        crudo = respuesta.headers.get("retry-after")
        if crudo is None:
            return None
        try:
            segundos = float(crudo)
        except ValueError:
            return None
        return max(0.0, min(segundos, self._config.tope_espera))
