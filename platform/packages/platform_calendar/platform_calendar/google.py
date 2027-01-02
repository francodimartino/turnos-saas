"""Implementación sobre Google Calendar API v3 y OAuth2, con `httpx` inyectable (sin SDK).

Toda respuesta de Google se valida contra un esquema antes de usarse (`respuestas`): una respuesta ilegible, enorme o
de otra forma es un `ErrorOAuth` o un `ErrorCalendar`, nunca una excepción suelta."""

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from platform_secrets import AccesoSecretoDenegado, ErrorSecretos, Secreto
from platform_secrets.interfaz import AlmacenSecretos

from platform_calendar.config import ConfigGoogle
from platform_calendar.errores import (
    ErrorApiCalendar,
    ErrorCalendar,
    ErrorConexionEliminada,
    ErrorConfiguracionCalendar,
    ErrorEstadoOAuth,
    ErrorLecturaIntegracion,
    ErrorOAuth,
    ErrorRedCalendar,
    ErrorTokenVencido,
)
from platform_calendar.interfaz import (
    AccionSync,
    EstadoOAuth,
    EventoCalendario,
    EventoNoLimpiado,
    ResultadoSync,
    ServicioCalendario,
    TextoNeutro,
)
from platform_calendar.respuestas import (
    RespuestaEvento,
    RespuestaIlegible,
    RespuestaToken,
    cuenta_de_google,
    leer_evento,
    leer_token,
)

URL_AUTORIZACION = "https://accounts.google.com/o/oauth2/v2/auth"
URL_TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105 - URL pública del endpoint, no un secreto
URL_REVOCACION = "https://oauth2.googleapis.com/revoke"
URL_EVENTOS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
# `openid` solo para saber qué cuenta de Google dio el permiso (su `sub`); no da acceso a datos del perfil.
SCOPE_EVENTOS = "https://www.googleapis.com/auth/calendar.events"
SCOPE = "openid " + SCOPE_EVENTOS
METODO_PKCE = "S256"
ZONA_HORARIA = "America/Argentina/Buenos_Aires"
VIGENCIA_STATE_SEG = 600
MARGEN_TOKEN_SEG = 60
TIPO_INTEGRACION = "google_calendar"

_MOTIVO_POR_STATUS = {
    401: "token_vencido",
    403: "sin_permiso",
}


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def _desb64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


