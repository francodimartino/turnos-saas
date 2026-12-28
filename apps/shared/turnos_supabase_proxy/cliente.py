"""Proxy de Supabase Auth (GoTrue REST) para login, MFA TOTP, invitación y logout (ARCHITECTURE.md §3.1.5).

El navegador nunca habla con Supabase: lo hace este cliente, con la **anon key** (nunca la service_role) y, cuando
la operación es de un usuario, con su access token. Se inyecta en la app (`crear_app(cliente_auth=...)`) para
probar con respuestas simuladas.

Los errores de Supabase se traducen a errores propios con mensajes genéricos: el cuerpo de la respuesta (que puede
traer el email del usuario o detalles internos) no se propaga ni se loguea.
"""

import base64
import hashlib
import logging
import re
import time
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from turnos_seguridad_http import transporte_seguro_para

_log = logging.getLogger("turnos_supabase_proxy.cliente")
_EXPIRADO = (400, 401, 403, 422)


VIGENCIA_CANJE_SEG = 600  # cuánto se puede reintentar una invitación cuya contraseña se rechazó
MAX_CANJES_PENDIENTES = 500
LARGO_MAXIMO_BYTES_BCRYPT = 72  # bcrypt (el hash de Supabase Auth) rechaza o corta lo que pase de acá


def para_gotrue(contrasena: str) -> str:
    """La contraseña tal como se manda a Supabase Auth.

    bcrypt solo admite 72 bytes: una frase larga con `ñ` o acentos los pasa con facilidad. En vez de rechazarla, la que
    pasa del límite se reduce de forma determinista (SHA-256 de su forma NFC, en base64 URL): el mismo texto da siempre
    lo mismo, en el login, en el cambio y en la invitación, y mantiene toda su entropía. La que entra en 72 bytes
    viaja sin cambios, así que las contraseñas ya creadas siguen valiendo."""
    if len(contrasena.encode()) <= LARGO_MAXIMO_BYTES_BCRYPT:
        return contrasena
    huella = hashlib.sha256(unicodedata.normalize("NFC", contrasena).encode()).digest()
    return "x1." + base64.urlsafe_b64encode(huella).decode().rstrip("=")


def _qr_como_data_uri(qr: str) -> str:
    """Supabase devuelve el QR como SVG crudo, que un `<img src>` no dibuja: se lo pasa a data URI."""
    if qr.lstrip().lower().startswith("data:"):
        return qr
    return "data:image/svg+xml;charset=utf-8," + quote(qr.strip(), safe="/")


class ErrorSupabaseAuth(Exception):
    """Base: lleva el status HTTP y el código con que se responde al navegador."""

    status_http = 502
    codigo = "auth_no_disponible"
    mensaje = "El servicio de autenticación no está disponible"

    def __init__(self, mensaje: str | None = None):
        super().__init__(mensaje or self.mensaje)
        if mensaje is not None:
            self.mensaje = mensaje


class CredencialesInvalidas(ErrorSupabaseAuth):
    status_http = 401
    codigo = "credenciales_invalidas"
    mensaje = "Email o contraseña incorrectos"


class SesionExpirada(ErrorSupabaseAuth):
    status_http = 401
    codigo = "no_autenticado"
    mensaje = "Sesión inválida o expirada"


class CodigoMFAInvalido(ErrorSupabaseAuth):
    status_http = 401
    codigo = "codigo_mfa_invalido"
    mensaje = "El código de verificación es incorrecto o venció"


class InvitacionInvalida(ErrorSupabaseAuth):
    status_http = 400
    codigo = "invitacion_invalida"
    mensaje = "La invitación es inválida o venció"


class ContrasenaDebil(ErrorSupabaseAuth):
    status_http = 422
    codigo = "contrasena_debil"
    mensaje = "La contraseña no cumple los requisitos de seguridad"


class SolicitudRechazada(ErrorSupabaseAuth):
    status_http = 400
    codigo = "solicitud_rechazada"
    mensaje = "No se pudo completar la operación"


class LimiteExcedido(ErrorSupabaseAuth):
    status_http = 429
    codigo = "demasiados_intentos"
    mensaje = "Demasiados intentos: esperá un momento y probá de nuevo"


class MFAYaConfigurada(ErrorSupabaseAuth):
    """Enrolar otro factor desde una sesión aal1 cuando ya hay uno verificado: hay que pasar antes por aal2."""

    status_http = 403
    codigo = "mfa_ya_configurada"
    mensaje = "Ya tenés un factor de verificación: confirmá tu código antes de agregar otro"


