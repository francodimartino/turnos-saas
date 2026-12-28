"""Reaplica los borrados de datos personales que una restauración de backup trajo de vuelta.

Una copia restaurada conserva los datos tal como estaban el día del backup: las personas anonimizadas y los negocios
purgados después vuelven con sus datos. Este script toma la fecha de la copia, busca en `audit_log` las
anonimizaciones (`anonymize_end_customer`) y los pasos de purga de negocio posteriores, y las vuelve a aplicar con las
mismas funciones de la base que usa la aplicación (`anonymize_end_customer`, `purge_tenant_data`): nunca escribe SQL
suelto contra las tablas. Es idempotente: correrlo dos veces deja el mismo resultado.

Por defecto SIMULA: lista lo que haría y no toca la base de destino. Con `--aplicar` ejecuta.

De dónde sale la auditoría. `audit_log` vive en la misma base que se restaura y también vuelve atrás, así que la lista
tiene que salir de una base que todavía la conserve (la instancia anterior a la restauración o una copia con la
auditoría) o de un archivo exportado antes de restaurar:

    # antes de restaurar, contra la base actual
    python scripts/reaplicar_borrados.py --fecha 2026-12-01T09:00:00-03:00 --exportar borrados.json
    # después de restaurar, contra la base restaurada
    python scripts/reaplicar_borrados.py --lista borrados.json              # simulación
    python scripts/reaplicar_borrados.py --lista borrados.json --aplicar    # reaplica

`--fecha` es el instante de la copia (ISO 8601; con hora hay que indicar la zona o `Z`; un día solo vale 00:00 UTC).
Los registros desde ese instante inclusive se reaplican: reaplicar de más es inocuo por la idempotencia.

Conexiones (variables de entorno; nunca por argumento). Cada una usa el rol de login con el mínimo permiso:

- `REAPLICAR_AUDITORIA_URL`: rol `platform_admin`, de la base que conserva la auditoría. Solo con `--fecha`.
- `REAPLICAR_ANONIMIZACION_URL`: rol `dashboard_service` de la base restaurada. Anonimiza con el negocio en contexto
  (el aislamiento por negocio lo hace cumplir la base); en `audit_log` queda como actor `staff` sin actor_id.
- `REAPLICAR_PURGA_URL`: rol `purge_job` de la base restaurada. Ejecuta `purge_tenant_data`; el negocio queda en
  `purging` y el Cron Job de purga diaria termina el resto (cuentas de Auth, logo y estado `purged`). Es también el
  único rol con permiso para `marcar_borrado_reaplicado`, que deja en `audit_log` la constancia de cada borrado
  reaplicado (una sola fila por borrado: repetir la corrida no agrega filas).

Constancia. Una purga y su constancia van en la misma transacción: si la constancia falla, la purga se deshace y el
registro queda `fallida` con motivo `constancia_fallida`. La anonimización corre con otro rol (otra conexión), así que
no puede compartir transacción: se anonimiza y después se deja la constancia (con un reintento). Si no se logra, el
registro queda `fallida` con motivo `constancia_fallida` y el resumen lo informa; al volver a correr, la
anonimización es idempotente y la constancia se completa. Los registros omitidos no llevan constancia: no se borró nada.

Salida: un resumen JSON en stdout (cantidades y, por registro, estado y motivo; ids, sin datos personales). Código de
salida: 0 sin fallas, 1 si alguna reaplicación falló (se puede volver a correr), 2 por un error de uso o de
configuración (`error <codigo>: <mensaje>` en stderr).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

UTC = timezone.utc  # noqa: UP017  (compatible con Python 3.10)

ESPERA_BLOQUEO_POR_DEFECTO = "5s"
_PATRON_ESPERA = re.compile(r"^[1-9][0-9]{0,5}(ms|s)$")
_TIMEOUT_CONEXION = 15

SQL_ANONIMIZACIONES = (
    "select tenant_id, entity_id, created_at from public.audit_log "
    "where action = 'anonymize_end_customer' and created_at >= $1 order by created_at, id"
)
SQL_PURGAS = (
    "select tenant_id, created_at from public.audit_log "
    "where action = 'tenant_purge_step' "
    "and metadata ->> 'step' in ('anonymize_end_customers', 'mark_tenant_purged') "
    "and created_at >= $1 order by created_at, id"
)
SQL_ESPERA = "select set_config('lock_timeout', $1, true)"
SQL_NEGOCIO = "select set_config('app.current_tenant_id', $1, true)"
SQL_ANONIMIZAR = "select public.anonymize_end_customer($1)"
SQL_PURGAR = "select * from public.purge_tenant_data($1)"
SQL_CONSTANCIA = "select public.marcar_borrado_reaplicado($1, $2, $3, $4)"
MOTIVO_CONSTANCIA = "reaplicado tras restaurar una copia de seguridad"
INTENTOS_CONSTANCIA = 2


class ErrorReaplicado(Exception):
    """Error de dominio con código estable: el script lo muestra y sale con 2, nunca con un traceback."""

    def __init__(self, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


@dataclass(frozen=True)
class Anonimizacion:
    tenant_id: uuid.UUID
    end_customer_id: uuid.UUID
    registrada: datetime


@dataclass(frozen=True)
class Purga:
    tenant_id: uuid.UUID
    registrada: datetime


@dataclass(frozen=True)
class Plan:
    desde: datetime
    anonimizaciones: list[Anonimizacion]
    purgas: list[Purga]


@dataclass(frozen=True)
class Item:
    tipo: str  # "anonimizacion" | "purga"
    tenant_id: uuid.UUID
    end_customer_id: uuid.UUID | None
    estado: str  # "pendiente" | "aplicada" | "omitida" | "fallida"
    motivo: str | None = None
    detalle: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Resultado:
    items: list[Item]

    def _contar(self, estado: str) -> int:
        return sum(1 for i in self.items if i.estado == estado)

    @property
    def aplicadas(self) -> int:
        return self._contar("aplicada")

    @property
    def omitidas(self) -> int:
        return self._contar("omitida")

    @property
    def fallidas(self) -> int:
        return self._contar("fallida")

    @property
    def pendientes(self) -> int:
        return self._contar("pendiente")


# ---------------------------------------------------------------------------
# fecha y plan
# ---------------------------------------------------------------------------
def parsear_fecha(texto: str, ahora: datetime | None = None) -> datetime:
    """Instante de la copia restaurada, con zona. Un día solo vale 00:00 UTC; una hora sin zona se rechaza."""
    limpio = (texto or "").strip()
    if not limpio:
        raise ErrorReaplicado("fecha_invalida", "falta la fecha de la copia restaurada")
    solo_dia = re.fullmatch(r"\d{4}-\d{2}-\d{2}", limpio) is not None
    try:
        fecha = datetime.fromisoformat(limpio[:-1] + "+00:00" if limpio.endswith(("Z", "z")) else limpio)
    except ValueError:
        raise ErrorReaplicado(
            "fecha_invalida", "la fecha no es ISO 8601 (AAAA-MM-DD o AAAA-MM-DDThh:mm:ss+hh:mm)"
        ) from None
    if fecha.tzinfo is None:
        if not solo_dia:
            raise ErrorReaplicado("fecha_invalida", "la fecha con hora necesita zona horaria (Z o +hh:mm)")
        fecha = fecha.replace(tzinfo=UTC)
    if fecha > (ahora or datetime.now(UTC)):
        raise ErrorReaplicado("fecha_futura", "la fecha de la copia no puede ser futura")
    return fecha


def armar_plan(
    desde: datetime, filas_anonimizaciones: Sequence[Mapping[str, Any]], filas_purgas: Sequence[Mapping[str, Any]]
) -> Plan:
    """Plan sin duplicados y en orden cronológico.

    Se descartan los registros sin negocio o sin persona. Una persona de un negocio que también se purga no se lista
    aparte: la purga ya la anonimiza.
    """
    purgas: dict[uuid.UUID, Purga] = {}
    for fila in sorted(filas_purgas, key=lambda f: f["created_at"]):
        tenant = fila["tenant_id"]
        if tenant is not None and tenant not in purgas:
            purgas[tenant] = Purga(tenant, fila["created_at"])
    personas: dict[tuple[uuid.UUID, uuid.UUID], Anonimizacion] = {}
    for fila in sorted(filas_anonimizaciones, key=lambda f: f["created_at"]):
        tenant, persona = fila["tenant_id"], fila["entity_id"]
        if tenant is None or persona is None or tenant in purgas:
            continue
        personas.setdefault((tenant, persona), Anonimizacion(tenant, persona, fila["created_at"]))
    return Plan(desde, list(personas.values()), list(purgas.values()))


async def leer_plan(conn: Any, desde: datetime) -> Plan:
    """Lee de `audit_log` lo registrado desde `desde` (conexión con el rol `platform_admin`)."""
    try:
        anonimizaciones = await conn.fetch(SQL_ANONIMIZACIONES, desde)
        purgas = await conn.fetch(SQL_PURGAS, desde)
    except Exception as error:  # noqa: BLE001  (cualquier falla de la base es un error de dominio)
        raise ErrorReaplicado("auditoria_inaccesible", f"no se pudo leer audit_log ({type(error).__name__})") from None
    return armar_plan(desde, anonimizaciones, purgas)


def plan_a_json(plan: Plan) -> str:
    return json.dumps(
        {
            "version": 1,
            "desde": plan.desde.isoformat(),
            "anonimizaciones": [
                {
                    "tenant_id": str(x.tenant_id),
                    "end_customer_id": str(x.end_customer_id),
                    "registrada": x.registrada.isoformat(),
                }
                for x in plan.anonimizaciones
            ],
            "purgas": [{"tenant_id": str(x.tenant_id), "registrada": x.registrada.isoformat()} for x in plan.purgas],
        },
        indent=2,
    )


def _uuid(valor: Any) -> uuid.UUID:
    if not isinstance(valor, str):
        raise ValueError("no es un texto")
    return uuid.UUID(valor)


def _instante(valor: Any) -> datetime:
    if not isinstance(valor, str):
        raise ValueError("no es un texto")
    fecha = datetime.fromisoformat(valor)
    if fecha.tzinfo is None:
        raise ValueError("sin zona")
    return fecha


def plan_desde_json(texto: str) -> Plan:
    """Lee una lista exportada; cualquier defecto de forma es `lista_invalida`."""
    try:
        datos = json.loads(texto)
        if not isinstance(datos, dict):
            raise ValueError("no es un objeto")
        anonimizaciones = [
            Anonimizacion(_uuid(x["tenant_id"]), _uuid(x["end_customer_id"]), _instante(x["registrada"]))
            for x in datos["anonimizaciones"]
        ]
        purgas = [Purga(_uuid(x["tenant_id"]), _instante(x["registrada"])) for x in datos["purgas"]]
        return Plan(_instante(datos["desde"]), anonimizaciones, purgas)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ErrorReaplicado(
            "lista_invalida", "la lista exportada está dañada o no tiene el formato esperado"
        ) from None


# ---------------------------------------------------------------------------
# reaplicar
# ---------------------------------------------------------------------------
def clasificar(error: BaseException) -> tuple[str, str]:
    """Estado y motivo de una falla: lo que es esperable tras restaurar se omite; el resto falla y se informa."""
    sqlstate = getattr(error, "sqlstate", None)
    mensaje = str(error)
    if sqlstate is None:
        return "fallida", "base_inaccesible"
    if sqlstate == "55P03":
        return "fallida", "bloqueada"
    if sqlstate == "P0002" or (sqlstate == "42501" and "tenant mismatch" in mensaje):
        return "omitida", "no_existe"
    if sqlstate == "23514" and "purga rechazada" in mensaje:
        return "omitida", "no_purgable"
    if sqlstate == "42501":
        return "fallida", "sin_permiso"
    return "fallida", "error_base"


class _FallaConstancia(Exception):
    """La constancia en `audit_log` no se pudo dejar; la transacción que la contenía se deshace."""


async def _dejar_constancia(conn: Any, tenant_id: uuid.UUID, recurso: str, recurso_id: uuid.UUID) -> None:
    try:
        await conn.fetchval(SQL_CONSTANCIA, tenant_id, recurso, recurso_id, MOTIVO_CONSTANCIA)
    except Exception as error:  # noqa: BLE001
        raise _FallaConstancia from error


async def _constancia_aparte(conn: Any, tenant_id: uuid.UUID, recurso: str, recurso_id: uuid.UUID, espera: str) -> bool:
    """Constancia en su propia transacción (con reintento). Devuelve si quedó."""
    for _ in range(INTENTOS_CONSTANCIA):
        try:
            async with conn.transaction():
                await conn.execute(SQL_ESPERA, espera)
                await _dejar_constancia(conn, tenant_id, recurso, recurso_id)
            return True
        except Exception:  # noqa: BLE001, S112  (se reintenta y, si no se logra, el resumen lo informa)
            continue
    return False


async def _anonimizar(conn: Any, conn_constancia: Any, item: Anonimizacion, espera: str) -> Item:
    try:
        async with conn.transaction():
            await conn.execute(SQL_ESPERA, espera)
            await conn.execute(SQL_NEGOCIO, str(item.tenant_id))
            await conn.execute(SQL_ANONIMIZAR, item.end_customer_id)
    except Exception as error:  # noqa: BLE001
        estado, motivo = clasificar(error)
        return Item("anonimizacion", item.tenant_id, item.end_customer_id, estado, motivo)
    if not await _constancia_aparte(conn_constancia, item.tenant_id, "end_customers", item.end_customer_id, espera):
        return Item("anonimizacion", item.tenant_id, item.end_customer_id, "fallida", "constancia_fallida")
    return Item("anonimizacion", item.tenant_id, item.end_customer_id, "aplicada")


async def _purgar(conn: Any, item: Purga, espera: str) -> Item:
    try:
        async with conn.transaction():
            await conn.execute(SQL_ESPERA, espera)
            filas = await conn.fetch(SQL_PURGAR, item.tenant_id)
            await _dejar_constancia(conn, item.tenant_id, "tenants", item.tenant_id)
    except _FallaConstancia:
        return Item("purga", item.tenant_id, None, "fallida", "constancia_fallida")
    except Exception as error:  # noqa: BLE001
        estado, motivo = clasificar(error)
        return Item("purga", item.tenant_id, None, estado, motivo)
    detalle = {
        "cuentas_pendientes": sum(1 for f in filas if f["auth_user_id"] is not None),
        "logo_pendiente": any(f["logo_ruta"] is not None for f in filas),
    }
    return Item("purga", item.tenant_id, None, "aplicada", None, detalle)


async def reaplicar(
    plan: Plan,
    conn_anonimizacion: Any,
    conn_purga: Any,
    *,
    aplicar: bool,
    espera_bloqueo: str = ESPERA_BLOQUEO_POR_DEFECTO,
) -> Resultado:
    """Reaplica el plan, un registro por vez y cada uno en su transacción: una falla no corta a los demás.

    Con `aplicar=False` no usa ninguna de las dos conexiones. Primero las purgas y después las personas.
    """
    if not _PATRON_ESPERA.match(espera_bloqueo):
        raise ErrorReaplicado("espera_invalida", "la espera de bloqueo es un número seguido de ms o s (p. ej. 5s)")
    items: list[Item] = []
    for purga in plan.purgas:
        if aplicar:
            items.append(await _purgar(conn_purga, purga, espera_bloqueo))
        else:
            items.append(Item("purga", purga.tenant_id, None, "pendiente"))
    for anonimizacion in plan.anonimizaciones:
        if aplicar:
            items.append(await _anonimizar(conn_anonimizacion, conn_purga, anonimizacion, espera_bloqueo))
        else:
            items.append(Item("anonimizacion", anonimizacion.tenant_id, anonimizacion.end_customer_id, "pendiente"))
    return Resultado(items)


def resumen_a_json(resultado: Resultado) -> str:
    return json.dumps(
        {
            "aplicadas": resultado.aplicadas,
            "omitidas": resultado.omitidas,
            "fallidas": resultado.fallidas,
            "pendientes": resultado.pendientes,
            "items": [
                {
                    "tipo": i.tipo,
                    "tenant_id": str(i.tenant_id),
                    "end_customer_id": str(i.end_customer_id) if i.end_customer_id else None,
                    "estado": i.estado,
                    "motivo": i.motivo,
                    "detalle": i.detalle,
                }
                for i in resultado.items
            ],
        },
        indent=2,
    )


# ---------------------------------------------------------------------------
# línea de comandos
# ---------------------------------------------------------------------------
async def _conectar(env: Mapping[str, str], variable: str) -> Any:
    dsn = env.get(variable)
    if not dsn:
        raise ErrorReaplicado("falta_configuracion", f"falta la variable de entorno {variable}")
    try:
        from turnos_config import ConfigInvalida, exigir_tls_en_dsn

        exigir_tls_en_dsn(dsn, variable, env, verificar_certificado=True)
    except ConfigInvalida as error:
        raise ErrorReaplicado("falta_configuracion", str(error)) from None
    try:
        import asyncpg

        # statement_cache_size=0: compatible con el pooler de Supabase en modo transacción.
        return await asyncpg.connect(dsn, statement_cache_size=0, timeout=_TIMEOUT_CONEXION)
    except Exception as error:  # noqa: BLE001
        raise ErrorReaplicado(
            "base_inaccesible", f"no se pudo conectar con {variable} ({type(error).__name__})"
        ) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Reaplica borrados de datos personales tras restaurar un backup.")
    parser.add_argument("--fecha", help="instante de la copia restaurada (ISO 8601); lee la auditoría de la base")
    parser.add_argument("--lista", help="archivo exportado con --exportar (en lugar de --fecha)")
    parser.add_argument("--exportar", metavar="ARCHIVO", help="solo escribe la lista de lo posterior a --fecha")
    parser.add_argument("--aplicar", action="store_true", help="ejecuta (sin esto solo simula)")
    parser.add_argument("--espera-bloqueo", default=ESPERA_BLOQUEO_POR_DEFECTO, help="tope de espera por un bloqueo")
    return parser


def _leer_archivo(ruta: str) -> str:
    return Path(ruta).read_text(encoding="utf-8")


def _escribir_archivo(ruta: str, texto: str) -> None:
    Path(ruta).write_text(texto, encoding="utf-8")


async def _ejecutar(argumentos: argparse.Namespace, env: Mapping[str, str]) -> int:
    if argumentos.fecha and argumentos.lista:
        raise ErrorReaplicado("fecha_o_lista_exclusivas", "se usa --fecha o --lista, no las dos")
    if not argumentos.fecha and not argumentos.lista:
        raise ErrorReaplicado(
            "fecha_o_lista_requerida", "falta --fecha (lee la auditoría) o --lista (archivo exportado)"
        )
    if argumentos.exportar and (argumentos.aplicar or not argumentos.fecha):
        raise ErrorReaplicado("exportar_incompatible", "--exportar va con --fecha y sin --aplicar")

    if argumentos.lista:
        try:
            texto = _leer_archivo(argumentos.lista)
        except (OSError, UnicodeDecodeError):
            raise ErrorReaplicado("lista_invalida", "no se pudo leer el archivo de la lista") from None
        plan = plan_desde_json(texto)
    else:
        desde = parsear_fecha(argumentos.fecha)
        auditoria = await _conectar(env, "REAPLICAR_AUDITORIA_URL")
        try:
            plan = await leer_plan(auditoria, desde)
        finally:
            await auditoria.close()

    if argumentos.exportar:
        try:
            _escribir_archivo(argumentos.exportar, plan_a_json(plan))
        except OSError:
            raise ErrorReaplicado("lista_invalida", "no se pudo escribir el archivo de la lista") from None
        print(f"exportadas {len(plan.anonimizaciones)} anonimizaciones y {len(plan.purgas)} purgas")
        return 0

    if not argumentos.aplicar:
        resultado = await reaplicar(plan, None, None, aplicar=False, espera_bloqueo=argumentos.espera_bloqueo)
    else:
        anonimizacion = await _conectar(env, "REAPLICAR_ANONIMIZACION_URL")
        try:
            purga = await _conectar(env, "REAPLICAR_PURGA_URL")
            try:
                resultado = await reaplicar(
                    plan, anonimizacion, purga, aplicar=True, espera_bloqueo=argumentos.espera_bloqueo
                )
            finally:
                await purga.close()
        finally:
            await anonimizacion.close()
    print(resumen_a_json(resultado))
    return 1 if resultado.fallidas else 0


async def principal(argv: Sequence[str], env: Mapping[str, str]) -> int:
    try:
        argumentos = _parser().parse_args(list(argv))
        return await _ejecutar(argumentos, env)
    except ErrorReaplicado as error:
        print(f"error {error.codigo}: {error.mensaje}", file=sys.stderr)
        return 2
    except SystemExit as salida:  # argparse: argumento desconocido o ayuda
        return int(salida.code or 0) if isinstance(salida.code, int) else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(sys.argv[1:], os.environ)))
