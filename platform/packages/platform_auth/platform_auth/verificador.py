"""Verificación de JWT de Supabase Auth (§3.4): firma, expiración, audiencia, emisor y tipo de token.

La clave sale de la configuración por entorno, nunca del código:
  - `SUPABASE_JWKS_URL`: claves asimétricas (proyectos nuevos y hosteados), precargadas y refrescadas en segundo plano
    (`jwks.py`).
  - `SUPABASE_JWT_SECRET`: secreto HS256 (Supabase local / proyectos con secreto legado).
  Exactamente una de las dos. `SUPABASE_JWT_AUDIENCE` (por defecto `authenticated`) y `SUPABASE_JWT_ISSUER`
  completan la validación. El emisor es obligatorio en producción (sin él el servicio no arranca) y, cuando está
  configurado, un token con otro `iss` o sin `iss` se rechaza.

Solo se acepta un access token de usuario: `role` tiene que ser `authenticated` (una `service_role`, una `anon` o un
token de otro tipo se rechaza) y una sesión anónima de Supabase tampoco identifica a nadie.

La lista de algoritmos es fija por modo y nunca incluye `none`: un token firmado con otra familia de algoritmo
(ataque de confusión HS256 con la clave pública) se rechaza.
"""

import math
import time
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt

from platform_auth.errores import ConfigJWTInvalida, NoAutenticado
from platform_auth.identidad import IdentidadJWT
from platform_auth.jwks import ProveedorJWKS
from platform_auth.sesiones_revocadas import SesionesRevocadas

