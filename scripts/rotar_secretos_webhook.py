"""Rota los secretos de webhook de los bots de Telegram que tienen menos de 64 caracteres.

El bot rechaza con 401 un `webhook_secret` de menos de 64 caracteres (`turnos_bot.webhook`), y la carga del panel solo
acepta de 64 a 256 (`platform_admin.integraciones`). Un negocio cargado antes de ese mínimo quedó con un secreto corto
guardado y su bot no recibe nada. Este script lo corrige: genera un secreto nuevo, lo guarda en el Vault con la misma
función que usa el panel (`store_tenant_integration`, vía `platform_secrets`; la base separa el secreto del webhook
del token) y vuelve a registrar el webhook en
Telegram con `setWebhook`, para que Telegram mande el secreto nuevo.

Por defecto SIMULA: lista cada negocio afectado con el largo de su secreto (nunca el secreto ni el token) y no
cambia nada. Con `--aplicar` ejecuta. Es idempotente: un negocio cuyo secreto ya tiene 64 o más no se toca, así que
correrlo de nuevo solo reintenta a los que fallaron; sin negocios afectados termina con éxito.

    python scripts/rotar_secretos_webhook.py --url-bot https://bot.agendemos.ar              # simulación
    python scripts/rotar_secretos_webhook.py --url-bot https://bot.agendemos.ar --aplicar    # rota

`--url-bot` es la URL pública del servicio del bot (la misma a la que Telegram ya apunta); el script le agrega
`/api/bot/telegram/<webhook_key>` de cada negocio.

Orden por negocio, todo en una transacción de `platform_admin` con un candado propio (dos corridas a la vez no rotan
dos veces el mismo negocio): se relee el secreto, se guarda el nuevo y se llama a `setWebhook`. Si `setWebhook`
falla, la transacción se revierte y el secreto anterior queda como estaba; el negocio queda como fallido y la
próxima corrida lo reintenta. Un negocio que falla no frena a los demás.

Conexiones (variables de entorno; nunca por argumento), cada una con el rol de login de mínimo permiso:

- `ROTAR_WEBHOOK_ADMIN_URL`: rol `platform_admin`. Lista las integraciones y guarda el secreto nuevo.
- `ROTAR_WEBHOOK_BOT_URL`: rol `bot_service`. Lee el token y el secreto vigente de cada negocio, con ese negocio en
  contexto (`platform_admin` no tiene permiso sobre la lectura de secretos; el secreto del webhook solo lo lee el bot).

Salida: un resumen JSON en stdout con las cantidades y, por negocio, id, largo anterior, estado y motivo. Jamás
imprime ni registra el secreto anterior, el nuevo ni el token del bot. Código de salida: 0 sin fallas, 1 si algún
negocio falló (se puede volver a correr), 2 por un error de uso o de configuración (`error <codigo>: <mensaje>` en
stderr).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import logging
import os
import re
import secrets
import sys
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

RAIZ = Path(__file__).resolve().parent.parent


def _habilitar_importaciones() -> None:
    """Sin los paquetes instalados, agrega las raíces de `pythonpath` de pyproject.toml (corrida desde el repo)."""
    if importlib.util.find_spec("platform_tenancy") is not None and importlib.util.find_spec("turnos_bot") is not None:
        return
    texto = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    bloque = texto.split("[tool.pytest.ini_options]")[1].split("pythonpath = [")[1].split("]")[0]
    for raiz in reversed(re.findall(r'"([^"]+)"', bloque)):
        ruta = str(RAIZ / raiz)
        if ruta not in sys.path:
            sys.path.insert(0, ruta)


_habilitar_importaciones()

import httpx  # noqa: E402
from platform_notifications import BASE_URL_OFICIAL, ErrorEnvio, TelegramAdapter  # noqa: E402
from platform_secrets import ErrorSecretos, Secreto, crear_almacen  # noqa: E402
from platform_tenancy import admin_tx, crear_pool, tenant_tx  # noqa: E402
from turnos_bot.webhook import LARGO_MINIMO_SECRETO_WEBHOOK  # noqa: E402
from turnos_config import ConfigInvalida, exigir_tls_en_dsn  # noqa: E402
from turnos_seguridad_http import transporte_seguro_para  # noqa: E402

TIPO_TELEGRAM = "telegram_bot"
BYTES_SECRETO_NUEVO = 64  # token_urlsafe(64) da 86 caracteres [A-Za-z0-9_-], dentro del rango de 64 a 256
_RE_CODIGO_TELEGRAM = re.compile(r"[A-Za-z0-9_]{1,20}")

SQL_LISTAR = (
    "select id, tenant_id, config from public.tenant_integrations "
    "where integration_type = 'telegram_bot' and professional_id is null and secret_id is not null "
    "order by tenant_id, id"
)
SQL_CANDADO = "select pg_try_advisory_xact_lock(hashtextextended($1, 0))"


class ErrorRotacion(Exception):
    """Error de dominio con código estable: el script lo muestra y sale con 2, nunca con un traceback."""

    def __init__(self, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


@dataclass(frozen=True)
class Integracion:
    integration_id: uuid.UUID
    tenant_id: uuid.UUID
    config: dict[str, Any]


@dataclass(frozen=True)
class Credencial:
    """El JSON del secret ya leído. Nunca se imprime: `__repr__` no muestra nada."""

    datos: dict[str, Any] = field(repr=False)

    @property
    def bot_token(self) -> str:
        return str(self.datos["bot_token"])

    @property
    def largo_secreto(self) -> int:
        return len(self.datos["webhook_secret"])


@dataclass(frozen=True)
class Item:
    tenant_id: uuid.UUID
    estado: str  # "pendiente" | "rotado" | "ya_bien" | "fallido"
    largo_anterior: int | None = None
    motivo: str | None = None


@dataclass(frozen=True)
class Resultado:
    items: list[Item]

    def _contar(self, estado: str) -> int:
        return sum(1 for i in self.items if i.estado == estado)

    @property
    def rotados(self) -> int:
        return self._contar("rotado")

    @property
    def fallidos(self) -> int:
        return self._contar("fallido")

    @property
    def ya_bien(self) -> int:
        return self._contar("ya_bien")

    @property
    def pendientes(self) -> int:
        return self._contar("pendiente")


LectorCredencial = Callable[[Integracion], Awaitable["Credencial | None"]]
FabricaAdaptador = Callable[[Secreto], TelegramAdapter]


def _silenciar_clientes_http() -> None:
    """httpx escribe la URL completa de cada pedido a nivel INFO, y la de Telegram lleva el token del bot."""
    for nombre in ("httpx", "httpcore"):
        logging.getLogger(nombre).setLevel(logging.WARNING)


class _FalloRotacion(Exception):
    """Revierte la transacción del negocio y lleva el motivo (sin ningún valor secreto)."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


