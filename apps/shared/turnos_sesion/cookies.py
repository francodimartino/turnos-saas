"""Emisión y borrado de las cookies de sesión, y middleware de origen (CSRF) y de cookie a `Bearer`.

`MiddlewareOrigen` es solo la defensa de origen, para un servicio con su propia sesión en cookie (sin `Bearer`): ningún
método que escribe pasa sin `Origin` propio, ni siquiera con un `Authorization` explícito.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from http.cookies import CookieError, SimpleCookie
from typing import Literal, TypedDict, cast

from fastapi import Response
from turnos_proteccion_login import ConfigIp
from turnos_seguridad_http.rechazos import (
    MOTIVO_ORIGEN_AJENO,
    MOTIVO_ORIGEN_AUSENTE,
    emitir_rechazo_de_origen,
)
from turnos_supabase_proxy import TokensSesion

from .politica import GRANULARIDAD_USO_SEG, MarcaSesion, MotivoVencimiento, PoliticaSesion

_log = logging.getLogger("turnos_sesion.cookies")

RUTA_REFRESCO = "/auth"
VIDA_DISPOSITIVO_SEG = 90 * 24 * 3600

RUTA_INVITACION = "/auth/invitacion"
RUTA_RECUPERACION = "/"  # la exige el prefijo `__Host-`
VIDA_INVITACION_PENDIENTE_SEG = 900
_METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS"})


class _OpcionesCookie(TypedDict):
    httponly: bool
    secure: bool
    samesite: Literal["lax", "strict", "none"]


class CookiesSesion:
    """Las cookies de sesión de un backend: `<prefijo>_acceso` (todo el sitio), `<prefijo>_refresco` (`/auth`) y, con
    una política de duración, `<prefijo>_actividad` (todo el sitio): cuándo empezó la sesión y cuándo se usó por última
    vez.

    Hay una cuarta cookie, `<prefijo>_dispositivo` (path `/auth`, 90 días), que marca el navegador de quien ya entró con
    la contraseña correcta y le da un carril en la fila del login contra la fuerza bruta distribuida. Va firmada con la
    misma `clave` (con un contexto propio): rotarla invalida todos los dispositivos conocidos.

    Con `politica`, ninguna cookie vive más de lo que falta para el máximo absoluto de la sesión. `reloj` devuelve el
    epoch en segundos (se inyecta en los tests).
    """

    def __init__(
        self,
        prefijo: str,
        *,
        secure: bool,
        samesite: str,
        refresh_max_age: int,
        politica: PoliticaSesion | None = None,
        clave: str | None = None,
        reloj: Callable[[], float] = time.time,
    ):
        if politica is not None and not clave:
            raise ValueError("una sesión con política de duración necesita la clave que firma su cookie de actividad")
        # Clave propia de esta cookie, derivada con un contexto fijo: no se usa la clave configurada tal cual.
        self._clave = hmac.new((clave or "").encode(), b"sesion_actividad", hashlib.sha256).digest()
        # Cookie de dispositivo conocido: sin clave configurada (tests) es aleatoria y vale en este proceso.
        self._clave_dispositivo = (
            hmac.new(clave.encode(), b"dispositivo_conocido", hashlib.sha256).digest()
            if clave
            else secrets.token_bytes(32)
        )
        self.dispositivo = f"{prefijo}_dispositivo"
        self.acceso = f"{prefijo}_acceso"
        self.refresco = f"{prefijo}_refresco"
        self.actividad = f"{prefijo}_actividad"
        self.invitacion = f"{prefijo}_invitacion"
        # Clave propia de la cookie de la invitación canjeada: otro contexto, para que una cookie no valga por la otra.
        self._clave_invitacion = hmac.new((clave or "").encode(), b"sesion_invitacion", hashlib.sha256).digest()
        self._con_clave = bool(clave)
        # La sesión de una recuperación de contraseña a medias: nombre con `__Host-` (con `Secure`) y clave propios.
        self.recuperacion = f"__Host-{prefijo}_recuperacion" if secure else f"{prefijo}_recuperacion"
        self._clave_recuperacion = hmac.new((clave or "").encode(), b"sesion_recuperacion", hashlib.sha256).digest()
        self.politica = politica
        self.reloj = reloj
        self._refresh_max_age = refresh_max_age
        # La config del backend ya validó `samesite` al cargarse (solo lax/strict); acá solo se le da el tipo.
        self._opciones: _OpcionesCookie = {
            "httponly": True,
            "secure": secure,
            "samesite": cast(Literal["lax", "strict", "none"], samesite),
        }

    def _firma(self, marca: MarcaSesion) -> str:
        # El prefijo entra en lo firmado: una cookie de otro backend no vale aunque compartiera la clave.
        mensaje = f"{self.actividad}.{marca.serializar()}".encode()
        return hmac.new(self._clave, mensaje, hashlib.sha256).hexdigest()

    def _firmada(self, marca: MarcaSesion) -> str:
        return f"{marca.serializar()}.{self._firma(marca)}"

    def _leer(self, galleta: str) -> MarcaSesion | None:
        """La marca de una cookie firmada, o `None` si la firma falta, es inválida o la marca es ilegible."""
        marca_texto, separador, firma = galleta.rpartition(".")
        if not separador:
            return None
        marca = MarcaSesion.parsear(marca_texto, self.reloj())
        if marca is None or not hmac.compare_digest(firma.encode("latin-1", "replace"), self._firma(marca).encode()):
            return None
        return marca

    def evaluar(self, galleta: str | None) -> tuple[MarcaSesion | None, MotivoVencimiento | Literal["invalida"] | None]:
        """La marca de la cookie de actividad y por qué la sesión ya no vale (`None` si vale).

        Sin política siempre vale. Una cookie ausente es una sesión abierta antes de que existiera la política: vale y
        arranca su reloj en su próximo uso (marca `None`). Una cookie presente pero ilegible, o incoherente, no vale.
        """
        if self.politica is None or galleta is None:
            return None, None
        ahora = self.reloj()
        marca = self._leer(galleta)
        if marca is None:
            return None, "invalida"
        return marca, self.politica.motivo_de_vencimiento(marca, ahora)

    def marca_de(self, galleta: str | None) -> MarcaSesion | None:
        """La marca de la cookie de actividad, o `None` si falta o no es válida."""
        return self._leer(galleta) if galleta is not None else None

    def poner(self, respuesta: Response, tokens: TokensSesion, *, marca: MarcaSesion | None = None) -> None:
        """Pone las cookies de una sesión. `marca` es la de la sesión que se renueva; sin ella empieza una."""
        ahora = self.reloj()
        acceso_max_age = tokens.expires_in
        refresco_max_age = self._refresh_max_age
        if self.politica is not None:
            marca = (marca or MarcaSesion.nueva(ahora)).usada(ahora)
            restante = self.politica.restante_seg(marca, ahora)
            acceso_max_age = min(acceso_max_age, restante)
            refresco_max_age = min(refresco_max_age, restante)
            self.poner_actividad(respuesta, marca)
        respuesta.set_cookie(self.acceso, tokens.access_token, max_age=acceso_max_age, path="/", **self._opciones)
        respuesta.set_cookie(
            self.refresco,
            tokens.refresh_token,
            max_age=refresco_max_age,
            path=RUTA_REFRESCO,
            **self._opciones,
        )
        respuesta.headers["Cache-Control"] = "no-store"

    def poner_actividad(self, respuesta: Response, marca: MarcaSesion) -> None:
        if self.politica is None:
            return
        restante = self.politica.restante_seg(marca, self.reloj())
        respuesta.set_cookie(self.actividad, self._firmada(marca), max_age=restante, path="/", **self._opciones)

    def _sello_dispositivo(self, email: str, emitida: int) -> str:
        return hmac.new(self._clave_dispositivo, f"{emitida}|{email}".encode(), hashlib.sha256).hexdigest()

    def poner_dispositivo(self, respuesta: Response, email: str) -> None:
        """Marca este navegador como el de quien ya entró con la contraseña de `email`: `<emisión>.<HMAC>`, con la
        fecha de emisión y el email dentro de lo firmado. No se puede fabricar sin haber entrado y sobrevive a reinicios
        y a cambios de IP. Vence en el servidor a los 90 días. Solo da un carril en la fila del login (no autentica
        nada: la contraseña se valida igual); no se invalida al cambiar la contraseña, el límite es el vencimiento y la
        rotación de la clave."""
        emitida = int(self.reloj())
        respuesta.set_cookie(
            self.dispositivo,
            f"{emitida}.{self._sello_dispositivo(email, emitida)}",
            max_age=VIDA_DISPOSITIVO_SEG,
            path=RUTA_REFRESCO,
            **self._opciones,
        )

    def es_dispositivo_de(self, galleta: str | None, email: str) -> bool:
        """`True` solo si la cookie es nuestra, de este email y no venció; cualquier valor raro es "sin cookie"."""
        if not galleta:
            return False
        emision, separador, firma = galleta.partition(".")
        if not separador or not emision.isascii() or not emision.isdigit() or len(emision) > 12:
            return False
        emitida = int(emision)
        edad = self.reloj() - emitida
        if edad < -60 or edad > VIDA_DISPOSITIVO_SEG:
            return False
        esperada = self._sello_dispositivo(email, emitida).encode()
        return hmac.compare_digest(firma.encode("utf-8", "replace"), esperada)

    def _huella_enlace(self, enlace: str, clave: bytes) -> str:
        return hmac.new(clave, b"enlace:" + enlace.encode(), hashlib.sha256).hexdigest()[:32]

    def poner_invitacion_pendiente(self, respuesta: Response, tokens: TokensSesion, enlace: str) -> bool:
        """Guarda la sesión de una invitación ya canjeada cuya contraseña inicial no se pudo definir, para reintentar
        sin gastar otro enlace. Cookie HttpOnly, firmada y de vida corta, solo para `/auth/invitacion`. Sin clave de
        firma no guarda nada y devuelve `False`. Queda atada al `enlace` (el `token_hash` del pedido): solo vale para
        reintentar con ese mismo enlace, nunca para el de otra persona en el mismo navegador."""
        return self._poner_pendiente(
            respuesta, self.invitacion, RUTA_INVITACION, self._clave_invitacion, tokens, enlace
        )

    def poner_recuperacion_pendiente(self, respuesta: Response, tokens: TokensSesion, enlace: str) -> bool:
        """Lo mismo para una recuperación de contraseña cuyo enlace ya se canjeó y que no se pudo terminar (falta el
        segundo factor, la contraseña se rechazó o el proveedor no respondió)."""
        return self._poner_pendiente(
            respuesta, self.recuperacion, RUTA_RECUPERACION, self._clave_recuperacion, tokens, enlace
        )

    def _poner_pendiente(
        self, respuesta: Response, nombre: str, ruta: str, clave: bytes, tokens: TokensSesion, enlace: str
    ) -> bool:
        if not self._con_clave:
            return False
        vence = int(self.reloj()) + VIDA_INVITACION_PENDIENTE_SEG
        cuerpo = json.dumps(
            {
                "a": tokens.access_token,
                "r": tokens.refresh_token,
                "e": tokens.expires_in,
                "v": vence,
                "h": self._huella_enlace(enlace, clave),
            },
            separators=(",", ":"),
        ).encode()
        texto = base64.urlsafe_b64encode(cuerpo).decode()
        firma = hmac.new(clave, texto.encode(), hashlib.sha256).hexdigest()
        respuesta.set_cookie(
            nombre,
            f"{texto}.{firma}",
            max_age=VIDA_INVITACION_PENDIENTE_SEG,
            path=ruta,
            **self._opciones,
        )
        respuesta.headers["Cache-Control"] = "no-store"
        return True

    def invitacion_pendiente(self, galleta: str | None, enlace: str) -> TokensSesion | None:
        """La sesión guardada por `poner_invitacion_pendiente`, o `None` si falta, está vencida, no es auténtica o es
        de otro enlace."""
        return self._leer_pendiente(self._clave_invitacion, galleta, enlace)

    def recuperacion_pendiente(self, galleta: str | None, enlace: str) -> TokensSesion | None:
        """La sesión guardada por `poner_recuperacion_pendiente`, con las mismas condiciones."""
        return self._leer_pendiente(self._clave_recuperacion, galleta, enlace)

    def _leer_pendiente(self, clave: bytes, galleta: str | None, enlace: str) -> TokensSesion | None:
        if not galleta or not self._con_clave:
            return None
        texto, separador, firma = galleta.rpartition(".")
        if not separador:
            return None
        esperada = hmac.new(clave, texto.encode("latin-1", "replace"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(firma.encode("latin-1", "replace"), esperada.encode()):
            return None
        try:
            datos = json.loads(base64.urlsafe_b64decode(texto.encode("latin-1")))
            acceso, refresco, expira, vence, huella = datos["a"], datos["r"], datos["e"], datos["v"], datos["h"]
        except (ValueError, KeyError, TypeError):
            return None
        if not (isinstance(acceso, str) and isinstance(refresco, str) and isinstance(expira, int) and expira > 0):
            return None
        if not isinstance(vence, int) or isinstance(vence, bool) or vence < self.reloj():
            return None
        if not isinstance(huella, str) or not hmac.compare_digest(
            huella.encode(), self._huella_enlace(enlace, clave).encode()
        ):
            return None
        return TokensSesion(acceso, refresco, expira)

    def borrar_recuperacion_pendiente(self, respuesta: Response) -> None:
        respuesta.delete_cookie(self.recuperacion, path=RUTA_RECUPERACION, **self._opciones)

    def borrar_invitacion_pendiente(self, respuesta: Response) -> None:
        respuesta.delete_cookie(self.invitacion, path=RUTA_INVITACION, **self._opciones)

    def borrar(self, respuesta: Response) -> None:
        respuesta.delete_cookie(self.acceso, path="/", **self._opciones)
        respuesta.delete_cookie(self.refresco, path=RUTA_REFRESCO, **self._opciones)
        respuesta.delete_cookie(self.actividad, path="/", **self._opciones)
        respuesta.headers["Cache-Control"] = "no-store"


def _cookies(headers: list[tuple[bytes, bytes]]) -> dict[str, str]:
    jar: SimpleCookie = SimpleCookie()
    for nombre, valor in headers:
        if nombre == b"cookie":
            try:
                jar.load(valor.decode("latin-1"))
            except CookieError:
                continue
    return {k: m.value for k, m in jar.items()}


class MiddlewareOrigen:
    """ASGI puro: todo método que escribe exige un `Origin` igual al permitido (403 `origen_no_permitido`).

    No toca las cookies ni los headers. A diferencia de `MiddlewareSesionCookie`, un `Authorization` explícito no exime
    del chequeo: el servicio no usa `Bearer`, así que ese header no sale de ningún cliente legítimo.
    """

    def __init__(self, app, *, origen_permitido: str, config_ip: ConfigIp | None = None):
        self.app = app
        self._origen = origen_permitido.encode("latin-1")
        self._config_ip = config_ip

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in _METODOS_SEGUROS:
            origen = next((v for n, v in scope["headers"] if n == b"origin"), None)
            if origen != self._origen:
                motivo = MOTIVO_ORIGEN_AUSENTE if origen is None else MOTIVO_ORIGEN_AJENO
                emitir_rechazo_de_origen(scope, motivo, self._config_ip)
                await _rechazar_origen(send)
                return
        await self.app(scope, receive, send)


# Rutas que se resuelven solas aunque la sesión esté vencida: entrar, renovar (decide con su propia cookie) y salir.
_RUTAS_EXENTAS_DE_POLITICA = frozenset({"/auth/login", "/auth/refrescar", "/auth/logout"})
AlVencer = Callable[[str], Awaitable[None]]


def cerrar_al_vencer(cliente, verificador) -> AlVencer:
    """El `al_vencer` de los backends: anota la sesión en las revocadas (su access, usado como Bearer, deja de valer
    aunque no haya vencido) y la cierra en Supabase. Un access ya vencido no se puede verificar ni hace falta."""

    async def al_vencer(acceso: str) -> None:
        try:
            verificador.revocar(verificador.verificar(acceso))
        except Exception:  # noqa: BLE001 - vencido o ilegible: no hay sesión que anotar
            _log.debug("sesion_vencida_sin_anotar")
        await cliente.cerrar_sesion(acceso)

    return al_vencer


class MiddlewareSesionCookie:
    """ASGI puro: comprobación de origen (CSRF) e inyección del access token de la cookie como Bearer.

    Con `cookies` que tienen política de duración, una sesión que entra por cookie y venció (inactividad o máximo, o sin
    marca de actividad) recibe 401 `no_autenticado`, se borran sus cookies y se llama a `al_vencer(access_token)` para
    invalidar la sesión en el proveedor (de mejor esfuerzo). Una sesión vigente renueva su último uso, como mucho una
    vez por minuto. Un `Authorization` explícito no depende de la cookie y no pasa por la política.

    El 403 por origen emite `acceso_denegado` (`turnos_seguridad_http.rechazos`); la sesión vencida no: es el
    desenlace normal de una pestaña abierta y no un intento de acceso.
    """

    def __init__(
        self,
        app,
        *,
        origen_permitido: str,
        cookie_acceso: str,
        cookies: CookiesSesion | None = None,
        al_vencer: AlVencer | None = None,
        config_ip: ConfigIp | None = None,
    ):
        self.app = app
        self._config_ip = config_ip
        self._origen = origen_permitido.encode("latin-1")
        self._cookie_acceso = cookie_acceso
        self._cookies = cookies if cookies is not None and cookies.politica is not None else None
        self._al_vencer = al_vencer

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers: list[tuple[bytes, bytes]] = list(scope["headers"])
        nombres = {n for n, _ in headers}
        con_auth_explicita = b"authorization" in nombres

        if scope["method"] not in _METODOS_SEGUROS and not con_auth_explicita:
            origen = next((v for n, v in headers if n == b"origin"), None)
            if origen != self._origen:
                motivo_origen = MOTIVO_ORIGEN_AUSENTE if origen is None else MOTIVO_ORIGEN_AJENO
                emitir_rechazo_de_origen(scope, motivo_origen, self._config_ip)
                await _rechazar_origen(send)
                return

        if not con_auth_explicita:
            jar = _cookies(headers)
            acceso = jar.get(self._cookie_acceso)
            if acceso:
                try:
                    valor = b"Bearer " + acceso.encode("latin-1")
                except UnicodeEncodeError:
                    valor = None
                if valor is not None:
                    scope = {**scope, "headers": [*headers, (b"authorization", valor)]}
                    cookies = self._cookies
                    if cookies is not None and scope["path"] not in _RUTAS_EXENTAS_DE_POLITICA:
                        marca, motivo = cookies.evaluar(jar.get(cookies.actividad))
                        if motivo is not None:
                            await self._rechazar_vencida(send, cookies, acceso, motivo)
                            return
                        send = self._renovando_uso(send, cookies, marca)
        await self.app(scope, receive, send)

    async def _rechazar_vencida(self, send, cookies: CookiesSesion, acceso: str, motivo: str) -> None:
        _log.info("sesion_vencida", extra={"motivo": motivo})
        if self._al_vencer is not None:
            try:
                await self._al_vencer(acceso)
            except Exception:  # noqa: BLE001 - invalidar en el proveedor es de mejor esfuerzo, el 401 sale igual
                _log.warning("sesion_vencida_sin_invalidar", extra={"motivo": motivo})
        respuesta = respuesta_sesion_vencida(cookies)
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [(n.lower(), v) for n, v in respuesta.raw_headers],
            }
        )
        await send({"type": "http.response.body", "body": respuesta.body})

    def _renovando_uso(self, send, cookies: CookiesSesion, marca: MarcaSesion | None):
        """`send` que agrega la cookie de actividad con el uso de ahora, salvo que la respuesta ya la escriba o sea un
        error (un pedido rechazado no cuenta como uso).

        Sin marca (sesión abierta antes de la política) empieza una ahora; con marca, la renueva a lo sumo una vez por
        `GRANULARIDAD_USO_SEG`."""
        ahora = cookies.reloj()
        if marca is not None and ahora - marca.ultimo_uso < GRANULARIDAD_USO_SEG:
            return send
        marca = MarcaSesion.nueva(ahora) if marca is None else marca
        nombre = f"{cookies.actividad}=".encode("latin-1")

        async def con_uso(mensaje) -> None:
            if mensaje["type"] == "http.response.start" and mensaje["status"] < 400:
                cabeceras = list(mensaje.get("headers", []))
                escribe = any(n.lower() == b"set-cookie" and v.startswith(nombre) for n, v in cabeceras)
                if not escribe:
                    nueva = Response()
                    cookies.poner_actividad(nueva, marca.usada(ahora))
                    cabeceras.append((b"set-cookie", nueva.headers["set-cookie"].encode("latin-1")))
                    mensaje = {**mensaje, "headers": cabeceras}
            await send(mensaje)

        return con_uso


def respuesta_sesion_vencida(cookies: CookiesSesion) -> Response:
    """El 401 de una sesión vencida: el mismo `no_autenticado` de siempre, con las cookies de sesión borradas."""
    cuerpo = json.dumps({"detail": {"codigo": "no_autenticado", "mensaje": "Sesión inválida o expirada"}}).encode()
    respuesta = Response(content=cuerpo, status_code=401, media_type="application/json")
    cookies.borrar(respuesta)
    return respuesta


async def _rechazar_origen(send) -> None:
    cuerpo = json.dumps({"detail": {"codigo": "origen_no_permitido", "mensaje": "Origen no permitido"}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 403,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(cuerpo)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": cuerpo})
