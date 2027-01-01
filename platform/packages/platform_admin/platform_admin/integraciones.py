"""Carga de credenciales de integraciones a nivel tenant (ARCHITECTURE.md §2.6, §2.11.5).

Franco carga la credencial del bot del tenant desde el panel. Solo `telegram_bot` entra en el piloto: las
integraciones por-profesional (Google Calendar) las conecta cada profesional por OAuth desde su dashboard, y
`whatsapp_business` queda fuera hasta la salida a producción con el BSP.

La credencial viaja solo hasta `store_tenant_integration` (Vault, vía `platform_secrets`): este módulo no la
devuelve, no la loguea ni la incluye en ningún mensaje de error. `config` es para datos NO secretos; se rechaza
si trae claves de credencial, porque `tenant_integrations.config` es una tabla plana.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from platform_secrets import Secreto, crear_almacen
from platform_tenancy import admin_tx

from platform_admin._json import decodificar
from platform_admin.auditoria import validar_paginacion
from platform_admin.errores import BotYaConectado, DatosInvalidos, IntegracionNoSoportada, TenantNoEncontrado
from platform_admin.tenants import exigir_sin_purga

TIPO_TELEGRAM = "telegram_bot"
_POR_PROFESIONAL = frozenset({"google_calendar"})
UTC = timezone.utc  # noqa: UP017  (datetime.UTC existe desde 3.11)
DIAS_SIN_USO_POR_DEFECTO = 90
DIAS_SIN_USO_MAXIMO = 3650
_LIMITE_POR_DEFECTO = 200
_CLAVES_DE_CREDENCIAL = frozenset(
    {
        "bot_token",
        "webhook_secret",
        "token",
        "secret",
        "password",
        "api_key",
        "access_token",
        "refresh_token",
        "client_secret",
    }
)
_RE_BOT_TOKEN = re.compile(r"[0-9]{1,20}:[A-Za-z0-9_-]+")
_UNIQUE_VIOLATION = "23505"
_RE_WEBHOOK_SECRET = re.compile(r"[A-Za-z0-9_-]{64,256}")


@dataclass(frozen=True)
class ResultadoIntegracion:
    """Resultado de la carga. Sin credencial: `webhook_key` es un identificador no secreto (§2.6)."""

    integration_id: uuid.UUID
    tenant_id: uuid.UUID
    integration_type: str
    webhook_key: str


def _validar_tipo(integration_type: Any) -> None:
    if integration_type == TIPO_TELEGRAM:
        return
    if integration_type in _POR_PROFESIONAL:
        raise IntegracionNoSoportada(
            "google_calendar es una integración por-profesional: la conecta cada profesional por OAuth "
            "desde su dashboard, no se carga desde el panel admin"
        )
    if integration_type == "whatsapp_business":
        raise IntegracionNoSoportada("whatsapp_business está fuera del piloto: solo se carga telegram_bot")
    raise IntegracionNoSoportada("este tipo de integración no se carga desde el panel: solo telegram_bot")


_PROFUNDIDAD_MAXIMA_CONFIG = 20


def _claves_de_credencial(valor: Any, nivel: int = 0) -> set[str]:
    if nivel > _PROFUNDIDAD_MAXIMA_CONFIG:
        raise DatosInvalidos(f"config demasiado anidado: máximo {_PROFUNDIDAD_MAXIMA_CONFIG} niveles")
    encontradas: set[str] = set()
    if isinstance(valor, dict):
        for clave, hijo in valor.items():
            if isinstance(clave, str) and clave.lower() in _CLAVES_DE_CREDENCIAL:
                encontradas.add(clave.lower())
            encontradas |= _claves_de_credencial(hijo, nivel + 1)
    elif isinstance(valor, (list, tuple)):
        for hijo in valor:
            encontradas |= _claves_de_credencial(hijo, nivel + 1)
    return encontradas


def _como_uuid_texto(valor: Any) -> str:
    try:
        if isinstance(valor, uuid.UUID):
            return str(valor)
        if isinstance(valor, str):
            return str(uuid.UUID(valor))
    except ValueError:
        pass
    raise DatosInvalidos("config.webhook_key debe ser un UUID")


def _validar_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise DatosInvalidos("config debe ser un objeto")
    prohibidas = _claves_de_credencial(config)
    if prohibidas:
        raise DatosInvalidos(
            f"config es para datos no secretos; las credenciales van en secret. Claves: {sorted(prohibidas)}"
        )
    limpia = dict(config)
    if "webhook_key" in limpia:
        limpia["webhook_key"] = _como_uuid_texto(limpia["webhook_key"])
    return limpia


def _validar_secret(secret: Any) -> None:
    valor = secret.revelar() if isinstance(secret, Secreto) else secret
    if not isinstance(valor, str) or valor == "":
        raise DatosInvalidos("secret es obligatorio y debe ser texto")


def _validar_credencial_telegram(secret: Any) -> str:
    """El bot (`_credencial`) espera un JSON {bot_token, webhook_secret}; los mensajes no nombran el valor.

    El `webhook_secret` tiene de 64 a 256 caracteres [A-Za-z0-9_-]. Devuelve el `bot_id`: la parte numérica
    del `bot_token` (no secreta), que se guarda en `config` para garantizar su unicidad entre tenants.
    """
    valor = secret.revelar() if isinstance(secret, Secreto) else secret
    forma = (
        'el secret de telegram_bot debe ser un JSON objeto con "bot_token" (formato '
        '"<números>:<letras, números, _ o ->") y "webhook_secret" (64 a 256 caracteres de letras, números, _ o -)'
    )
    try:
        datos = json.loads(valor)
    except (ValueError, RecursionError):  # RecursionError: JSON con anidamiento extremo
        raise DatosInvalidos(forma) from None
    if not isinstance(datos, dict):
        raise DatosInvalidos(forma)
    bot_token, webhook_secret = datos.get("bot_token"), datos.get("webhook_secret")
    if not isinstance(bot_token, str) or _RE_BOT_TOKEN.fullmatch(bot_token) is None:
        raise DatosInvalidos('bot_token falta o no tiene el formato esperado: "<números>:<letras, números, _ o ->"')
    if not isinstance(webhook_secret, str) or _RE_WEBHOOK_SECRET.fullmatch(webhook_secret) is None:
        raise DatosInvalidos(
            "webhook_secret falta o no tiene el formato esperado: 64 a 256 caracteres de letras, números, _ o -"
        )
    bot_id = int(bot_token.split(":", 1)[0])
    if bot_id == 0:
        raise DatosInvalidos("bot_token no tiene el formato esperado: el número del bot no puede ser cero")
    # sin ceros a la izquierda: "0123" y "123" son el mismo bot y tienen que chocar en la unicidad
    return str(bot_id)


async def cargar_integracion_tenant(
    pool: Any,
    tenant_id: Any,
    integration_type: str,
    config: dict[str, Any],
    secret: "str | Secreto",
    *,
    actor_id: Any,
) -> ResultadoIntegracion:
    """Guarda la credencial (cifrada en Vault) y la config no secreta de la integración del tenant.

    Solo `telegram_bot`. Si `config` no trae `webhook_key` se genera un UUID aleatorio; si la integración ya
    existía se conserva la suya (regenerarla rompería el webhook ya registrado en Telegram con `setWebhook`).
    Para `telegram_bot` escribe en `config` el `bot_id` (parte numérica del `bot_token`; un `bot_id` enviado por
    el cliente se pisa). El mismo bot en otro tenant se rechaza con `BotYaConectado`, sin identificar al otro
    negocio. El `webhook_secret` del bot debe tener de 64 a 256 caracteres.
    La auditoría la escribe `store_tenant_integration` en la misma transacción.
    Un negocio en `purging` (`PurgaEnCurso`) o `purged` (`TransicionInvalida`) se rechaza sin guardar nada.
    """
    _validar_tipo(integration_type)
    configuracion = _validar_config(config)
    _validar_secret(secret)
    bot_id = None
    if integration_type == TIPO_TELEGRAM:
        bot_id = _validar_credencial_telegram(secret)
        configuracion["bot_id"] = bot_id

    try:
        return await _guardar(pool, tenant_id, integration_type, configuracion, secret, actor_id, bot_id)
    except Exception as exc:
        if bot_id is not None and getattr(exc, "sqlstate", None) == _UNIQUE_VIOLATION:
            raise BotYaConectado(_MENSAJE_BOT_YA_CONECTADO) from None
        raise


_MENSAJE_BOT_YA_CONECTADO = "Este bot de Telegram ya está conectado a otro negocio"


async def _guardar(
    pool: Any,
    tenant_id: Any,
    integration_type: str,
    configuracion: dict[str, Any],
    secret: "str | Secreto",
    actor_id: Any,
    bot_id: "str | None",
) -> ResultadoIntegracion:
    async with admin_tx(pool, actor_id) as conn:
        if await conn.fetchval("select id from public.tenants where id = $1", tenant_id) is None:
            raise TenantNoEncontrado("El tenant no existe")
        await exigir_sin_purga(conn, tenant_id, "cargar una integración en")
        if bot_id is not None and await conn.fetchval(
            "select 1 from public.tenant_integrations "
            "where integration_type = $1 and config ->> 'bot_id' = $2 and tenant_id <> $3 limit 1",
            integration_type,
            bot_id,
            tenant_id,
        ):
            raise BotYaConectado(_MENSAJE_BOT_YA_CONECTADO)
        if "webhook_key" not in configuracion:
            existente = await conn.fetchval(
                "select config from public.tenant_integrations "
                "where tenant_id = $1 and integration_type = $2 and professional_id is null",
                tenant_id,
                integration_type,
            )
            previa = (decodificar(existente) or {}).get("webhook_key")
            configuracion["webhook_key"] = previa or str(uuid.uuid4())
        integration_id = await crear_almacen(conn).guardar(tenant_id, integration_type, configuracion, secret)
    return ResultadoIntegracion(
        integration_id=integration_id,
        tenant_id=tenant_id,
        integration_type=integration_type,
        webhook_key=configuracion["webhook_key"],
    )


@dataclass(frozen=True)
class IntegracionSinUso:
    """Una integración de Calendar sin uso reciente. Nunca lleva la credencial ni la configuración."""

    integration_id: uuid.UUID
    tenant_id: uuid.UUID
    professional_id: uuid.UUID
    ultimo_uso: datetime
    dias_sin_uso: int


# Solo lectura y solo columnas no sensibles: ni `secret_id` ni `config`. Una fila sin credencial (baja del profesional
# o purga del negocio) no es un permiso vivo y no se lista. `<` estricto: un uso de exactamente
# `dias` días atrás todavía no es "más de `dias` días".
_SQL_SIN_USO = (
    "select id as integration_id, tenant_id, professional_id, last_used_at "
    "from public.tenant_integrations "
    "where integration_type = 'google_calendar' and professional_id is not null "
    "and secret_id is not null and last_used_at < $1 "
    "order by last_used_at asc, id asc limit $2"
)


async def listar_integraciones_de_calendario_sin_uso(
    pool: Any,
    *,
    actor_id: Any = None,
    ahora: datetime | None = None,
    dias: Any = DIAS_SIN_USO_POR_DEFECTO,
    limit: Any = _LIMITE_POR_DEFECTO,
) -> list[IntegracionSinUso]:
    """Integraciones de Google Calendar sin uso hace más de `dias` días (90 por defecto), de todos los negocios.

    Las más viejas primero. `dias` es un entero entre 1 y 3650 y `limit` entre 1 y el máximo del paginado; si no,
    `DatosInvalidos` sin tocar la base. Es solo lectura: devuelve identificadores y la fecha del último uso, nunca
    la credencial de Vault.
    """
    if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= DIAS_SIN_USO_MAXIMO:
        raise DatosInvalidos(f"dias debe ser un entero entre 1 y {DIAS_SIN_USO_MAXIMO}")
    validar_paginacion(limit, 0)
    referencia = ahora or datetime.now(UTC)
    async with admin_tx(pool, actor_id) as conn:
        filas = await conn.fetch(_SQL_SIN_USO, referencia - timedelta(days=dias), limit)
    return [
        IntegracionSinUso(
            integration_id=f["integration_id"],
            tenant_id=f["tenant_id"],
            professional_id=f["professional_id"],
            ultimo_uso=f["last_used_at"],
            dias_sin_uso=(referencia - f["last_used_at"]).days,
        )
        for f in filas
    ]
