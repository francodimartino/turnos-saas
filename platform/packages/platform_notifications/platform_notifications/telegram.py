"""Adapter de Telegram sobre la Bot API (httpx). Canal de desarrollo/piloto (§2.6).

El token va en la URL (así lo exige Telegram), por eso: el error de red de httpx (que incluye la URL) se
descarta sin encadenar, el mensaje del proveedor se sanea y el `repr` del adapter no lo muestra.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx
from platform_secrets import Secreto

from platform_notifications.adapter import BotAdapter, Boton, MensajeEntrante
from platform_notifications.errores import ErrorEnvio
from platform_notifications.esquema_telegram import ChatTelegram, validar_update

BASE_URL_OFICIAL = "https://api.telegram.org"
VAR_BASE_URL = "TELEGRAM_API_BASE_URL"
_HOSTS_LOCALES = {"localhost", "127.0.0.1", "::1", "host.docker.internal", "telegram-sim"}


def base_url_api(env: Mapping[str, str]) -> str:
    """Base de la Bot API según `env`: la oficial, salvo que `TELEGRAM_API_BASE_URL` apunte a un simulador local.

    La leen al arrancar los servicios que envían avisos (con su entorno) y le pasan el resultado al adapter;
    ninguna operación consulta el entorno.

    Solo se acepta `http://` hacia una máquina local (localhost, 127.0.0.1, host.docker.internal o el
    simulador del entorno local); cualquier otro valor (https ajeno, http a internet) se rechaza con un error
    claro: así una variable mal puesta en producción nunca manda el token a otro host.
    """
    valor = (env.get(VAR_BASE_URL) or "").strip().rstrip("/")
    if not valor:
        return BASE_URL_OFICIAL
    partes = urlsplit(valor)
    if partes.scheme != "http" or partes.hostname not in _HOSTS_LOCALES or partes.username or partes.password:
        raise ValueError(f"{VAR_BASE_URL} solo admite http hacia una máquina local (localhost, 127.0.0.1)")
    return valor


_MAX_MENSAJE = 300


class TelegramAdapter(BotAdapter):
    canal = "telegram"

    def __init__(
        self,
        bot_token: "str | Secreto",
        cliente: httpx.AsyncClient,
        *,
        base_url: str = BASE_URL_OFICIAL,
    ) -> None:
        self._base_url = base_url  # ya validada al arrancar (`base_url_api`); acá no se consulta el entorno
        self._token = bot_token if isinstance(bot_token, Secreto) else Secreto(bot_token)
        if cliente is None:
            # Sin cliente propio: un `AsyncClient` armado acá hablaría con cualquier host (SSRF). Lo inyecta quien
            # arma el servicio, con un transporte que valida el destino.
            raise ValueError("cliente es obligatorio: el cliente HTTP lo inyecta quien arma el servicio")
        self._cliente = cliente

    def __repr__(self) -> str:
        return "TelegramAdapter(bot_token=***)"

    __str__ = __repr__

    async def send_message(self, destinatario: str, texto: str) -> None:
        await self._llamar("sendMessage", {"chat_id": destinatario, "text": texto})

    async def send_buttons(self, destinatario: str, texto: str, botones: Sequence[Boton]) -> None:
        if any(b.pedir_contacto for b in botones):
            # El contacto solo se puede pedir con un teclado de respuesta (no inline); se oculta al usarlo.
            marcado: dict[str, Any] = {
                "keyboard": [[{"text": b.texto, "request_contact": True}] for b in botones if b.pedir_contacto],
                "one_time_keyboard": True,
                "resize_keyboard": True,
            }
        else:
            marcado = {"inline_keyboard": [[{"text": b.texto, "callback_data": b.dato}] for b in botones]}
        await self._llamar("sendMessage", {"chat_id": destinatario, "text": texto, "reply_markup": marcado})

    async def responder_callback(self, callback_id: str) -> None:
        await self._llamar("answerCallbackQuery", {"callback_query_id": callback_id})

    async def registrar_webhook(self, url: str, secret_token: "str | Secreto") -> None:
        """`setWebhook`: Telegram manda los updates a `url` con `secret_token` en `X-Telegram-Bot-Api-Secret-Token`.

        El `secret_token` viaja en el cuerpo y nunca queda en un error: si el proveedor lo repitiera, se omite.
        """
        valor = secret_token.revelar() if isinstance(secret_token, Secreto) else secret_token
        await self._llamar("setWebhook", {"url": url, "secret_token": valor}, ocultar=(valor,))

    async def _llamar(self, metodo: str, cuerpo: dict[str, Any], ocultar: Sequence[str] = ()) -> None:
        token = self._token.revelar()
        url = f"{self._base_url}/bot{token}/{metodo}"
        try:
            respuesta = await self._cliente.post(url, json=cuerpo)
        except httpx.HTTPError as error:
            # El mensaje de httpx puede traer la URL (con el token): solo se conserva el tipo.
            raise ErrorEnvio("red", type(error).__name__) from None
        if respuesta.status_code == 200:
            return
        raise self._error(respuesta, token, ocultar)

    @staticmethod
    def _error(respuesta: httpx.Response, token: str, ocultar: Sequence[str] = ()) -> ErrorEnvio:
        codigo, descripcion, retry_after = str(respuesta.status_code), "sin detalle", None
        try:
            datos = respuesta.json()
        except ValueError:
            datos = None
        if isinstance(datos, dict):
            codigo = str(datos.get("error_code") or codigo)
            if isinstance(datos.get("description"), str):
                descripcion = datos["description"]
            parametros = datos.get("parameters")
            valor = parametros.get("retry_after") if isinstance(parametros, dict) else None
            if isinstance(valor, int | float) and not isinstance(valor, bool) and valor >= 0:
                retry_after = float(valor)
        descripcion = descripcion.replace(token, "[token omitido]")
        for valor in ocultar:
            if valor:
                descripcion = descripcion.replace(valor, "[secreto omitido]")
        descripcion = descripcion[:_MAX_MENSAJE]
        return ErrorEnvio(codigo, descripcion, estado_http=respuesta.status_code, retry_after=retry_after)

    @staticmethod
    def _es_privado(chat: ChatTelegram | None) -> bool:
        """Solo se atienden chats privados: grupos, supergrupos y canales se descartan (el bot es 1 a 1)."""
        return chat is None or chat.type == "private"

    @staticmethod
    def parsear_update(payload: Any) -> MensajeEntrante | None:
        """El mensaje que el bot atiende, `None` si el update es válido pero no se atiende (otro tipo de evento, un
        chat que no es privado) o `UpdateInvalido` si no cumple el esquema (`esquema_telegram`)."""
        update = validar_update(payload)
        update_id = str(update.update_id)
        mensaje = update.message
        if mensaje is not None and mensaje.text is not None:
            if not TelegramAdapter._es_privado(mensaje.chat):
                return None
            chat_id = str(mensaje.chat.id)
            usuario = str(mensaje.de.id) if mensaje.de is not None else chat_id
            return MensajeEntrante("telegram", chat_id, usuario, update_id, texto=mensaje.text)
        if mensaje is not None and mensaje.contact is not None and mensaje.de is not None:
            if not TelegramAdapter._es_privado(mensaje.chat):
                return None
            contacto = mensaje.contact
            # Solo vale el contacto propio: Telegram informa el `user_id` del dueño del contacto, y un
            # contacto reenviado de otra persona (o sin dueño) no prueba que el número sea del remitente.
            propio = contacto.user_id is not None and contacto.user_id == mensaje.de.id
            return MensajeEntrante(
                "telegram",
                str(mensaje.chat.id),
                str(mensaje.de.id),
                update_id,
                telefono_compartido=contacto.phone_number if propio else None,
            )
        boton = update.callback_query
        if boton is not None and boton.data is not None:
            origen = boton.message.chat if boton.message is not None else None
            if not TelegramAdapter._es_privado(origen):
                return None
            usuario = str(boton.de.id)
            chat_id = str(origen.id) if origen is not None else usuario
            return MensajeEntrante(
                "telegram", chat_id, usuario, update_id, callback_data=boton.data, callback_id=boton.id
            )
        return None