_SIMETRICOS = frozenset({"HS256", "HS384", "HS512"})
_ASIMETRICOS = frozenset({"ES256", "ES384", "RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "EdDSA"})
_ASIMETRICOS_POR_DEFECTO = ("ES256", "RS256", "EdDSA")
_HOSTS_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_ROL_USUARIO = "authenticated"
VIDA_MAXIMA_ACCESS_SEG = 3600  # lo que dura como mucho un access token de Supabase


def _es_produccion(entorno: Mapping[str, str]) -> bool:
    """Mismo criterio de "producción" que el resto del producto: Render define `RENDER` o `CALENDAR_OAUTH_ENTORNO`."""
    return (
        bool((entorno.get("RENDER") or "").strip())
        or (entorno.get("CALENDAR_OAUTH_ENTORNO") or "").strip() == "produccion"
    )


def _uuid_o_none(valor: Any) -> uuid.UUID | None:
    if valor is None:
        return None
    try:
        return uuid.UUID(str(valor))
    except ValueError:
        raise NoAutenticado() from None


def _uuid_tolerante(valor: Any) -> uuid.UUID | None:
    """Un UUID si el claim lo es; si no, None (un `session_id` ilegible no invalida un token con firma válida)."""
    if not isinstance(valor, str):
        return None
    try:
        return uuid.UUID(valor)
    except ValueError:
        return None


def _numero_finito(valor: Any) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, int | float) or not math.isfinite(valor):
        return None
    return float(valor)


def _ultimo_totp(amr: Any) -> float | None:
    """Instante de la verificación TOTP más reciente del claim `amr` de Supabase, o None.

    `amr` es una lista de `{"method": ..., "timestamp": <segundos>}`. Todo lo que no tenga esa forma (otro tipo,
    método distinto de `totp`, marca no numérica, booleana, infinita o no positiva) se ignora: nunca lanza.
    """
    if not isinstance(amr, list):
        return None
    marcas: list[float] = []
    for entrada in amr:
        if not isinstance(entrada, dict) or entrada.get("method") != "totp":
            continue
        marca = entrada.get("timestamp")
        if isinstance(marca, bool) or not isinstance(marca, int | float):
            continue
        if math.isfinite(marca) and marca > 0:
            marcas.append(float(marca))
    return max(marcas) if marcas else None


class VerificadorJWT:
    def __init__(
        self,
        *,
        algoritmos: list[str] | tuple[str, ...],
        audiencia: str,
        secreto: str | None = None,
        proveedor_clave: Any = None,
        emisor: str | None = None,
    ):
        if (secreto is None) == (proveedor_clave is None):
            raise ConfigJWTInvalida("Se necesita exactamente una fuente de clave: secreto HS256 o JWKS")
        algoritmos = tuple(algoritmos)
        if not algoritmos:
            raise ConfigJWTInvalida("Lista de algoritmos vacía")
        familia = _SIMETRICOS if secreto is not None else _ASIMETRICOS
        if any(a not in familia for a in algoritmos):
            raise ConfigJWTInvalida(
                "Algoritmos no permitidos para esta fuente de clave "
                "(el secreto solo admite HS*, el JWKS solo asimétricos)"
            )
        if not audiencia:
            raise ConfigJWTInvalida("La audiencia no puede ser vacía")
        self.algoritmos = algoritmos
        self.audiencia = audiencia
        self.emisor = emisor or None
        self.sesiones_revocadas = SesionesRevocadas()
        self._secreto = secreto
        self._proveedor = proveedor_clave

    @classmethod
    def desde_entorno(
        cls, entorno: Mapping[str, str], *, transporte: httpx.AsyncBaseTransport | None = None
    ) -> "VerificadorJWT":
        """Arma el verificador con las variables `SUPABASE_JWT_*`. Con JWKS, `transporte` (seguro) es obligatorio."""
        secreto = entorno.get("SUPABASE_JWT_SECRET") or None
        url = entorno.get("SUPABASE_JWKS_URL") or None
        audiencia = entorno.get("SUPABASE_JWT_AUDIENCE") or "authenticated"
        emisor = (entorno.get("SUPABASE_JWT_ISSUER") or "").strip() or None
        if _es_produccion(entorno):
            if emisor is None:
                raise ConfigJWTInvalida("En producción SUPABASE_JWT_ISSUER es obligatoria (<SUPABASE_URL>/auth/v1)")
            if urlsplit(emisor).scheme != "https":
                raise ConfigJWTInvalida("En producción SUPABASE_JWT_ISSUER debe ser una URL https")
        if secreto and url:
            raise ConfigJWTInvalida("Definí SUPABASE_JWT_SECRET o SUPABASE_JWKS_URL, no ambas")
        if secreto:
            return cls(algoritmos=["HS256"], audiencia=audiencia, secreto=secreto, emisor=emisor)
        if url:
            partes = urlsplit(url)
            if partes.scheme != "https" and not (partes.scheme == "http" and partes.hostname in _HOSTS_LOOPBACK):
                raise ConfigJWTInvalida("SUPABASE_JWKS_URL debe ser https (http solo hacia loopback)")
            if transporte is None:
                raise ConfigJWTInvalida("La descarga del JWKS requiere un transporte HTTP seguro")
            cliente = ProveedorJWKS(url, transporte=transporte)
            return cls(algoritmos=_ASIMETRICOS_POR_DEFECTO, audiencia=audiencia, proveedor_clave=cliente, emisor=emisor)
        raise ConfigJWTInvalida("Falta SUPABASE_JWT_SECRET o SUPABASE_JWKS_URL")

    async def abrir(self) -> None:
        """Lifespan: precarga el JWKS y arranca su refresco en segundo plano (no-op con secreto HS256)."""
        abrir = getattr(self._proveedor, "abrir", None)
        if abrir is not None:
            await abrir()

    async def cerrar(self) -> None:
        """Lifespan (al apagar): cancela el refresco en segundo plano."""
        cerrar = getattr(self._proveedor, "cerrar", None)
        if cerrar is not None:
            await cerrar()

    def _clave(self, token: str) -> Any:
        if self._secreto is not None:
            return self._secreto
        return self._proveedor.get_signing_key_from_jwt(token).key

    def revocar(self, identidad: IdentidadJWT) -> None:
        """Anota la sesión de esta identidad como cerrada: sus tokens dejan de valer, aunque no hayan vencido.

        Se recuerda al menos `VIDA_MAXIMA_ACCESS_SEG` desde el cierre, no solo hasta el `exp` del token presentado: un
        access más nuevo de la misma sesión (renovado antes del cierre) no tiene que volver a aceptarse."""
        if identidad.session_id is not None and identidad.expira_en is not None:
            hasta = max(identidad.expira_en, time.time() + VIDA_MAXIMA_ACCESS_SEG)
            self.sesiones_revocadas.revocar(identidad.session_id, hasta)

    def verificar(self, token: str) -> IdentidadJWT:
        """Devuelve la identidad del token o lanza `NoAutenticado` (401). Nunca otra excepción por un token malo."""
        try:
            claims = jwt.decode(
                token,
                self._clave(token),
                algorithms=list(self.algoritmos),
                audience=self.audiencia,
                issuer=self.emisor,
                options={"require": ["exp", "sub", "aud", *(("iss",) if self.emisor else ())]},
            )
        except (jwt.PyJWTError, ValueError, TypeError):
            # Incluye firma, expiración, audiencia, emisor, formato y `kid` desconocido (sin red: JWKS en memoria).
            raise NoAutenticado() from None

        # Solo un access token de usuario: no una `service_role`, `anon` ni una sesión anónima.
        if claims.get("role") != _ROL_USUARIO or claims.get("is_anonymous") is True:
            raise NoAutenticado()
        user_id = _uuid_o_none(claims.get("sub"))
        if user_id is None:
            raise NoAutenticado()
        aal = claims.get("aal")
        session_id = _uuid_tolerante(claims.get("session_id"))
        if session_id is not None and self.sesiones_revocadas.esta_revocada(session_id):
            raise NoAutenticado()
        return IdentidadJWT(
            user_id=user_id,
            # Solo un `true` JSON otorga privilegio: "false" o 1 no.
            is_owner=claims.get("is_owner") is True,
            is_platform_admin=claims.get("is_platform_admin") is True,
            aal=aal if isinstance(aal, str) else None,
            totp_en=_ultimo_totp(claims.get("amr")),
            session_id=session_id,
            expira_en=_numero_finito(claims.get("exp")),
            has_mfa=claims.get("has_mfa") is True,
            tiene_negocio=claims.get("tiene_negocio") is True,
        )