# ---------------------------------------------------------------------------
# validaciones y funciones puras
# ---------------------------------------------------------------------------
def generar_secreto() -> str:
    """Secreto aleatorio criptográfico: 86 caracteres de `A-Za-z0-9_-`."""
    return secrets.token_urlsafe(BYTES_SECRETO_NUEVO)


def validar_url_bot(url: str | None) -> str:
    """Base https del bot, sin ruta, credenciales ni parámetros; devuelve la base sin barra final."""
    texto = (url or "").strip().rstrip("/")
    if not texto:
        raise ErrorRotacion("url_invalida", "falta --url-bot (p. ej. https://bot.<dominio>)")
    try:
        partes = urlsplit(texto)
        host = partes.hostname
        partes.port  # noqa: B018  (levanta ValueError si el puerto es inválido)
    except ValueError:
        raise ErrorRotacion("url_invalida", "--url-bot no es una URL válida") from None
    if (
        partes.scheme != "https"
        or not host
        or partes.username
        or partes.password
        or partes.path
        or partes.query
        or partes.fragment
    ):
        raise ErrorRotacion("url_invalida", "--url-bot debe ser https://<host> sin ruta, credenciales ni parámetros")
    return texto


def _decodificar_json(valor: Any) -> Any:
    if isinstance(valor, (str, bytes, bytearray)):
        return json.loads(valor)
    return valor


