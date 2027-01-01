"""Soporte de los tests de staff: conexión falsa que habla el SQL de `staff` y un cliente de Auth Admin simulado.

Datos ficticios. No hay emails reales: la invitación recibe un dominio reservado `.invalid`.
"""

import json
import uuid
from datetime import datetime, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import httpx
from asyncpg.exceptions import CheckViolationError
from platform_auth import SupabaseAuthAdmin, VerificadorJWT

from dashboard_backend import staff as s
from dashboard_backend.app import crear_app
from dashboard_backend.tests.soporte import AUD, SECRETO, ConnFalsa, PoolFalso, SupabaseSimulado, config_prueba

MENSAJE_ULTIMO_OWNER = "No se puede eliminar, desactivar ni quitar is_owner al último owner activo del tenant x"
MENSAJE_SIN_DESTINATARIO = "el negocio no puede quedar sin ningún destinatario de avisos por email"


class ConnStaff(ConnFalsa):
    def __init__(self):
        super().__init__()
        self.staff: dict[uuid.UUID, dict] = {}
        self.auditoria: list[tuple] = []
        self.identidades: dict[uuid.UUID, dict] = {}  # lo que devolvería get_tenant_staff_identity
        self.ultimo_owner = False  # simula que el trigger de la base rechaza el cambio
        self.sin_destinatario = False  # simula el rechazo de la garantía de destinatarios de avisos
        self.cuentas: dict[str, uuid.UUID] = {}  # lo que devolvería buscar_cuenta_por_email
        self.pertenencias: dict[uuid.UUID, dict] = {}  # cuenta -> su fila en este negocio (id, is_active, aceptada)

    def agregar(self, *, is_owner=False, is_active=True, permisos=(), es_yo=False, pendiente=False) -> uuid.UUID:
        i = uuid.uuid4()
        self.staff[i] = {
            "id": i,
            "is_owner": is_owner,
            "is_active": is_active,
            "es_yo": es_yo,
            "invitacion_pendiente": pendiente,
            "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),  # noqa: UP017
            "permission_keys": sorted(permisos),
        }
        return i

    def sentencias_de_escritura(self) -> list[str]:
        return [x for x in self.sentencias() if x.lstrip().lower().startswith(("update", "delete", "insert"))]

    async def fetchrow(self, sql, *args):
        if "from public.tenants t" in sql:  # la sesión viva: el `is_owner` del estado que configuró el test
            return {**self.estado_tenant, "is_owner": self.estado_staff["is_owner"]}
        if sql == s.SQL_OBJETIVO:
            self.ejecutado.append((sql, args))
            return self.staff.get(args[1])
        if sql in (s.SQL_CAMBIAR_OWNER, s.SQL_CAMBIAR_ACTIVO):
            self.ejecutado.append((sql, args))
            if self.ultimo_owner:
                raise CheckViolationError(MENSAJE_ULTIMO_OWNER)
            if self.sin_destinatario:
                raise CheckViolationError(MENSAJE_SIN_DESTINATARIO)
            fila = self.staff[args[1]]
            if sql == s.SQL_CAMBIAR_ACTIVO and args[2] and not fila["is_active"]:
                fila["invitacion_pendiente"] = True  # lo hace la base: reactivar pide aceptar de nuevo
            fila["is_owner" if sql == s.SQL_CAMBIAR_OWNER else "is_active"] = args[2]
            return fila
        if sql == getattr(s, "SQL_INVITADA", None):
            self.ejecutado.append((sql, args))
            fila = self.staff.get(args[1])
            if fila is None or not fila["is_active"] or not fila["invitacion_pendiente"]:
                return None
            return {
                "auth_user_id": fila.get("auth_user_id"),
                "display_name": fila.get("display_name"),
                "is_owner": fila["is_owner"],
            }
        if "insert into public.tenant_users" in sql:
            self.ejecutado.append((sql, args))
            return None if args[1] in self.pertenencias else {"id": uuid.uuid4()}
        if "aceptada_at is not null as aceptada from public.tenant_users" in " ".join(sql.split()):
            self.ejecutado.append((sql, args))
            return self.pertenencias.get(args[1])
        return await super().fetchrow(sql, *args)

    def _conocidas(self, email, cuenta):
        """Las filas del equipo cuyo email, como lo ve el negocio, es `email`."""
        filas = []
        for c, p in self.pertenencias.items():
            visto = self.identidades.get(p["id"], {}).get("email")
            if c == cuenta and (visto is None or visto.lower() == email):
                filas.append({**p, "auth_user_id": c, "is_owner": False})
        vinculadas = {p["id"] for p in self.pertenencias.values()}
        for i, d in self.identidades.items():
            if i not in vinculadas and i in self.staff and (d.get("email") or "").lower() == email:
                f = self.staff[i]
                filas.append(
                    {
                        "id": i,
                        "auth_user_id": None,
                        "is_owner": f["is_owner"],
                        "is_active": f["is_active"],
                        "aceptada": not f["invitacion_pendiente"],
                    }
                )
        return filas

    async def fetch(self, sql, *args):
        if "get_tenant_staff_identity" in sql and sql != s.SQL_IDENTIDAD:
            self.ejecutado.append((sql, args))
            return self._conocidas(args[1], args[2])
        if sql == s.SQL_LISTAR:
            self.ejecutado.append((sql, args))
            return list(self.staff.values())
        if sql == s.SQL_IDENTIDAD:
            self.ejecutado.append((sql, args))
            return [
                {"tenant_user_id": i, "email": d.get("email"), "nombre": d.get("nombre")}
                for i, d in self.identidades.items()
            ]
        if sql == s.SQL_CATALOGO:
            self.ejecutado.append((sql, args))
            return [{"key": k} for k in self.catalogo_permisos]
        if sql == s.SQL_PERMISOS_DE:
            self.ejecutado.append((sql, args))
            return [{"permission_key": k} for k in self.staff[args[0]]["permission_keys"]]
        if sql == "select key from public.permissions":  # el que usa platform_auth.invitar_staff
            self.ejecutado.append((sql, args))
            return [{"key": k} for k in self.catalogo_permisos]
        return await super().fetch(sql, *args)

    async def fetchval(self, sql, *args):
        if "buscar_cuenta_por_email" in sql:
            self.ejecutado.append((sql, args))
            return self.cuentas.get(args[0])
        if "write_audit_log" in sql:
            self.ejecutado.append((sql, args))
            self.auditoria.append(args)
            return uuid.uuid4()
        return await super().fetchval(sql, *args)

    async def execute(self, sql, *args):
        await super().execute(sql, *args)
        if sql == s.SQL_QUITAR_PERMISOS and self.sin_destinatario:
            raise CheckViolationError(MENSAJE_SIN_DESTINATARIO)
        if sql == s.SQL_QUITAR_PERMISOS:
            fila = self.staff[args[0]]
            fila["permission_keys"] = [k for k in fila["permission_keys"] if k in args[1]]
        elif sql == s.SQL_AGREGAR_PERMISOS and args[0] in self.staff:  # (el alta de invitar_staff usa el mismo SQL)
            fila = self.staff[args[0]]
            fila["permission_keys"] = sorted(set(fila["permission_keys"]) | set(args[1]))


