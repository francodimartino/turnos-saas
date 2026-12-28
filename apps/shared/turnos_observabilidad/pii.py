"""Filtrado de datos personales para logs y Sentry (ARCHITECTURE.md §6.1 y §6.3; Ley 25.326).

Qué filtra:
- Claves de `PII_CAMPOS` (phone, name, email, channel_user_id, cuerpos de mensajes, y de la web pública el
  `codigo` de verificación, el `token` de sesión y la `ip`...), sin distinguir
  mayúsculas, en cualquier nivel de dicts/listas/tuplas anidados.
- Direcciones IPv4 (cuatro grupos) y de email dentro de valores de texto (errores de la base que citan el valor, URLs).
- Teléfonos dentro de valores de texto (mensajes, excepciones, URLs, strings sueltos): E.164
  (`+` y 10 a 15 dígitos) y números de 10 a 13 dígitos con o sin separadores (espacio, guion,
  punto, paréntesis), p. ej. `+54 9 11 5555-0000`, `011 5555-0000`, `1155550000`. Se reemplazan
  por `[filtrado]`.

Qué NO filtra:
- Nombres, direcciones u otros datos personales que aparezcan dentro de texto libre bajo
  una clave que no es de PII: no hay forma confiable de detectarlos. La regla es no loguearlos.
  Limitación conocida: un nombre en un tag, un mensaje o un valor bajo cualquier otra clave sale tal cual a logs y
  a Sentry; quien arma el evento no debe ponerlo ahí (el web-backend lo fija con un test sobre su código).
- Teléfonos escritos con letras o con menos de 10 dígitos (p. ej. solo número local).
- Números de 10+ dígitos con separadores que parezcan una fecha `AAAA-MM-DD` (se dejan pasar).
- Identificadores opacos (uuid, ids internos): no son PII por sí mismos. Los uuid canónicos
  (con guiones) se saltean por completo: sus grupos de dígitos no se enmascaran como teléfono.

Claves de credencial en dicts (`es_clave_credencial`, cualquier nivel, sin distinguir mayúsculas): se quita la clave
cuyo nombre termina en `token` (`access_token`, `accessToken`, `accesstoken`, `CSRFToken`) o contiene `secret`,
`password`, `contrasena`, `authorization`, `cookie`, `api_key`, `private_key`, `credential` o `bearer`. No se quitan los
metadatos de la lista `CLAVES_CREDENCIAL_EXCEPCIONES` (`token_type`, `expires_in`, `tokens_usados`...). Esto
es aparte de `PII_CAMPOS`: `log_evento_obligatorio` solo rechaza PII, no credenciales.

Credenciales (también en `limpiar_texto`, por lo que aplican a logs y a Sentry, breadcrumbs de httpx
incluidos): el token de la Bot API de Telegram en `/bot<id>:<hash>/` y los valores de `access_token`,
`refresh_token`, `id_token`, `client_secret`, `code` y `token` en querystrings o cuerpos JSON, y
`Bearer <token>`, se reemplazan por `[filtrado]`. En querystrings también el valor de cualquier clave de
`PII_CAMPOS` (`phone=...`, `name=...`).
"""

import re
from typing import Any

PII_CAMPOS = frozenset(
    {
        "phone",
        "name",
        "channel_user_id",
        "text",
        "body",
        "message_text",
        "message_body",
        "content",
        "caption",
        "nombre",
        "email",
        "password",
        "telefono",
        "contrasena",
        "codigo",
        "token",
        "ip",
        "busqueda",
    }
)

MARCA_FILTRADO = "[filtrado]"

_CANDIDATO = re.compile(r"(?<!\d)\+?\d[\d\s().-]{6,}\d(?!\d)")
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}")


# Claves con forma de credencial (se quitan de los dicts de logs y Sentry, en cualquier nivel). Criterio acotado:
# - nombre que TERMINA en token, con o sin separador y con cualquier mayúscula (`access_token`, `x-csrf-token`,
#   `accessToken`, `accesstoken`, `idtoken`, `CSRFToken`);
# - nombre que CONTIENE secret, passw(or)d, contrasena, authorization, cookie, api_key (con `-`, `_` o espacio),
#   private_key, credential o bearer.
# No se quitan por contener la palabra a secas los metadatos que no son secretos (lista de excepciones), p. ej.
# `token_type`, `expires_in`, `tokens_usados`. Se comparan sin distinguir mayúsculas.
_CLAVE_CREDENCIAL = re.compile(
    r"secret|passw(or)?d|contrasena|authorization|cookie|api[-_ ]?key|private[-_ ]?key|credential|bearer"
)
CLAVES_CREDENCIAL_EXCEPCIONES = frozenset(
    {
        "token_type",
        "token-type",
        "tokentype",
        "expires_in",
        "tokens_usados",
        "token_endpoint",
        "token_uri",
        "secret_name",
    }
)


def es_clave_credencial(clave: object) -> bool:
    """Si `clave` (de un dict) lleva una credencial y su valor hay que quitar. No cubre PII: ver `es_campo_pii`."""
    if not isinstance(clave, str):
        return False
    minuscula = clave.lower()
    if minuscula in CLAVES_CREDENCIAL_EXCEPCIONES:
        return False
    return minuscula.endswith("token") or _CLAVE_CREDENCIAL.search(minuscula) is not None


def es_campo_pii(clave: object) -> bool:
    return isinstance(clave, str) and clave.lower() in PII_CAMPOS


def _reemplazo(m: re.Match[str]) -> str:
    s = m.group(0)
    if _FECHA.match(s):
        return s
    digitos = sum(c.isdigit() for c in s)
    limite = 15 if s.startswith("+") else 13
    return MARCA_FILTRADO if 10 <= digitos <= limite else s