class MismaContrasena(ErrorSupabaseAuth):
    status_http = 422
    codigo = "contrasena_igual_a_la_actual"
    mensaje = "La contraseña nueva tiene que ser distinta de la actual"


class SesionesNoCerradas(ErrorSupabaseAuth):
    """El cambio se hizo pero no se pudieron cerrar las demás sesiones: hay que repetir el pedido o cerrarlas."""

    status_http = 502
    codigo = "sesiones_no_cerradas"
    mensaje = "Se cambió la contraseña pero no pudimos cerrar tus otras sesiones. Probá de nuevo en unos minutos."


class AuthNoDisponible(ErrorSupabaseAuth):
    status_http = 502


@dataclass(frozen=True)
class TokensSesion:
    """Sesión emitida por Supabase. Los tokens no aparecen en `repr` (ni en logs ni en trazas de Sentry)."""

    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int
    factores_verificados: tuple[str, ...] = ()


@dataclass(frozen=True)
class EnrolamientoTOTP:
    factor_id: str
    qr_code: str = field(repr=False)
    secret: str = field(repr=False)
    uri: str = field(repr=False)


def _uuid_texto(valor: str) -> str:
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError:
        raise SolicitudRechazada("El identificador del factor no es válido") from None


def _json(r: httpx.Response) -> dict[str, Any]:
    try:
        cuerpo = r.json()
    except ValueError:
        raise AuthNoDisponible() from None
    if not isinstance(cuerpo, dict):
        raise AuthNoDisponible()
    return cuerpo


def _codigo_error(r: httpx.Response) -> str:
    """`error_code` de GoTrue si lo hay (sirve para distinguir, nunca se devuelve ni se loguea el cuerpo)."""
    try:
        cuerpo = r.json()
    except ValueError:
        return ""
    if isinstance(cuerpo, dict):
        return str(cuerpo.get("error_code") or cuerpo.get("error") or "")
    return ""


def _factores_totp_verificados(usuario: Any) -> tuple[str, ...]:
    factores = usuario.get("factors") if isinstance(usuario, dict) else None
    return tuple(
        str(f["id"])
        for f in (factores or [])
        if isinstance(f, dict)
        and f.get("factor_type") == "totp"
        and f.get("status") == "verified"
        and isinstance(f.get("id"), str)
    )


def _email_del_usuario(r: httpx.Response) -> str | None:
    usuario = _json(r).get("user")
    email = usuario.get("email") if isinstance(usuario, dict) else None
    return email if isinstance(email, str) and "@" in email else None


def _sesion(r: httpx.Response) -> TokensSesion:
    cuerpo = _json(r)
    acceso, refresco, expira = cuerpo.get("access_token"), cuerpo.get("refresh_token"), cuerpo.get("expires_in")
    if not isinstance(acceso, str) or not acceso or not isinstance(refresco, str) or not refresco:
        raise AuthNoDisponible()
    if not isinstance(expira, int) or isinstance(expira, bool) or expira <= 0:
        raise AuthNoDisponible()
    verificados = _factores_totp_verificados(cuerpo.get("user"))
    return TokensSesion(acceso, refresco, expira, verificados)