class CalendarioGoogle(ServicioCalendario):
    def __init__(
        self,
        config: ConfigGoogle,
        almacen: AlmacenSecretos,
        http: httpx.AsyncClient,
        reloj: Callable[[], float] = time.time,
        cache_tokens: dict[uuid.UUID, tuple[Secreto, float]] | None = None,
    ) -> None:
        self._config = config
        self._almacen = almacen
        self._http = http
        self._reloj = reloj
        # Caché de tokens de acceso por integración. Si el llamador pasa un dict, se comparte entre instancias
        # (un servicio por operación, una caché por proceso); sin dict, la caché vive lo que viva esta instancia.
        self._tokens: dict[uuid.UUID, tuple[Secreto, float]] = {} if cache_tokens is None else cache_tokens

    # --- OAuth ---------------------------------------------------------------------------------------------

    def _exigir_clave(self) -> bytes:
        if self._config.state_secret is None:
            raise ErrorConfiguracionCalendar(
                "falta CALENDAR_OAUTH_STATE_SECRET: esta instancia no puede iniciar ni completar OAuth"
            )
        return self._config.state_secret

    def _firmar(self, cuerpo: str) -> str:
        return _b64(hmac.new(self._exigir_clave(), cuerpo.encode(), hashlib.sha256).digest())

    def _state(self, tenant_id: uuid.UUID, professional_id: uuid.UUID, user_id: uuid.UUID) -> str:
        carga = {
            "t": str(tenant_id),
            "p": str(professional_id),
            "u": str(user_id),
            "exp": self._reloj() + VIGENCIA_STATE_SEG,
            "n": secrets.token_hex(16),
            "k": METODO_PKCE,  # el state se emitió con PKCE: sin esta marca no hay verifier que derivar
        }
        cuerpo = _b64(json.dumps(carga, separators=(",", ":")).encode())
        return cuerpo + "." + self._firmar(cuerpo)

    def _verifier(self, nonce: str) -> str:
        """`code_verifier` de PKCE (RFC 7636) del state con ese nonce: 43 caracteres base64url.

        Se deriva con HMAC de la clave del `state` y el nonce, así que queda atado al `state` de un solo uso, no se
        guarda en ningún lado ni viaja al navegador (solo va su hash, el `code_challenge`), y dos `state` nunca
        comparten verifier.
        """
        return _b64(hmac.new(self._exigir_clave(), b"pkce:" + nonce.encode(), hashlib.sha256).digest())

    def url_autorizacion(self, tenant_id: uuid.UUID, professional_id: uuid.UUID, user_id: uuid.UUID) -> str:
        state = self._state(tenant_id, professional_id, user_id)
        verifier = self._verifier(self.verificar_state(state).nonce)
        params = {
            "client_id": self._config.client_id,
            "redirect_uri": self._config.redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            # `select_account`: quien ya tiene un calendario conectado puede elegir otra cuenta de Google.
            "prompt": "select_account consent",
            "state": state,
            "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": METODO_PKCE,
        }
        return URL_AUTORIZACION + "?" + urlencode(params)

    def verificar_state(self, state: str) -> EstadoOAuth:
        self._firmar("")  # sin state_secret falla con ErrorConfiguracionCalendar, no como un state inválido
        try:
            cuerpo, firma = state.split(".")
            if not hmac.compare_digest(firma, self._firmar(cuerpo)):
                raise ValueError("firma")
            carga = json.loads(_desb64(cuerpo))
            if float(carga["exp"]) < self._reloj():
                raise ValueError("vencido")
            nonce = carga["n"]
            if not isinstance(nonce, str) or not nonce:
                raise ValueError("nonce")
            if carga["k"] != METODO_PKCE:
                raise ValueError("pkce")
            return EstadoOAuth(
                uuid.UUID(carga["t"]), uuid.UUID(carga["p"]), uuid.UUID(carga["u"]), nonce, float(carga["exp"])
            )
        except Exception:
            raise ErrorEstadoOAuth("state inválido o vencido") from None

    async def _pedir_token(self, datos: dict[str, str]) -> RespuestaToken:
        enviado = {**datos, "client_id": self._config.client_id, "client_secret": self._config.client_secret}
        try:
            resp = await self._http.post(URL_TOKEN, data=enviado)
        except httpx.HTTPError:
            raise ErrorRedCalendar("no se pudo contactar a Google") from None
        if resp.status_code == 200:
            try:
                return leer_token(resp)
            except RespuestaIlegible as error:
                raise ErrorOAuth(str(error)) from None
        if datos["grant_type"] == "refresh_token" and resp.status_code in (400, 401):
            raise ErrorTokenVencido("el refresh_token ya no es válido: hay que reconectar Google")
        raise ErrorOAuth(f"Google rechazó el pedido de token ({resp.status_code})")

    async def completar_autorizacion(
        self, code: str, state: str, tenant_id_esperado: uuid.UUID, user_id_esperado: uuid.UUID
    ) -> uuid.UUID:
        estado = self.verificar_state(state)
        if estado.tenant_id != tenant_id_esperado or estado.user_id != user_id_esperado:
            raise ErrorEstadoOAuth("state inválido o vencido")
        resp = await self._pedir_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._config.redirect_uri,
                "code_verifier": self._verifier(estado.nonce),
            }
        )
        # La persona puede no conceder el calendario y seguir: ese permiso no sirve y no reemplaza nada. Sin `scope` en
        # la respuesta vale la norma de OAuth (RFC 6749 §5.1: se omite solo si se concedió lo pedido); se eligió así
        # porque no se da por asegurado que Google lo mande siempre. El permiso recién dado no se revoca: en Google la
        # revocación alcanza a todo lo que esa cuenta concedió, y cortaría la conexión vigente si es la misma.
        if resp.scope is not None and SCOPE_EVENTOS not in resp.scope.split():
            raise ErrorOAuth("Google no concedió el acceso a los eventos del calendario")
        refresh = resp.refresh_token
        if not refresh:
            raise ErrorOAuth("Google no entregó refresh_token (reconectar con consentimiento)")
        config = {"calendar_id": "primary"}
        cuenta = cuenta_de_google(resp.id_token, self._config.client_id)
        if cuenta is not None:
            config["cuenta_google"] = cuenta
        return await self._almacen.guardar_profesional(
            estado.professional_id,
            config,
            Secreto(json.dumps({"refresh_token": refresh})),
            TIPO_INTEGRACION,
        )

    def descartar_token(self, integration_id: uuid.UUID) -> None:
        self._tokens.pop(integration_id, None)

    async def credencial_de_renovacion_de(self, integration_id: uuid.UUID) -> Secreto | None:
        try:
            secreto = await self._almacen.obtener(integration_id)
        except AccesoSecretoDenegado:
            return None
        if secreto is None:
            return None
        try:
            refresh = json.loads(secreto.revelar())["refresh_token"]
        except Exception:
            return None
        return Secreto(refresh) if isinstance(refresh, str) and refresh else None

    async def revocar_credencial(self, refresh_token: Secreto) -> None:
        try:
            resp = await self._http.post(URL_REVOCACION, data={"token": refresh_token.revelar()})
        except httpx.HTTPError:
            raise ErrorRedCalendar("no se pudo contactar a Google") from None
        if resp.status_code != 200:
            raise ErrorApiCalendar(resp.status_code)

    async def token_de_acceso(self, integration_id: uuid.UUID) -> Secreto:
        en_cache = self._tokens.get(integration_id)
        if en_cache is not None and en_cache[1] > self._reloj():
            return en_cache[0]
        try:
            secreto = await self._almacen.obtener(integration_id)
        except AccesoSecretoDenegado:
            raise ErrorConexionEliminada("la integración de calendario no existe") from None
        except ErrorSecretos:  # la base falló: no sabemos si existe, no se la da por eliminada
            raise ErrorLecturaIntegracion("no se pudo leer la integración de calendario") from None
        if secreto is None:
            raise ErrorConexionEliminada("la integración de calendario no tiene credenciales")
        try:
            refresh = json.loads(secreto.revelar())["refresh_token"]
        except Exception:
            raise ErrorConexionEliminada("credenciales de calendario ilegibles") from None
        try:
            resp = await self._pedir_token({"grant_type": "refresh_token", "refresh_token": refresh})
        except ErrorTokenVencido:
            self.descartar_token(integration_id)  # revocada (invalid_grant): no queda ningún token vivo en la caché
            raise
        if not resp.access_token:
            raise ErrorOAuth("Google no entregó access_token")
        acceso = Secreto(resp.access_token)
        self._tokens[integration_id] = (acceso, self._reloj() + float(resp.expires_in) - MARGEN_TOKEN_SEG)
        return acceso

    # --- Eventos -------------------------------------------------------------------------------------------

    async def _evento(
        self, integration_id: uuid.UUID, metodo: str, event_id: str | None = None, cuerpo: dict[str, Any] | None = None
    ) -> RespuestaEvento:
        token = await self.token_de_acceso(integration_id)
        url = URL_EVENTOS + ("/" + quote(event_id, safe="") if event_id else "")
        try:
            resp = await self._http.request(
                metodo, url, json=cuerpo, headers={"Authorization": "Bearer " + token.revelar()}
            )
        except httpx.HTTPError:
            raise ErrorRedCalendar("no se pudo contactar a Google") from None
        if resp.status_code == 401:
            self.descartar_token(integration_id)  # el token cacheado ya no vale: el próximo pedido pide otro
        if not resp.is_success:
            # Cualquier cosa que no sea un 2xx (también una redirección, que no se sigue) es un error de la API.
            raise ErrorApiCalendar(resp.status_code)
        try:
            return leer_evento(resp)
        except RespuestaIlegible as error:
            raise ErrorCalendar(str(error)) from None

    @staticmethod
    def _cuerpo_evento(e: EventoCalendario) -> dict[str, Any]:
        if e.inicio.tzinfo is None or e.fin.tzinfo is None:
            raise ValueError("inicio y fin deben tener zona horaria")
        return {
            "summary": e.titulo,
            "description": e.descripcion,
            "start": {"dateTime": e.inicio.isoformat(), "timeZone": ZONA_HORARIA},
            "end": {"dateTime": e.fin.isoformat(), "timeZone": ZONA_HORARIA},
        }

    async def _crear(self, integration_id: uuid.UUID, evento: EventoCalendario) -> str:
        cuerpo = self._cuerpo_evento(evento)
        if evento.id_a_crear:
            try:
                await self._evento(integration_id, "POST", cuerpo={**cuerpo, "id": evento.id_a_crear})
            except ErrorApiCalendar as e:
                if e.status != 409:
                    raise
                # ya existe: una creación anterior con este mismo id llegó a Google. Se deja al día, sin duplicarlo.
                await self._evento(integration_id, "PUT", evento.id_a_crear, cuerpo)
            return evento.id_a_crear
        resp = await self._evento(integration_id, "POST", cuerpo=cuerpo)
        event_id = resp.id
        if not event_id:
            raise ErrorCalendar("Google no devolvió el id del evento")
        return event_id

    async def borrar_evento(self, integration_id: uuid.UUID, event_id: str) -> None:
        try:
            await self._evento(integration_id, "DELETE", event_id)
        except ErrorApiCalendar as e:
            if e.status not in (404, 410):
                raise

    async def sincronizar_evento(self, profesional_id: uuid.UUID, evento: EventoCalendario) -> ResultadoSync:
        integ = await self._almacen.buscar(TIPO_INTEGRACION, profesional_id)
        if integ is None:
            return ResultadoSync(AccionSync.SIN_CONEXION, evento.id_externo)
        if evento.id_externo:
            await self._evento(integ, "PUT", evento.id_externo, self._cuerpo_evento(evento))
            return ResultadoSync(AccionSync.ACTUALIZADO, evento.id_externo)
        return ResultadoSync(AccionSync.CREADO, await self._crear(integ, evento))

    async def retirar_evento(self, profesional_id: uuid.UUID, id_externo: str | None) -> ResultadoSync:
        if not id_externo:
            return ResultadoSync(AccionSync.IGNORADO, None)
        integ = await self._almacen.buscar(TIPO_INTEGRACION, profesional_id)
        if integ is None:
            return ResultadoSync(AccionSync.SIN_CONEXION, id_externo)
        await self.borrar_evento(integ, id_externo)
        return ResultadoSync(AccionSync.BORRADO, None)

    async def anonimizar_eventos(
        self, pares: list[tuple[uuid.UUID, str]], texto: TextoNeutro
    ) -> list[EventoNoLimpiado]:
        fallidos: list[EventoNoLimpiado] = []
        anonimo = {"summary": texto.titulo, "description": texto.descripcion, "attendees": []}
        for integration_id, event_id in pares:
            try:
                await self._evento(integration_id, "PATCH", event_id, anonimo)
            except ErrorTokenVencido:
                motivo = "token_vencido"
            except ErrorConexionEliminada:
                motivo = "conexion_eliminada"
            except ErrorApiCalendar as e:
                if e.status in (404, 410):
                    continue  # el evento no existe (nunca llegó a crearse o ya se borró): no hay nada que limpiar
                motivo = _MOTIVO_POR_STATUS.get(e.status, "error_api")
            except ErrorRedCalendar:
                motivo = "error_red"
            except Exception:
                motivo = "error_inesperado"
            else:
                continue
            fallidos.append(EventoNoLimpiado(integration_id, event_id, motivo))
        return fallidos
