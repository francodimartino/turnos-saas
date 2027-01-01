"""Soporte común de los tests del web-backend: pool y conexión falsos y el cliente HTTP en proceso.

Los dobles devuelven lo mismo que la base real: las claves son los alias del SQL y donde la base da null, el doble
da `None`. La lógica de las consultas no se prueba contra el doble sino en `test_integracion`, contra Postgres.
"""

import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal

import httpx
from platform_tenancy.testing import TransaccionPorExecute
from turnos_dominio.limites import SQL_ANTICIPACION_MAXIMA
from turnos_email import ConfigEmail
from turnos_proteccion_login import ConfigIp

from web_backend import consultas_acceso as sql_acceso
from web_backend.app import crear_app
from web_backend.config import (
    REINTENTOS_EMAIL,
    TIMEOUT_EMAIL_CONEXION_SEG,
    TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG,
    TIMEOUT_EMAIL_TOTAL_SEG,
    Config,
)
from web_backend.tests.soporte_acceso import NO_MANEJADA, EmailFalso, EstadoAcceso, TurnstileFalso
from web_backend.tests.soporte_reservas import EstadoReservas

ORIGEN = "https://agendemos.ar"
SUPABASE_URL = "https://proyecto.supabase.co"
BASE = "https://reservas-api.ejemplo.test"
UTC = timezone.utc  # noqa: UP017 - datetime.UTC no existe en Python 3.10

TENANT_A = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
TENANT_B = uuid.UUID("bbbbbbbb-0000-4000-8000-000000000002")
SERVICIO_1 = uuid.UUID("11111111-0000-4000-8000-000000000001")
SERVICIO_2 = uuid.UUID("11111111-0000-4000-8000-000000000002")
PROFESIONAL_1 = uuid.UUID("22222222-0000-4000-8000-000000000001")
PROFESIONAL_2 = uuid.UUID("22222222-0000-4000-8000-000000000002")
LOGO_A = f"{TENANT_A}/logo-{'a' * 32}.png"
CAMPOS_DE_TURNO_PROPIO = {
    "codigo",
    "id",
    "atendia_antes",
    "profesional_atiende",
    "servicio",
    "profesional",
    "inicio",
    "fin",
    "estado",
    "inicio_propuesto",
    "resultado_cambio",
    "fin_propuesto",
    "cambio_vence_en",
}
# Generada en cada corrida: no es una credencial.
CLAVE_HMAC = secrets.token_hex(24)


def negocio_a() -> dict:
    """Fila de `SQL_NEGOCIO` de un negocio con todo cargado."""
    return {
        "nombre": "Estética Sol",
        "direccion": "Av. Siempreviva 742",
        "color_principal": "#112233",
        "color_secundario": "#AABBCC",
        "logo_ruta": LOGO_A,
    }


def negocio_vacio() -> dict:
    """Fila de `SQL_NEGOCIO` de un negocio sin settings de marca: la base da null en cada columna."""
    return {
        "nombre": "Barbería Luna",
        **dict.fromkeys(("direccion", "color_principal", "color_secundario", "logo_ruta")),
    }


def fila_catalogo(
    servicio, profesional, *, nombre_s="Corte", duracion=30, precio="1500", nombre_p="Ana", articulo="un"
) -> dict:
    return {
        "servicio_id": servicio,
        "servicio": nombre_s,
        "article": articulo,
        "duration_minutes": duracion,
        "price": Decimal(precio),
        "profesional_id": profesional,
        "profesional": nombre_p,
    }