# Se ancla al inicio de cada tramo (sin delimitador antes): cada tramo se recorre una sola vez, aun en textos largos.
_DELIMITADORES = r"\s@\"'<>()\[\],;:=?&/"
_EMAIL = re.compile(rf"(?<![^{_DELIMITADORES}])[^{_DELIMITADORES}]+@[^{_DELIMITADORES}]+\.[^{_DELIMITADORES}]+")
# IPv4 con cuatro grupos (también las cortas, como 190.2.45.7, que el filtro de teléfonos no alcanza).
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_TELEGRAM = re.compile(r"(/bot)\d+:[\w-]+(?=[/\s?#\"']|$)")
_CLAVES_SECRETAS = (
    r"access_token|refresh_token|id_token|client_secret|bot_token|webhook_secret|password|contrasena|token"
    r"|(?<![\w])code"  # `code` solo como palabra entera: `status_code=200` no es un secreto
    r"|(?<![\w])codigo|(?<![\w])email|(?<![\w])ip"  # código, email e IP de la web, también en querystrings
)
# Sin borde izquierdo a propósito: `xaccess_token=...` y `"xtoken": "..."` también se filtran.
_CAMPOS_PII_EN_QUERY = "|".join(rf"(?<![\w]){re.escape(c)}" for c in sorted(PII_CAMPOS))
_QUERY = re.compile(rf"((?:{_CLAVES_SECRETAS}|{_CAMPOS_PII_EN_QUERY})=)[^&\s\"'#]+", re.IGNORECASE)
# JSON o repr de dict de Python (comillas simples o dobles, con o sin escapes): `"bot_token": "123:abc"`.
_JSON = re.compile(rf"""(\\?["'][^"'\s]*?(?:{_CLAVES_SECRETAS})\\?["']\s*:\s*\\?["'])[^"'\\]*""", re.IGNORECASE)
_BEARER = re.compile(r"(Bearer\s+)[\w.~+/=-]+", re.IGNORECASE)
_JWT = re.compile(r"eyJ[\w-]+\.eyJ[\w-]+\.[\w-]*")
_DSN_SENTRY = re.compile(r"https?://[0-9a-fA-F]{16,}(?::[^@\s/]*)?@[^\s/\"']+/\d+")
_URL_CLAVE = re.compile(r"(\b[a-zA-Z][\w+.-]*://[^:/\s@\"']+:)[^@\s\"']+(?=@)")
_GOOGLE_SECRET = re.compile(r"GOCSPX-[\w-]+")
_MERCADOPAGO = re.compile(r"APP_USR-[\w-]+")


def limpiar_secretos(texto: str) -> str:
    """Reemplaza por `[filtrado]` tokens de Telegram, querystrings/JSON de OAuth y `Bearer`."""
    texto = _JWT.sub(MARCA_FILTRADO, texto)
    texto = _DSN_SENTRY.sub(MARCA_FILTRADO, texto)
    texto = _URL_CLAVE.sub(lambda m: m.group(1) + MARCA_FILTRADO, texto)
    texto = _GOOGLE_SECRET.sub(MARCA_FILTRADO, texto)
    texto = _MERCADOPAGO.sub(MARCA_FILTRADO, texto)
    texto = _TELEGRAM.sub(lambda m: m.group(1) + MARCA_FILTRADO, texto)
    texto = _QUERY.sub(lambda m: m.group(1) + MARCA_FILTRADO, texto)
    texto = _JSON.sub(lambda m: m.group(1) + MARCA_FILTRADO, texto)
    return _BEARER.sub(lambda m: m.group(1) + MARCA_FILTRADO, texto)


def limpiar_texto(texto: str) -> str:
    """Quita credenciales y reemplaza por `[filtrado]` los emails y teléfonos de `texto` (uuids intactos)."""
    texto = _IPV4.sub(MARCA_FILTRADO, _EMAIL.sub(MARCA_FILTRADO, limpiar_secretos(texto)))
    partes = _UUID.split(texto)
    uuids = _UUID.findall(texto)
    salida = [_CANDIDATO.sub(_reemplazo, partes[0])]
    for u, resto in zip(uuids, partes[1:], strict=True):
        salida += [u, _CANDIDATO.sub(_reemplazo, resto)]
    return "".join(salida)


PROFUNDIDAD_MAXIMA = 32


def limpiar_valor(valor: Any) -> Any:
    """Copia de `valor` sin claves de PII ni teléfonos en textos. Objetos no JSON pasan a `str`.

    Un subárbol más profundo que `PROFUNDIDAD_MAXIMA` o que se contiene a sí mismo (referencia circular)
    se reemplaza por `[filtrado]`: nunca levanta `RecursionError`.
    """
    return _limpiar(valor, 0, set())


def _limpiar(valor: Any, nivel: int, en_curso: set[int]) -> Any:
    if isinstance(valor, dict | list | tuple):
        if nivel >= PROFUNDIDAD_MAXIMA or id(valor) in en_curso:
            return MARCA_FILTRADO
        en_curso.add(id(valor))
        try:
            if isinstance(valor, dict):
                return {
                    k: _limpiar(v, nivel + 1, en_curso)
                    for k, v in valor.items()
                    if not es_campo_pii(k) and not es_clave_credencial(k)
                }
            if isinstance(valor, list):
                return [_limpiar(v, nivel + 1, en_curso) for v in valor]
            return tuple(_limpiar(v, nivel + 1, en_curso) for v in valor)
        finally:
            en_curso.discard(id(valor))
    if isinstance(valor, str):
        return limpiar_texto(valor)
    if valor is None or isinstance(valor, bool | int | float):
        return valor
    return limpiar_texto(str(valor))