class AuthAdminSimulado:
    """`ClienteAuthAdmin` de mentira: devuelve un id fijo o falla como la API real."""

    def __init__(self, auth_user_id: uuid.UUID | None = None, error=None):
        self.auth_user_id = auth_user_id or uuid.uuid4()
        self.error = error
        self.emails: list[str] = []
        self.nombres: list[str | None] = []
        self.emails_de_cuentas: dict[uuid.UUID, str] = {}

    async def invitar_por_email(self, email: str, nombre: str | None = None) -> uuid.UUID:
        self.emails.append(email)
        self.nombres.append(nombre)
        if self.error is not None:
            raise self.error
        return self.auth_user_id

    async def email_de_usuario(self, auth_user_id: uuid.UUID) -> str | None:
        return self.emails_de_cuentas.get(auth_user_id)


def auth_admin_http(auth_user_id: uuid.UUID, estado: int = 200, peticiones: list | None = None) -> SupabaseAuthAdmin:
    """`SupabaseAuthAdmin` real con el HTTP mockeado (para los tests de integración).

    Si se pasa `peticiones`, guarda en ella el cuerpo JSON de cada invitación.
    """

    def _atender(request: httpx.Request) -> httpx.Response:
        if peticiones is not None:
            peticiones.append(json.loads(request.content))
        if estado != 200:
            return httpx.Response(estado, json={"msg": "no"})
        return httpx.Response(200, json={"id": str(auth_user_id)})

    return SupabaseAuthAdmin(
        "https://supabase.ejemplo.test",
        "service-role-de-prueba",
        http=httpx.AsyncClient(transport=httpx.MockTransport(_atender)),
    )


def app_staff(*, pool=None, cliente_admin=None, cliente_email=None):
    """App con el pool falso (o el real, si se pasa `pool`). Devuelve `(app, conn)`."""
    conn = None
    if pool is None:
        conn = ConnStaff()
        pool = PoolFalso()
        pool.conn = conn
    app = crear_app(
        config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        cliente_auth=SupabaseSimulado().cliente(),
        cliente_admin=cliente_admin,
        cliente_email=cliente_email,
        configurar_observabilidad=False,
    )
    return app, conn


class CorreoSimulado:
    """Cliente de email de mentira: guarda lo enviado; con `falla` lanza como lo haría el proveedor."""

    def __init__(self, falla: Exception | None = None):
        self.falla = falla
        self.enviados: list[dict] = []

    async def enviar(self, destino, asunto, texto, **kwargs):
        if self.falla is not None:
            raise self.falla
        self.enviados.append({"destino": destino, "asunto": asunto, "texto": texto, **kwargs})

    async def cerrar(self) -> None:
        return None