def _config_de(valor: Any) -> dict[str, Any] | None:
    try:
        config = _decodificar_json(valor)
    except (ValueError, RecursionError):
        return None
    return config if isinstance(config, dict) else None


def credencial_desde_texto(texto: str | None) -> Credencial | None:
    """`None` salvo un JSON objeto con `bot_token` de texto no vacío y `webhook_secret` de texto (puede ser vacío)."""
    if texto is None:
        return None
    try:
        datos = json.loads(texto)
    except (ValueError, RecursionError):
        return None
    if not isinstance(datos, dict):
        return None
    token, secreto = datos.get("bot_token"), datos.get("webhook_secret")
    if not (isinstance(token, str) and token and isinstance(secreto, str)):
        return None
    return Credencial(datos)


def _webhook_key(config: dict[str, Any]) -> str | None:
    valor = config.get("webhook_key")
    if not isinstance(valor, str):
        return None
    try:
        return str(uuid.UUID(valor))
    except ValueError:
        return None


def _motivo_de_envio(error: ErrorEnvio) -> str:
    codigo = error.codigo if _RE_CODIGO_TELEGRAM.fullmatch(error.codigo or "") else "desconocido"
    return f"telegram_{codigo}"


def _motivo_de_base(error: BaseException) -> str:
    sqlstate = getattr(error, "sqlstate", None)
    return f"base_{sqlstate}" if isinstance(sqlstate, str) and re.fullmatch(r"[0-9A-Z]{5}", sqlstate) else "base_error"


# ---------------------------------------------------------------------------
# lectura
# ---------------------------------------------------------------------------
async def listar_integraciones(pool_admin: Any) -> list[Integracion]:
    """Integraciones de Telegram con credencial, una por fila, sin repetir ids ni filas de config ilegible."""
    try:
        async with admin_tx(pool_admin) as conn:
            filas = await conn.fetch(SQL_LISTAR)
    except Exception as error:  # noqa: BLE001  (cualquier falla de la base es un error de dominio)
        raise ErrorRotacion(
            "base_inaccesible", f"no se pudieron listar las integraciones ({type(error).__name__})"
        ) from None
    vistas: set[uuid.UUID] = set()
    resultado: list[Integracion] = []
    for fila in filas:
        if fila["id"] in vistas:
            continue
        vistas.add(fila["id"])
        resultado.append(Integracion(fila["id"], fila["tenant_id"], _config_de(fila["config"]) or {}))
    return resultado


def lector_de_credencial(pool_bot: Any) -> LectorCredencial:
    """Lee el token y el secreto del webhook de la integración, con el negocio en contexto (rol `bot_service`).

    Se guardan por separado (`get_integration_secret` da `{bot_token}`; `get_integration_webhook_secret`, el secreto):
    acá se juntan en memoria con la forma que espera `Credencial`, y se vuelven a separar al guardar.
    """

    async def leer(integracion: Integracion) -> Credencial | None:
        async with tenant_tx(pool_bot, integracion.tenant_id) as conn:
            almacen = crear_almacen(conn)
            secreto = await almacen.obtener(integracion.integration_id)
            webhook = await almacen.obtener_secreto_webhook(integracion.integration_id)
        texto = None if secreto is None else secreto.revelar()
        if texto is not None:
            try:
                datos = json.loads(texto)
            except ValueError:
                datos = None
            if isinstance(datos, dict):
                # Sin secreto guardado queda vacío: se rota, igual que uno corto.
                datos["webhook_secret"] = "" if webhook is None else webhook.revelar()
                texto = json.dumps(datos)
        return credencial_desde_texto(texto)

    return leer