class ConnFalsa(TransaccionPorExecute):
    """Conexión asyncpg mínima: despacha por el SQL y registra lo ejecutado."""

    def __init__(self):
        self.ejecutado: list[tuple[str, tuple]] = []
        self.acceso = EstadoAcceso()
        self.reservas = EstadoReservas(self.acceso, AHORA)
        # Orden de lo ocurrido: BEGIN y COMMIT de las transacciones y las llamadas externas de los dobles.
        self.bitacora: list[str] = []
        # slug -> fila de resolver_slug_tenant. La función solo devuelve tenants `active`: un negocio suspendido, dado
        # de baja o inexistente simplemente no está acá.
        self.slugs: dict[str, dict] = {
            "sol": {"tenant_id": TENANT_A, "nombre": "Estética Sol", "slug_vigente": "sol", "reemplazado": False},
            "sol-viejo": {"tenant_id": TENANT_A, "nombre": "Estética Sol", "slug_vigente": "sol", "reemplazado": True},
            "luna": {"tenant_id": TENANT_B, "nombre": "Barbería Luna", "slug_vigente": "luna", "reemplazado": False},
        }
        self.negocio: dict | None = negocio_a()
        self.catalogo: list[dict] = [fila_catalogo(SERVICIO_1, PROFESIONAL_1)]
        self.aviso_minimo: str | None = None  # `settings ->> 'booking_min_notice_minutes'`
        self.par_reservable = True
        self.negocios_inexistentes: set[uuid.UUID] = set()  # `anticipacion_maxima_dias` no encuentra la fila
        self.falla_anticipacion: BaseException | None = None  # la lectura de `anticipacion_maxima_dias` levanta esto
        self.falla_renovacion = False  # `SQL_RENOVAR_USO_SESION` levanta un error de la base
        self.error: BaseException | None = None  # se lanza en cualquier consulta (base caída, rol sin permiso...)

    async def execute(self, sql, *args):
        self.ejecutado.append((sql, args))
        self.bitacora.append(sql)
        if sql == "BEGIN":
            self.reservas.comenzar()
        elif sql == "ROLLBACK":
            self.reservas.deshacer()
        self.reservas.execute(sql, args)
        self.acceso.execute(sql, args)
        if sql == sql_acceso.SQL_RENOVAR_USO_SESION:
            if self.falla_renovacion:
                raise RuntimeError("la renovación del último uso falló")
            self.acceso.renovar_uso(*args)
        if "app.current_tenant_id" in sql:
            self.acceso.fijar_contexto(*args)
        elif sql in ("COMMIT", "ROLLBACK"):
            self.acceso.fijar_contexto("", "")  # el contexto vale hasta el fin de la transacción

    def _revisar(self, sql, args):
        self.ejecutado.append((sql, args))
        if self.error is not None:
            raise self.error

    async def fetchrow(self, sql, *args):
        self._revisar(sql, args)
        respuesta = self.acceso.fetchrow(sql, args)
        if respuesta is NO_MANEJADA:
            respuesta = self.reservas.fetchrow(sql, args)
        if respuesta is not NO_MANEJADA:
            return respuesta
        if sql == SQL_ANTICIPACION_MAXIMA:
            if self.falla_anticipacion is not None:
                raise self.falla_anticipacion
            if args[0] not in self.negocios_inexistentes:
                return (self.reservas.settings.get(args[0], {}).get("booking_max_advance_days"),)
            return None
        if "resolver_slug_tenant" in sql:
            return self.slugs.get(args[0])
        if "booking_min_notice_minutes" in sql:
            return {"aviso_minimo": self.aviso_minimo}
        if "from public.tenants" in sql:
            return self.negocio
        if "from public.professional_services" in sql:
            return {"existe": 1} if self.par_reservable else None
        return None

    async def fetch(self, sql, *args):
        self._revisar(sql, args)
        respuesta = self.acceso.fetch(sql, args)
        if respuesta is NO_MANEJADA:
            respuesta = self.reservas.fetch(sql, args)
        if respuesta is not NO_MANEJADA:
            return respuesta
        if "from public.professional_services" in sql:
            return self.catalogo
        return []

    async def fetchval(self, sql, *args):
        self._revisar(sql, args)
        respuesta = self.acceso.fetchval(sql, args)
        if respuesta is NO_MANEJADA:
            respuesta = self.reservas.fetchval(sql, args)
        return 1 if respuesta is NO_MANEJADA else respuesta

    def sentencias(self) -> list[str]:
        return [s for s, _ in self.ejecutado]


class PoolFalso:
    def __init__(self):
        self.conn = ConnFalsa()
        self.adquisiciones = 0
        self.error_al_adquirir: BaseException | None = None

    @asynccontextmanager
    async def acquire(self):
        self.adquisiciones += 1
        if self.error_al_adquirir is not None:
            raise self.error_al_adquirir
        yield self.conn


def config_prueba(**cambios) -> Config:
    base = {
        "database_url": "postgresql://no-se-usa@localhost/x",
        "web_origin": ORIGEN,
        "supabase_url": SUPABASE_URL,
        "clave_hmac": CLAVE_HMAC,
        "email": ConfigEmail(
            api_key="re_de_prueba",
            remitente="no-responder@agendemos.ar",
            timeout_conexion=TIMEOUT_EMAIL_CONEXION_SEG,
            timeout_total=TIMEOUT_EMAIL_TOTAL_SEG,
            max_reintentos=REINTENTOS_EMAIL,
            tope_espera=TIMEOUT_EMAIL_ESPERA_MAXIMA_SEG,
        ),
        "turnstile_secret": "secreto-de-prueba",
        "ip": ConfigIp(header="cf-connecting-ip"),
    }
    base.update(cambios)
    return Config(**base)


AHORA = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)  # lunes 12:00 en Buenos Aires


def app_de_prueba(*, pool=None, config: Config | None = None, reloj=None):
    """La app con el pool falso y los dobles de Turnstile y del email (en `app.state.turnstile` y `.cliente_email`)."""
    pool = pool or PoolFalso()
    # Con un pool real (integración) no hay bitácora de la conexión falsa: los dobles llevan la suya.
    bitacora = pool.conn.bitacora if hasattr(pool, "conn") else []
    app = crear_app(
        config or config_prueba(),
        pool=pool,
        reloj=reloj or (lambda: AHORA),
        configurar_observabilidad=False,
        turnstile=TurnstileFalso(bitacora),
        cliente_email=EmailFalso(bitacora),
    )
    return app, pool


def http(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE)
