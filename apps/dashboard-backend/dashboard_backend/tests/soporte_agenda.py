"""Soporte de los tests de agenda y lista de espera: conexión falsa que habla su SQL.

Datos ficticios: nombres inventados y teléfonos del rango de ejemplo.
"""

import uuid
from datetime import date, datetime, time, timedelta

from platform_auth import VerificadorJWT
from turnos_dominio.consulta import SQL_OCUPADOS, SQL_REGLAS
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import agenda as a
from dashboard_backend import lista_espera as le
from dashboard_backend.app import crear_app
from dashboard_backend.tests.soporte import (
    AUD,
    ORIGEN,
    SECRETO,
    ConnFalsa,
    PoolFalso,
    SupabaseSimulado,
    config_prueba,
    token,
)

LUNES = date(2030, 3, 4)


def hora(h, m=0, dia=LUNES):
    return datetime.combine(dia, time(h, m), tzinfo=ZONA_HORARIA)


class _ConnConPermisos(ConnFalsa):
    """Un staff tiene solo los permisos de `permisos_staff`."""

    async def fetchrow(self, sql, *args):
        if "tenant_user_permissions" in sql and "from public.tenants t" not in sql:
            self.ejecutado.append((sql, args))
            return {**self.estado_staff, "tiene": args[2] in self.permisos_staff}
        return await super().fetchrow(sql, *args)


class ConnAgenda(_ConnConPermisos):
    def __init__(self):
        super().__init__()
        self.tenant = uuid.uuid4()
        self.profesionales: list[dict] = []
        self.reglas: list[dict] = []
        self.turnos: list[dict] = []
        self.ocupados: list[dict] = []
        self.pedidos: list[dict] = []
        self.ajustes = {"anticipacion": None, "maxima": "365"}

    # --- armado de datos ----------------------------------------------------------------------------------------

    def profesional(self, nombre, *franjas, dia_semana=1):
        identificador = uuid.uuid4()
        self.profesionales.append({"id": identificador, "name": nombre})
        for desde, hasta in franjas:
            self.reglas.append(
                {
                    "professional_id": identificador,
                    "day_of_week": dia_semana,
                    "start_time": time(desde),
                    "end_time": time(hasta),
                }
            )
        return identificador

    def turno(self, profesional, inicio, fin):
        """Un turno en pie: cuenta como ocupado y también para la apertura y el cierre."""
        self.turnos.append({"inicio": inicio, "fin": fin})
        self.bloqueo(profesional, inicio, fin)

    def bloqueo(self, profesional, inicio, fin):
        self.ocupados.append({"professional_id": profesional, "inicio": inicio, "fin": fin})

    def pedido(
        self, *, ficha=None, profesional=None, profesionales=None, duracion=30, franja=(time(0), time(23, 59, 59))
    ):
        self.pedidos.append(
            {
                "id": uuid.uuid4(),
                "end_customer_id": ficha or uuid.uuid4(),
                "professional_id": profesional,
                "profesionales": profesionales if profesionales is not None else [p["id"] for p in self.profesionales],
                "duration_minutes": duracion,
                "hora_desde": franja[0],
                "hora_hasta": franja[1],
                "dia": LUNES,
            }
        )

    # --- conexión ------------------------------------------------------------------------------------------------

    async def fetch(self, sql, *args):
        if sql == a.SQL_PROFESIONALES:
            self.ejecutado.append((sql, args))
            return self.profesionales if args[0] == self.tenant else []
        if sql == SQL_REGLAS:
            self.ejecutado.append((sql, args))
            return [r for r in self.reglas if r["professional_id"] in args[0]]
        if sql == SQL_OCUPADOS:
            self.ejecutado.append((sql, args))
            return [o for o in self.ocupados if o["inicio"] < args[2] and o["fin"] > args[1]]
        if sql == a.SQL_TURNOS_DEL_DIA:
            self.ejecutado.append((sql, args))
            return [t for t in self.turnos if args[0] == self.tenant and t["inicio"] < args[2] and t["fin"] > args[1]]
        if sql == a.SQL_PEDIDOS_DEL_DIA:
            self.ejecutado.append((sql, args))
            return [p for p in self.pedidos if args[0] == self.tenant and p["dia"] == args[1]]
        return await super().fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == a.SQL_AJUSTES:
            self.ejecutado.append((sql, args))
            return self.ajustes
        return await super().fetchrow(sql, *args)


class ConnEspera(_ConnConPermisos):
    def __init__(self):
        super().__init__()
        self.tenant = uuid.uuid4()
        self.pedidos: list[dict] = []

    def pedido(self, *, dia=LUNES, estado="activo", profesional=None):
        fila = {
            "id": uuid.uuid4(),
            "end_customer_id": uuid.uuid4(),
            "customer_name": "Persona inventada",
            "customer_phone": "+5491155500101",
            "service_id": uuid.uuid4(),
            "service_name": "Corte",
            "professional_id": profesional,
            "professional_name": None if profesional is None else "Profesional de prueba",
            "dia": dia,
            "franja": "tarde",
            "created_at": hora(8) - timedelta(days=1),
            "estado": estado,
        }
        self.pedidos.append(fila)
        return fila

    def _propio(self, tenant, pedido_id):
        return next((p for p in self.pedidos if tenant == self.tenant and p["id"] == pedido_id), None)

    async def fetch(self, sql, *args):
        if sql == le.SQL_LISTAR:
            self.ejecutado.append((sql, args))
            tenant, dia, hoy, limite, offset = args
            filas = [
                {k: v for k, v in p.items() if k != "estado"}
                for p in self.pedidos
                if tenant == self.tenant and p["estado"] == "activo" and (p["dia"] == dia if dia else p["dia"] >= hoy)
            ]
            return filas[offset : offset + limite]
        return await super().fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == le.SQL_DAR_DE_BAJA:
            self.ejecutado.append((sql, args))
            pedido = self._propio(*args)
            if pedido is None or pedido["estado"] != "activo":
                return None
            pedido["estado"] = "cancelado"
            return {"id": pedido["id"]}
        if sql == le.SQL_EXISTE:
            self.ejecutado.append((sql, args))
            return None if self._propio(*args) is None else {"id": args[1]}
        return await super().fetchrow(sql, *args)


def armar(conn, *, permisos=("view_bookings", "approve_bookings"), owner=False):
    """La app sobre `conn` y los headers de un staff del negocio `conn.tenant` con esos permisos."""
    pool = PoolFalso()
    pool.conn = conn
    conn.estado_tenant = {**conn.estado_tenant, "is_owner": owner}
    conn.permisos_staff = list(permisos)
    conn.estado_staff = {"is_owner": owner, "is_active": True, "tiene": False}
    supabase = SupabaseSimulado()
    app = crear_app(
        config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        cliente_auth=supabase.cliente(),
    )
    cookie = "__Host-dash_acceso=" + token(tenant_id=conn.tenant, is_owner=owner, aal="aal2")
    headers = {"Cookie": cookie, "Origin": ORIGEN}
    return app, headers