# ---------------------------------------------------------------------------
# rotación
# ---------------------------------------------------------------------------
async def _rotar_uno(
    integracion: Integracion,
    base_url: str,
    pool_admin: Any,
    leer: LectorCredencial,
    fabrica: FabricaAdaptador,
) -> Item:
    tenant = integracion.tenant_id
    clave = _webhook_key(integracion.config)
    if clave is None:
        return Item(tenant, "fallido", None, "webhook_key_invalida")
    try:
        async with admin_tx(pool_admin) as conn:
            if not await conn.fetchval(SQL_CANDADO, f"rotar_webhook:{tenant}"):
                return Item(tenant, "fallido", None, "ocupado")
            # Relectura bajo el candado: si otra corrida ya lo rotó, no se vuelve a tocar.
            actual = await leer(integracion)
            if actual is None:
                return Item(tenant, "fallido", None, "credencial_invalida")
            largo = actual.largo_secreto
            if largo >= LARGO_MINIMO_SECRETO_WEBHOOK:
                return Item(tenant, "ya_bien", largo)
            nuevo = generar_secreto()
            datos = dict(actual.datos)
            datos["webhook_secret"] = nuevo
            try:
                await crear_almacen(conn).guardar(tenant, TIPO_TELEGRAM, integracion.config, json.dumps(datos))
            except ErrorSecretos:
                raise _FalloRotacion("almacen_secretos") from None
            adaptador = fabrica(Secreto(actual.bot_token))
            try:
                await adaptador.registrar_webhook(f"{base_url}/api/bot/telegram/{clave}", nuevo)
            except ErrorEnvio as error:
                # El `raise` revierte la transacción: el secreto anterior queda guardado.
                raise _FalloRotacion(_motivo_de_envio(error)) from None
            return Item(tenant, "rotado", largo)
    except _FalloRotacion as fallo:
        return Item(tenant, "fallido", None, fallo.motivo)
    except Exception as error:  # noqa: BLE001  (una falla de un negocio no frena a los demás)
        return Item(tenant, "fallido", None, _motivo_de_base(error))


async def rotar(
    integraciones: Sequence[Integracion],
    base_url: str,
    pool_admin: Any,
    leer: LectorCredencial,
    fabrica: FabricaAdaptador,
    *,
    aplicar: bool,
) -> Resultado:
    """Simula o rota, un negocio por vez. Con `aplicar=False` no escribe en la base ni llama a Telegram."""
    _silenciar_clientes_http()
    leidas: list[tuple[Integracion, Credencial | None, str | None]] = []
    for integracion in integraciones:
        try:
            leidas.append((integracion, await leer(integracion), None))
        except Exception as error:  # noqa: BLE001
            leidas.append((integracion, None, _motivo_de_base(error)))

    # Un mismo bot en dos integraciones: rotar una cambiaría el webhook de la otra. No se toca ninguna.
    usos: dict[str, int] = {}
    for _, credencial, _ in leidas:
        if credencial is not None:
            usos[credencial.bot_token] = usos.get(credencial.bot_token, 0) + 1

    items: list[Item] = []
    for integracion, credencial, motivo_lectura in leidas:
        tenant = integracion.tenant_id
        if motivo_lectura is not None:
            items.append(Item(tenant, "fallido", None, motivo_lectura))
        elif credencial is None:
            items.append(Item(tenant, "fallido", None, "credencial_invalida"))
        elif credencial.largo_secreto >= LARGO_MINIMO_SECRETO_WEBHOOK:
            items.append(Item(tenant, "ya_bien", credencial.largo_secreto))
        elif usos[credencial.bot_token] > 1:
            items.append(Item(tenant, "fallido", credencial.largo_secreto, "bot_repetido"))
        elif _webhook_key(integracion.config) is None:
            items.append(Item(tenant, "fallido", credencial.largo_secreto, "webhook_key_invalida"))
        elif not aplicar:
            items.append(Item(tenant, "pendiente", credencial.largo_secreto))
        else:
            items.append(await _rotar_uno(integracion, base_url, pool_admin, leer, fabrica))
    return Resultado(items)


