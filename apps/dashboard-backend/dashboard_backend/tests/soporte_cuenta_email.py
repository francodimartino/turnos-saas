"""Soporte de los tests del cambio de email de la cuenta: solicitudes en memoria, Auth Admin y correo simulados.

Datos ficticios con dominios reservados; los tokens salen del enlace que recibe el email nuevo, como en la vida real.
"""

import re
import uuid
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

from asyncpg.exceptions import CheckViolationError, UniqueViolationError
from platform_auth import VerificadorJWT
from turnos_email import ErrorEmail

from dashboard_backend import cambio_email as c
from dashboard_backend.app import crear_app
from dashboard_backend.tests.soporte import AUD, SECRETO, ConnFalsa, PoolFalso, SupabaseSimulado, config_prueba


class ConnSolicitudes(ConnFalsa):
    """Habla el SQL de `cambio_email` sobre solicitudes en memoria, con las reglas de la base (una vigente por persona,
    token único, aislamiento por negocio: como con la RLS, solo se ve lo del negocio fijado en la transacción).

    Cada cuenta tiene una ficha distinta en cada negocio; sus negocios son `self.negocios`."""

    def __init__(self):
        super().__init__()
        self.personas: dict[tuple[uuid.UUID, uuid.UUID], uuid.UUID] = {}  # (negocio, auth_user_id) -> tenant_users.id
        self.contexto: str | None = None  # `app.current_tenant_id` de la transacción en curso
        self.solicitudes: dict[uuid.UUID, dict] = {}
        self.ahora = datetime.now(timezone.utc)  # noqa: UP017
        self.email_rechazado_por_la_base = False

    def persona(self, tenant_id: uuid.UUID, auth_user_id: uuid.UUID) -> uuid.UUID:
        return self.personas.setdefault((tenant_id, auth_user_id), uuid.uuid4())

    def _visible(self, tenant_id: uuid.UUID) -> bool:
        return self.contexto == str(tenant_id)

    def de(self, persona_id: uuid.UUID) -> list[dict]:
        return [s for s in self.solicitudes.values() if s["persona"] == persona_id]

    def vigentes(self, persona_id: uuid.UUID) -> list[dict]:
        return [s for s in self.de(persona_id) if s["usada_at"] is None]

    def por_hash(self, hash_: str) -> dict | None:
        return next((s for s in self.solicitudes.values() if s["token_hash"] == hash_), None)

    async def fetchrow(self, sql, *args):
        if sql == c.SQL_PERSONA:
            self.ejecutado.append((sql, args))
            return {"id": self.persona(args[0], args[1])} if self._visible(args[0]) else None
        if sql == c.SQL_BUSCAR:
            self.ejecutado.append((sql, args))
            fila = self.por_hash(args[1])
            if fila is None or fila["tenant"] != args[0] or not self._visible(args[0]):
                return None
            dueno = next(a for (_, a), p in self.personas.items() if p == fila["persona"])
            return {
                "id": fila["id"],
                "email_nuevo": fila["email_nuevo"],
                "usada": fila["usada_at"] is not None,
                "vencida": fila["expira_at"] <= self.ahora,
                "auth_user_id": dueno,
            }
        return await super().fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        if sql == c.SQL_CREAR:
            self.ejecutado.append((sql, args))
            tenant, persona, email, hash_, horas = args
            assert self._visible(tenant), "la RLS rechazaría la fila: no es el negocio del contexto"
            if self.email_rechazado_por_la_base:
                raise CheckViolationError("solicitudes_cambio_email_email_formato")
            if self.vigentes(persona) or self.por_hash(hash_):
                raise UniqueViolationError("solicitudes_cambio_email_una_vigente_uidx")
            nueva = uuid.uuid4()
            self.solicitudes[nueva] = {
                "id": nueva,
                "tenant": tenant,
                "persona": persona,
                "email_nuevo": email,
                "token_hash": hash_,
                "expira_at": self.ahora + timedelta(hours=horas),
                "usada_at": None,
            }
            return nueva
        if sql == c.SQL_USAR:
            self.ejecutado.append((sql, args))
            fila = self.solicitudes.get(args[1])
            if fila is None or fila["tenant"] != args[0] or not self._visible(args[0]) or fila["usada_at"] is not None:
                return None
            fila["usada_at"] = self.ahora
            return fila["id"]
        return await super().fetchval(sql, *args)

    async def execute(self, sql, *args):
        await super().execute(sql, *args)
        if "set_config('app.current_tenant_id'" in sql:
            self.contexto = str(args[0])
        elif sql == c.SQL_DESCARTAR_DE_LA_CUENTA:
            # La función de la base borra las pendientes de cada ficha de la cuenta del actor, en cualquier estado.
            actor = next(str(a[-1]) for s, a in reversed(self.ejecutado) if "app.current_actor_id" in s)
            for (_, cuenta), ficha in self.personas.items():
                if str(cuenta) == actor:
                    for fila in self.vigentes(ficha):
                        del self.solicitudes[fila["id"]]
        elif sql == c.SQL_DESCARTAR:
            fila = self.solicitudes.get(args[1])
            if fila is not None and fila["tenant"] == args[0] and self._visible(args[0]) and fila["usada_at"] is None:
                del self.solicitudes[args[1]]


class AuthAdminSimulado:
    """`ClienteCambioEmail` de mentira: registra los cambios o falla como la API real."""

    def __init__(self, error=None):
        self.error = error
        self.cambios: list[tuple[uuid.UUID, str]] = []

    async def cambiar_email(self, auth_user_id: uuid.UUID, email_nuevo: str) -> None:
        if self.error is not None:
            raise self.error
        self.cambios.append((auth_user_id, email_nuevo))


class CorreoSimulado:
    """Cliente de email de mentira: guarda cada mensaje y falla cuando se le pide."""

    def __init__(self):
        self.enviados: list[dict] = []
        self.falla: dict[str, bool] = {}  # asunto-que-contiene -> falla
        self.cerrado = False

    async def enviar(self, destino, asunto, texto, html=None, *, clave_idempotencia=None, cabeceras=None):
        if any(parte in asunto and falla for parte, falla in self.falla.items()):
            raise ErrorEmail(estado_http=502)
        self.enviados.append(
            {
                "destino": destino,
                "asunto": asunto,
                "texto": texto,
                "clave": clave_idempotencia,
                "cabeceras": cabeceras,
            }
        )

    async def cerrar(self):
        self.cerrado = True

    def a(self, destino: str) -> list[dict]:
        return [e for e in self.enviados if e["destino"] == destino]

    def token_enviado_a(self, destino: str) -> str:
        """El token que viaja en el enlace del último mensaje de confirmación enviado a `destino`."""
        texto = self.a(destino)[-1]["texto"]
        return re.search(r"#token=([A-Za-z0-9_-]+)", texto).group(1)


def app_cuenta_email(*, supabase=None, admin="por_defecto", correo="por_defecto", config=None, conn=None, pool=None):
    """App con solicitudes en memoria. Devuelve `(app, supabase, conn, admin, correo)`."""
    supabase = supabase or SupabaseSimulado()
    if pool is None:
        pool = PoolFalso()
        pool.conn = conn or ConnSolicitudes()
    admin = AuthAdminSimulado() if admin == "por_defecto" else admin
    correo = CorreoSimulado() if correo == "por_defecto" else correo
    app = crear_app(
        config or config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        cliente_auth=supabase.cliente(),
        cliente_admin=admin,
        cliente_email=correo,
        configurar_observabilidad=False,
    )
    return app, supabase, getattr(pool, "conn", None), admin, correo