class ClienteSupabaseAuth:
    """Cliente mínimo de GoTrue. `http` es opcional (inyectable en tests); sin él cada llamada abre uno propio."""

    def __init__(self, base_url: str, anon_key: str, *, http: httpx.AsyncClient | None = None, timeout: float = 10.0):
        if not base_url or not anon_key:
            raise ValueError("Se necesitan la URL de Supabase y la anon key")
        self._base = base_url.rstrip("/") + "/auth/v1"
        self._anon = anon_key
        self._http = http
        self._timeout = timeout
        # Canjes de invitación con la contraseña rechazada, para reintentar (ver `aceptar_invitacion`).
        self._canjes: dict[str, tuple[float, tuple[TokensSesion, str | None]]] = {}
        # Se arma acá, una sola vez: una URL de loopback en producción falla al arrancar y no en cada pedido.
        self._transporte = transporte_seguro_para(self._base) if http is None else None

    @classmethod
    def desde_config(cls, config: Any, **kwargs: Any) -> "ClienteSupabaseAuth":
        return cls(config.supabase_url, config.supabase_anon_key, **kwargs)

    async def _llamar(
        self,
        metodo: str,
        ruta: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        access_token: str | None = None,
    ) -> httpx.Response:
        headers = {"apikey": self._anon, "Authorization": f"Bearer {access_token or self._anon}"}
        url = self._base + ruta
        try:
            if self._http is not None:
                r = await self._http.request(metodo, url, json=json, params=params, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=self._timeout, transport=self._transporte) as http:
                    r = await http.request(metodo, url, json=json, params=params, headers=headers)
        except httpx.HTTPError:
            raise AuthNoDisponible() from None
        if r.status_code == 429:
            raise LimiteExcedido()
        if r.status_code >= 500:
            _log.warning("supabase_auth_5xx", extra={"estado": r.status_code, "ruta": ruta})
            raise AuthNoDisponible()
        return r

    async def login_password(self, email: str, password: str) -> TokensSesion:
        r = await self._llamar(
            "POST",
            "/token",
            json={"email": email, "password": para_gotrue(password)},
            params={"grant_type": "password"},
        )
        if r.status_code in (400, 401, 422):
            raise CredencialesInvalidas()
        if r.status_code != 200:
            raise AuthNoDisponible()
        return _sesion(r)

    async def refrescar(self, refresh_token: str) -> TokensSesion:
        r = await self._llamar(
            "POST", "/token", json={"refresh_token": refresh_token}, params={"grant_type": "refresh_token"}
        )
        if r.status_code in _EXPIRADO:
            raise SesionExpirada()
        if r.status_code != 200:
            raise AuthNoDisponible()
        return _sesion(r)

    async def factores_verificados(self, access_token: str) -> tuple[str, ...]:
        """Ids de los factores TOTP verificados del usuario (`GET /user` con su token). Cualquier duda lanza."""
        r = await self._llamar("GET", "/user", access_token=access_token)
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code != 200:
            raise AuthNoDisponible()
        cuerpo = _json(r)
        if "factors" in cuerpo and not isinstance(cuerpo["factors"], list):
            raise AuthNoDisponible()
        return _factores_totp_verificados(cuerpo)

    async def enrolar_totp(self, access_token: str, nombre_visible: str) -> EnrolamientoTOTP:
        # GoTrue exige un friendly_name único por usuario: se agrega un sufijo al azar.
        nombre = f"{nombre_visible}-{uuid.uuid4().hex[:6]}"
        r = await self._llamar(
            "POST",
            "/factors",
            json={"factor_type": "totp", "friendly_name": nombre, "issuer": nombre_visible},
            access_token=access_token,
        )
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code not in (200, 201):
            if 400 <= r.status_code < 500:
                raise SolicitudRechazada()
            raise AuthNoDisponible()
        cuerpo = _json(r)
        totp = cuerpo.get("totp")
        if (
            not isinstance(cuerpo.get("id"), str)
            or not isinstance(totp, dict)
            or not all(isinstance(totp.get(k), str) for k in ("qr_code", "secret", "uri"))
        ):
            raise AuthNoDisponible()
        return EnrolamientoTOTP(cuerpo["id"], _qr_como_data_uri(totp["qr_code"]), totp["secret"], totp["uri"])

    async def verificar_totp(self, access_token: str, factor_id: str, codigo: str) -> TokensSesion:
        factor = _uuid_texto(factor_id)
        desafio = await self._llamar("POST", f"/factors/{factor}/challenge", access_token=access_token)
        if desafio.status_code in (401, 403):
            raise SesionExpirada()
        if desafio.status_code != 200:
            raise SolicitudRechazada() if 400 <= desafio.status_code < 500 else AuthNoDisponible()
        challenge_id = _json(desafio).get("id")
        if not isinstance(challenge_id, str) or not challenge_id:
            raise AuthNoDisponible()
        r = await self._llamar(
            "POST",
            f"/factors/{factor}/verify",
            json={"challenge_id": challenge_id, "code": codigo},
            access_token=access_token,
        )
        if r.status_code in (400, 422):
            raise CodigoMFAInvalido()
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code != 200:
            raise AuthNoDisponible()
        return _sesion(r)

    async def aceptar_invitacion(
        self,
        token_hash: str,
        password: str,
        *,
        validar_contrasena: Callable[[str | None], bool] | None = None,
    ) -> TokensSesion:
        """Canjea el `token_hash` del mail de invitación por una sesión y define la contraseña.

        `validar_contrasena(email)` se llama con el email de la invitación, que recién se conoce con el canje. El enlace
        es de un solo uso: si la contraseña se rechaza después del canje (por el email o porque Supabase la rechaza), la
        sesión del canje se guarda unos minutos en memoria, atada al hash del enlace, para que la persona pueda
        reintentar con otra contraseña sin quedarse con una cuenta sin contraseña. Al definirla bien, se borra."""
        clave = hashlib.sha256(token_hash.encode()).hexdigest()
        canje = self._canje_pendiente(clave)
        if canje is None:
            r = await self._llamar("POST", "/verify", json={"type": "invite", "token_hash": token_hash})
            if 400 <= r.status_code < 500:
                raise InvitacionInvalida()
            if r.status_code != 200:
                raise AuthNoDisponible()
            canje = (_sesion(r), _email_del_usuario(r))
        tokens, email = canje
        # Desde acá el enlace ya se gastó: la sesión del canje queda guardada hasta que la contraseña se defina bien,
        # así que ni un rechazo ni una caída de red, un 5xx o un 429 obligan a pedir otra invitación.
        self._guardar_canje(clave, canje)
        if validar_contrasena is not None and not validar_contrasena(email):
            raise ContrasenaDebil()
        r = await self._llamar(
            "PUT", "/user", json={"password": para_gotrue(password)}, access_token=tokens.access_token
        )
        if r.status_code == 422 or (r.status_code == 400 and re.search("password", _codigo_error(r))):
            raise ContrasenaDebil()
        if r.status_code in (400, 401, 403):
            self._canjes.pop(clave, None)  # la sesión del canje ya no sirve
            raise InvitacionInvalida()
        if r.status_code != 200:
            raise AuthNoDisponible()
        self._canjes.pop(clave, None)
        return tokens

    def _canje_pendiente(self, clave: str) -> tuple[TokensSesion, str | None] | None:
        guardado = self._canjes.get(clave)
        if guardado is None:
            return None
        vence, canje = guardado
        if vence <= time.monotonic():
            del self._canjes[clave]
            return None
        return canje

    def _guardar_canje(self, clave: str, canje: tuple[TokensSesion, str | None]) -> None:
        ahora = time.monotonic()
        for vieja in [k for k, (vence, _) in self._canjes.items() if vence <= ahora]:
            del self._canjes[vieja]
        if len(self._canjes) >= MAX_CANJES_PENDIENTES and clave not in self._canjes:
            self._canjes.pop(next(iter(self._canjes)))
        self._canjes[clave] = (ahora + VIGENCIA_CANJE_SEG, canje)

    async def email_de_la_cuenta(self, access_token: str) -> str:
        """El email de acceso del dueño del token (`GET /user`). Cualquier duda lanza."""
        r = await self._llamar("GET", "/user", access_token=access_token)
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code != 200:
            raise AuthNoDisponible()
        email = _json(r).get("email")
        if not isinstance(email, str) or "@" not in email:
            raise AuthNoDisponible()
        return email

    async def confirmar_contrasena(self, email: str, password: str) -> None:
        """Comprueba la contraseña con un login de prueba y cierra enseguida la sesión que ese login abrió.

        Lanza `CredencialesInvalidas` si no es la contraseña; la sesión de prueba nunca queda abierta."""
        tokens = await self.login_password(email, password)
        await self.cerrar_sesion(tokens.access_token)

    async def cambiar_contrasena(self, access_token: str, nueva: str) -> None:
        """Define la contraseña nueva del dueño del token (`PUT /user`). No cierra otras sesiones."""
        r = await self._llamar("PUT", "/user", json={"password": para_gotrue(nueva)}, access_token=access_token)
        codigo = _codigo_error(r)
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code == 422 and codigo == "same_password":
            raise MismaContrasena()
        if r.status_code == 422 or (r.status_code == 400 and re.search("password", codigo)):
            raise ContrasenaDebil()
        if r.status_code != 200:
            raise AuthNoDisponible()
        _json(r)  # un 200 que no es el usuario actualizado no prueba que la contraseña cambió

    async def cerrar_otras_sesiones(self, access_token: str) -> None:
        """Invalida todas las sesiones del usuario salvo la de este token (`scope=others`). A diferencia de
        `cerrar_sesion`, un fallo lanza: quien lo pide necesita saber si quedaron sesiones abiertas."""
        try:
            r = await self._llamar("POST", "/logout", params={"scope": "others"}, access_token=access_token)
        except (AuthNoDisponible, LimiteExcedido):
            raise SesionesNoCerradas() from None
        if r.status_code in (401, 403):
            raise SesionExpirada()
        if r.status_code not in (200, 204):
            raise SesionesNoCerradas()

    async def cerrar_sesion(self, access_token: str) -> bool:
        """Invalida la sesión en Supabase (solo esta, `scope=local`). Es de mejor esfuerzo: nunca lanza. Devuelve si
        la sesión quedó cerrada (también si Supabase ya no la conocía); `False` si falló (5xx, 429 o red)."""
        try:
            r = await self._llamar("POST", "/logout", params={"scope": "local"}, access_token=access_token)
        except ErrorSupabaseAuth:
            _log.warning("supabase_logout_fallido")
            return False
        if r.status_code < 300 or r.status_code in (401, 403, 404):
            return True
        _log.warning("supabase_logout_fallido")
        return False