def resumen_a_json(resultado: Resultado, *, aplicar: bool) -> str:
    return json.dumps(
        {
            "modo": "aplicar" if aplicar else "simulacion",
            "rotados": resultado.rotados,
            "fallidos": resultado.fallidos,
            "ya_bien": resultado.ya_bien,
            "pendientes": resultado.pendientes,
            "items": [
                {
                    "tenant_id": str(i.tenant_id),
                    "largo_anterior": i.largo_anterior,
                    "estado": i.estado,
                    "motivo": i.motivo,
                }
                for i in resultado.items
                if i.estado != "ya_bien"
            ],
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# línea de comandos
# ---------------------------------------------------------------------------
async def _abrir_pool(env: Mapping[str, str], variable: str) -> Any:
    dsn = env.get(variable)
    if not dsn:
        raise ErrorRotacion("falta_configuracion", f"falta la variable de entorno {variable}")
    try:
        exigir_tls_en_dsn(dsn, variable, env, verificar_certificado=True)
    except ConfigInvalida as error:
        raise ErrorRotacion("falta_configuracion", str(error)) from None
    try:
        # statement_cache_size=0: compatible con el pooler de Supabase en modo transacción.
        return await crear_pool(dsn, statement_cache_size=0, min_size=1, max_size=2)
    except Exception as error:  # noqa: BLE001
        raise ErrorRotacion(
            "base_inaccesible", f"no se pudo conectar con {variable} ({type(error).__name__})"
        ) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rota los secretos de webhook del bot menores a 64 caracteres.")
    parser.add_argument("--url-bot", help="URL pública del servicio del bot (https://bot.<dominio>)")
    parser.add_argument("--aplicar", action="store_true", help="rota y registra el webhook (sin esto solo simula)")
    return parser


def _cliente_http_oficial() -> httpx.AsyncClient:
    """Cliente HTTP del script: sale por `TransporteSeguro` y solo habla con la Bot API oficial de Telegram."""
    return httpx.AsyncClient(timeout=10.0, transport=transporte_seguro_para(BASE_URL_OFICIAL))


def _fabrica_oficial(cliente: httpx.AsyncClient) -> FabricaAdaptador:
    return lambda token: TelegramAdapter(token, cliente)


async def _ejecutar(
    argumentos: argparse.Namespace, env: Mapping[str, str], fabrica: FabricaAdaptador | None = None
) -> int:
    base_url = validar_url_bot(argumentos.url_bot)
    cliente_http: httpx.AsyncClient | None = None
    if fabrica is None:
        cliente_http = _cliente_http_oficial()
        fabrica = _fabrica_oficial(cliente_http)
    pool_admin = await _abrir_pool(env, "ROTAR_WEBHOOK_ADMIN_URL")
    try:
        pool_bot = await _abrir_pool(env, "ROTAR_WEBHOOK_BOT_URL")
        try:
            integraciones = await listar_integraciones(pool_admin)
            resultado = await rotar(
                integraciones,
                base_url,
                pool_admin,
                lector_de_credencial(pool_bot),
                fabrica,
                aplicar=argumentos.aplicar,
            )
        finally:
            await pool_bot.close()
    finally:
        await pool_admin.close()
        if cliente_http is not None:
            await cliente_http.aclose()
    print(resumen_a_json(resultado, aplicar=argumentos.aplicar))
    return 1 if resultado.fallidos else 0


async def principal(argv: Sequence[str], env: Mapping[str, str]) -> int:
    try:
        argumentos = _parser().parse_args(list(argv))
        return await _ejecutar(argumentos, env)
    except ErrorRotacion as error:
        print(f"error {error.codigo}: {error.mensaje}", file=sys.stderr)
        return 2
    except SystemExit as salida:  # argparse: argumento desconocido o ayuda
        return int(salida.code or 0) if isinstance(salida.code, int) else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(sys.argv[1:], os.environ)))
