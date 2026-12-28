"""Configuración OAuth del proyecto Google, siempre desde variables de entorno (nunca en el repo)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from platform_calendar.errores import ErrorConfiguracionCalendar

VARIABLES = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GOOGLE_OAUTH_REDIRECT_URI",
)
VARIABLE_STATE = "CALENDAR_OAUTH_STATE_SECRET"
MINIMO_STATE = 16
# En producción la clave del `state` tiene que valer 32 bytes de entropía: 43 caracteres base64url, que es lo que
# genera `secrets.token_urlsafe(32)` (una clave de `token_hex(16)` tiene 32 caracteres pero solo 16 bytes).
# Además se rechazan los patrones repetidos ("aaaa…", "abab…").
_MINIMO_STATE_PRODUCCION = 43
_MINIMO_CARACTERES_DISTINTOS_PRODUCCION = 12
# Entorno del servicio y client ids conocidos de producción: con ellos el arranque comprueba que desarrollo y
# producción no compartan cliente OAuth (un token de desarrollo nunca debe poder pedirse con el cliente de producción).
VARIABLE_ENTORNO = "CALENDAR_OAUTH_ENTORNO"
VARIABLE_IDS_PRODUCCION = "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION"
ENTORNOS = ("desarrollo", "produccion")
_MAQUINA_LOCAL = ("localhost", "127.0.0.1", "[::1]")


def _es_produccion(entorno: Mapping[str, str]) -> bool:
    """Producción según el entorno del servicio (`CALENDAR_OAUTH_ENTORNO`) o Render (`RENDER`)."""
    return (entorno.get(VARIABLE_ENTORNO) or "").strip() == "produccion" or bool((entorno.get("RENDER") or "").strip())


def _es_patron_repetido(clave: bytes) -> bool:
    """True si la clave es un bloque corto repetido (hasta la mitad de su largo)."""
    n = len(clave)
    return any(n % b == 0 and clave == clave[:b] * (n // b) for b in range(1, n // 2 + 1))


def _clave_state_robusta(clave: bytes) -> bool:
    return (
        len(clave) >= _MINIMO_STATE_PRODUCCION
        and len(set(clave)) >= _MINIMO_CARACTERES_DISTINTOS_PRODUCCION
        and not _es_patron_repetido(clave)
    )


def _redirect_uri_exacta(redirect_uri: str, entorno: str) -> bool:
    """URL absoluta sin comodines, usuario, consulta ni fragmento; https (http solo a localhost en desarrollo)."""
    if not redirect_uri or redirect_uri != redirect_uri.strip() or any(c in redirect_uri for c in "*\\ \t\r\n"):
        return False
    try:
        partes = urlsplit(redirect_uri)
        host = partes.hostname
        partes.port  # noqa: B018 - valida el puerto: levanta ValueError si no es numérico
    except ValueError:
        return False
    if not host or partes.query or partes.fragment or partes.username is not None or partes.password is not None:
        return False
    if partes.scheme == "https":
        return True
    return partes.scheme == "http" and entorno == "desarrollo" and host in _MAQUINA_LOCAL


def validar_credenciales_por_entorno(valores: Mapping[str, str | None]) -> None:
    """Falla (`ErrorConfiguracionCalendar`) si el cliente OAuth no corresponde al entorno declarado.

    - `CALENDAR_OAUTH_ENTORNO` es `desarrollo` o `produccion` (ninguna otra cosa, ni vacía).
    - `GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION` lista, separados por comas, los client ids de producción (no son secretos;
      se carga igual en todos los entornos para poder compararlos). No puede quedar vacía.
    - En `produccion` el client id tiene que estar en esa lista; en `desarrollo`, no.
    - La `redirect_uri` es exacta (ver `_redirect_uri_exacta`), sin comodines.
    Los mensajes nombran la variable, nunca su valor.
    """
    entorno = (valores.get(VARIABLE_ENTORNO) or "").strip()
    if not valores.get(VARIABLE_ENTORNO):
        raise ErrorConfiguracionCalendar(f"falta {VARIABLE_ENTORNO} ({' o '.join(ENTORNOS)})")
    if entorno not in ENTORNOS or entorno != valores[VARIABLE_ENTORNO]:
        raise ErrorConfiguracionCalendar(f"{VARIABLE_ENTORNO} tiene que ser exactamente {' o '.join(ENTORNOS)}")
    de_produccion = {i.strip() for i in (valores.get(VARIABLE_IDS_PRODUCCION) or "").split(",") if i.strip()}
    if not de_produccion:
        raise ErrorConfiguracionCalendar(
            f"falta {VARIABLE_IDS_PRODUCCION} (client ids de producción, separados por comas)"
        )
    client_id = valores.get("GOOGLE_OAUTH_CLIENT_ID") or ""
    if entorno == "produccion" and client_id not in de_produccion:
        raise ErrorConfiguracionCalendar(
            f"GOOGLE_OAUTH_CLIENT_ID no está en {VARIABLE_IDS_PRODUCCION}: no es de producción"
        )
    if entorno == "desarrollo" and client_id in de_produccion:
        raise ErrorConfiguracionCalendar(
            f"GOOGLE_OAUTH_CLIENT_ID es de producción (figura en {VARIABLE_IDS_PRODUCCION}): "
            "desarrollo necesita su propio client id"
        )
    if not _redirect_uri_exacta(valores.get("GOOGLE_OAUTH_REDIRECT_URI") or "", entorno):
        raise ErrorConfiguracionCalendar(
            "GOOGLE_OAUTH_REDIRECT_URI tiene que ser una URL exacta sin comodines, consulta ni fragmento, "
            "con https (http solo a localhost en desarrollo)"
        )


@dataclass(frozen=True)
class ConfigGoogle:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    # Clave HMAC con la que se firma el `state` del flujo OAuth. Solo la necesita quien inicia o completa una
    # autorización (el dashboard); quien solo usa refresh tokens (bot, job de purga) no debe tenerla.
    state_secret: bytes | None = field(default=None, repr=False)

    @classmethod
    def opcional_desde_entorno(cls, *, requiere_state: bool = True) -> "ConfigGoogle | None":
        """Config de Google para decidirla UNA vez al arrancar: `None` si no hay ninguna variable (Calendar apagado).

        Con alguna variable cargada pero no todas, o con la clave del `state` demasiado corta, lanza
        `ErrorConfiguracionCalendar` que nombra la variable (nunca su valor): el servicio no debe arrancar a medias.
        """
        if not any(os.environ.get(v) for v in (*VARIABLES, VARIABLE_STATE, VARIABLE_ENTORNO, VARIABLE_IDS_PRODUCCION)):
            return None
        return cls.desde_entorno(requiere_state=requiere_state)

    @classmethod
    def desde_entorno(cls, *, requiere_state: bool = True) -> "ConfigGoogle":
        """Lee la configuración del entorno.

        Con `requiere_state=True` (por defecto) también exige `CALENDAR_OAUTH_STATE_SECRET`. Con `False` no la
        pide: si no está, `state_secret` queda en None y iniciar o completar una autorización falla.
        """
        variables = (
            VARIABLES + ((VARIABLE_STATE,) if requiere_state else ()) + (VARIABLE_ENTORNO, VARIABLE_IDS_PRODUCCION)
        )
        faltan = [v for v in variables if not os.environ.get(v)]
        if faltan:
            raise ErrorConfiguracionCalendar("faltan variables de entorno: " + ", ".join(faltan))
        clave = os.environ.get(VARIABLE_STATE, "").encode() or None
        if clave is not None and len(clave) < MINIMO_STATE:
            raise ErrorConfiguracionCalendar(f"{VARIABLE_STATE} es demasiado corta (mínimo {MINIMO_STATE} caracteres)")
        validar_credenciales_por_entorno(os.environ)
        if clave is not None and _es_produccion(os.environ) and not _clave_state_robusta(clave):
            raise ErrorConfiguracionCalendar(
                f"{VARIABLE_STATE} es demasiado débil para producción "
                f"(mínimo {_MINIMO_STATE_PRODUCCION} caracteres, 32 bytes aleatorios; "
                "generala con `secrets.token_urlsafe(32)`)"
            )
        return cls(
            client_id=os.environ["GOOGLE_OAUTH_CLIENT_ID"],
            client_secret=os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
            redirect_uri=os.environ["GOOGLE_OAUTH_REDIRECT_URI"],
            state_secret=clave,
        )
