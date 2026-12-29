"""Soporte común de los tests del admin-backend: tokens efímeros, pool falso y Supabase Auth simulado.

Nada de claves reales: el secreto del JWT y las claves se generan en cada corrida.
"""

import base64
import datetime
import json
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx
import jwt
from platform_auth import VerificadorJWT
from platform_tenancy.testing import TransaccionPorExecute
from turnos_sesion import MarcaSesion
from turnos_sesion.cookies import sesion_de_acceso
from turnos_supabase_proxy import ClienteSupabaseAuth

from admin_backend.app import crear_app
from admin_backend.config import Config

AUD = "authenticated"
# El `session_id` de los tokens de prueba (Supabase lo pone en todos): el mismo salvo que un test pida otro.
SESION_DE_PRUEBA = "sesion-de-prueba"
SECRETO = secrets.token_urlsafe(48)
ANON_KEY = "anon-" + secrets.token_urlsafe(24)
ORIGEN = "https://admin.ejemplo.test"
SUPABASE_URL = "https://supabase.ejemplo.test"
BASE = "https://api-admin.ejemplo.test"
MOTIVO = "revision de soporte"


def token(
    *,
    user_id=None,
    tenant_id=None,
    is_owner=False,
    is_platform_admin=True,
    aal="aal2",
    exp=600,
    totp_hace=0,
    amr=None,
    session_id=SESION_DE_PRUEBA,
):
    """JWT firmado. Por defecto el código TOTP se verificó ahora; `totp_hace` son los segundos desde entonces, `None`
    lo quita y `amr` reemplaza el claim entero (para probar formas raras)."""
    ahora = int(time.time())
    if amr is None and totp_hace is not None:
        amr = [{"method": "totp", "timestamp": ahora - totp_hace}, {"method": "password", "timestamp": ahora - 600}]
    claims = {
        "sub": str(user_id or uuid.uuid4()),
        "aud": AUD,
        "role": "authenticated",
        "exp": int(time.time()) + exp,
        "aal": aal,
        "tenant_id": None if tenant_id is None else str(tenant_id),
        "is_owner": is_owner,
        "is_platform_admin": is_platform_admin,
    }
    if session_id is not None:
        claims["session_id"] = session_id
    if amr is not None:
        claims["amr"] = amr
    return jwt.encode(claims, SECRETO, algorithm="HS256")


def bearer(**kwargs) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(**kwargs)}"}


class ConnFalsa(TransaccionPorExecute):
    """Conexión asyncpg mínima: registra lo ejecutado; `es_admin` controla la confirmación en vivo."""

    def __init__(self):
        self.ejecutado: list[tuple[str, tuple]] = []
        self.es_admin = True
        self.ping_falla = False
        self.audit_falla = False
        self.auditados: list[tuple] = []

    async def execute(self, sql, *args):
        self.ejecutado.append((sql, args))

    async def fetchrow(self, sql, *args):
        self.ejecutado.append((sql, args))
        if "platform_admins" in sql:
            return {"existe": True} if self.es_admin else None
        return None

    async def fetchval(self, sql, *args):
        if "cuenta_tiene_otro_negocio" in sql:  # rechazo transitorio del alta: no está en otro negocio
            return False
        if "write_audit_log" in sql:
            if self.audit_falla:
                raise ConnectionError("audit caído")
            self.auditados.append(args)
            return uuid.uuid4()
        if self.ping_falla:
            raise ConnectionError("detalle interno de la base: no debe filtrarse")
        return 1


class PoolFalso:
    def __init__(self):
        self.conn = ConnFalsa()

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


def _acceso_sin_firma_valida() -> str:
    """Un access token con la forma de un JWT y el `session_id` de prueba, pero que no verifica (firma inválida)."""

    def parte(datos: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(datos).encode()).decode().rstrip("=")

    return f"{parte({'alg': 'none'})}.{parte({'session_id': SESION_DE_PRUEBA})}.{secrets.token_urlsafe(8)}"


def sesion_json(access=None, refresh=None, expires_in=3600, factores=()):
    return {
        "access_token": access or _acceso_sin_firma_valida(),
        "refresh_token": refresh or "refresco-" + secrets.token_urlsafe(12),
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {"id": str(uuid.uuid4()), "factors": [dict(f) for f in factores]},
    }


class SupabaseSimulado:
    """Transporte HTTP simulado de Supabase Auth: registra cada request y responde lo configurado."""

    def __init__(self):
        self.llamadas: list[httpx.Request] = []
        self.rutas: dict[tuple[str, str], object] = {}
        self.cliente_http = httpx.AsyncClient(transport=httpx.MockTransport(self._atender))

    def responder(self, metodo: str, ruta: str, estado: int = 200, cuerpo=None):
        self.rutas[(metodo, ruta)] = (estado, cuerpo)

    def fallar_red(self, metodo: str, ruta: str):
        self.rutas[(metodo, ruta)] = "red"

    def _atender(self, request: httpx.Request) -> httpx.Response:
        self.llamadas.append(request)
        destino = self.rutas.get((request.method, request.url.path))
        if destino is None:
            return httpx.Response(404, json={"msg": "ruta no simulada"})
        if destino == "red":
            raise httpx.ConnectError("sin red", request=request)
        estado, cuerpo = destino
        return httpx.Response(estado, json=cuerpo) if cuerpo is not None else httpx.Response(estado)

    def cuerpo(self, indice=-1):
        return json.loads(self.llamadas[indice].content or b"{}")

    def cliente(self) -> ClienteSupabaseAuth:
        return ClienteSupabaseAuth(SUPABASE_URL, ANON_KEY, http=self.cliente_http)


class AuthAdminFalso:
    """Auth Admin API simulada (invitaciones): registra a quién se invitó."""

    def __init__(self, falla: bool = False):
        self.falla = falla
        self.invitados: list[str] = []
        self.nombres: list[str | None] = []

    async def invitar(self, email: str, nombre: str | None = None) -> uuid.UUID:
        if self.falla:
            from platform_admin import ErrorInvitacion

            raise ErrorInvitacion("simulado")
        self.invitados.append(email)
        self.nombres.append(nombre)
        return uuid.uuid4()


def config_prueba(**cambios) -> Config:
    base = {
        "database_url": "postgresql://no-se-usa@localhost/x",
        "readonly_database_url": "postgresql://no-se-usa-ro@localhost/x",
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": ANON_KEY,
        "admin_origin": ORIGEN,
    }
    base.update(cambios)
    return Config(**base)


def app_de_prueba(
    *,
    supabase: SupabaseSimulado | None = None,
    pool=None,
    pool_readonly=None,
    auth_admin=None,
    config: Config | None = None,
):
    supabase = supabase or SupabaseSimulado()
    pool = pool or PoolFalso()
    pool_readonly = pool_readonly or PoolFalso()
    app = crear_app(
        config or config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        pool_readonly=pool_readonly,
        cliente_auth=supabase.cliente(),
        cliente_auth_admin=auth_admin or AuthAdminFalso(),
        configurar_observabilidad=False,
    )
    return app, supabase, pool


class _TransporteConActividad(httpx.ASGITransport):
    """La cookie de actividad es obligatoria: el pedido que lleva la sesión (cookie de acceso o de refresco, o
    `Bearer`) y no la de actividad recibe una marca recién firmada para esa sesión, y así los tests que no hablan de la
    duración de la sesión se leen como un navegador con sesión abierta. Los de la cookie ausente piden
    `http(app, completar_actividad=False)`."""

    def __init__(self, app, **opciones):
        super().__init__(app=app, **opciones)
        self._app = app

    async def handle_async_request(self, request):
        cookies = getattr(getattr(self._app.state, "auth", None), "cookies", None)
        galletas = request.headers.get("cookie", "")
        if cookies is None:
            return await super().handle_async_request(request)
        bearer = request.headers.get("authorization", "")
        con_sesion = (
            f"{cookies.acceso}=" in galletas or f"{cookies.refresco}=" in galletas or bearer.startswith("Bearer ")
        )
        if con_sesion and f"{cookies.actividad}=" not in galletas:
            marca = MarcaSesion.nueva(cookies.reloj())
            acceso = next(
                (c.split("=", 1)[1] for c in galletas.split("; ") if c.startswith(f"{cookies.acceso}=")), None
            ) or bearer.removeprefix("Bearer ")
            sesion = sesion_de_acceso(acceso) or SESION_DE_PRUEBA
            nueva = f"{cookies.actividad}={cookies._firmada(marca, sesion)}"
            request.headers["cookie"] = f"{galletas}; {nueva}" if galletas else nueva
        return await super().handle_async_request(request)


def http(app, *, completar_actividad: bool = True, **opciones) -> httpx.AsyncClient:
    clase = _TransporteConActividad if completar_actividad else httpx.ASGITransport
    transporte = clase(app=app, **opciones)
    return httpx.AsyncClient(transport=transporte, base_url=BASE)


# Filas completas como las devuelve `turnos_queries` (para las vistas de impersonación).
TENANT_FILAS = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
OTRO_FILAS = uuid.UUID("00000000-0000-0000-0000-0000000000bb")
INICIO_FILAS = datetime.datetime.fromisoformat("2026-03-02T12:00:00+00:00")
FIN_FILAS = datetime.datetime.fromisoformat("2026-03-02T12:30:00+00:00")
CREADO_FILAS = datetime.datetime.fromisoformat("2026-01-05T09:30:00+00:00")


def fila_booking_lista():
    return {
        "id": OTRO_FILAS,
        "tenant_id": TENANT_FILAS,
        "end_customer_id": OTRO_FILAS,
        "service_id": OTRO_FILAS,
        "professional_id": OTRO_FILAS,
        "start_at": INICIO_FILAS,
        "end_at": FIN_FILAS,
        "status": "pending",
        "deposit_status": "not_required",
        "booking_pack_id": None,
        "pending_expires_at": FIN_FILAS,
        "created_at": CREADO_FILAS,
        "customer_name": None,
        "service_name": "Corte",
        "professional_name": "Ana",
    }


def fila_booking_detalle():
    fila = fila_booking_lista()
    fila.update(
        google_calendar_event_id=None,
        customer_phone="+5491100000000",
        service_duration_minutes=30,
        service_price=Decimal("2500.00"),
    )
    return fila


def fila_cliente():
    return {
        "id": OTRO_FILAS,
        "tenant_id": TENANT_FILAS,
        "channel": None,
        "phone": None,
        "name": "Luz",
        "deleted_at": None,
        "created_at": CREADO_FILAS,
    }


def fila_servicio():
    return {
        "id": OTRO_FILAS,
        "tenant_id": TENANT_FILAS,
        "name": "Corte",
        "duration_minutes": 30,
        "price": Decimal("2500.00"),
        "deposit_amount": None,
        "is_active": True,
        "created_at": CREADO_FILAS,
    }


def fila_profesional():
    return {
        "id": OTRO_FILAS,
        "tenant_id": TENANT_FILAS,
        "name": "Ana",
        "is_active": True,
        "tenant_user_id": None,
        "created_at": CREADO_FILAS,
    }


def fila_pack():
    return {
        "id": OTRO_FILAS,
        "tenant_id": TENANT_FILAS,
        "end_customer_id": OTRO_FILAS,
        "service_id": OTRO_FILAS,
        "total_sessions": 5,
        "used_sessions": 1,
        "origin": "purchase",
        "payment_status": "paid",
        "expires_at": None,
        "created_at": CREADO_FILAS,
    }


_ID_HEXADECIMAL = re.compile(r"[0-9a-f]{32,}")
_MARCA_DE_TIEMPO = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}[0-9:.+Z-]*")


def apariciones(valor: str, *datos) -> list[str]:
    """Textos y claves de `datos` que contienen `valor`, para comprobar que un número no se filtró.

    No mira identificadores (UUID y hashes hexadecimales) ni marcas de tiempo: son aleatorios y pueden traer
    cualquier racha de dígitos. Los textos con JSON se recorren campo por campo."""
    encontrados: list[str] = []

    def recorrer(dato):
        if isinstance(dato, dict):
            for par in dato.items():
                recorrer(par)
        elif isinstance(dato, (list, tuple, set)):
            for item in dato:
                recorrer(item)
        elif (anidado := _como_json(dato)) is not None:
            recorrer(anidado)
        elif not isinstance(dato, (uuid.UUID, datetime.date)) and valor in str(dato) and not _es_aleatorio(str(dato)):
            encontrados.append(str(dato))

    recorrer(datos)
    return encontrados


def _como_json(dato):
    if not isinstance(dato, str) or dato[:1] not in ("{", "["):
        return None
    try:
        return json.loads(dato)
    except json.JSONDecodeError:
        return None


def _es_aleatorio(texto: str) -> bool:
    if _ID_HEXADECIMAL.fullmatch(texto) or _MARCA_DE_TIEMPO.fullmatch(texto):
        return True
    try:
        uuid.UUID(texto)
    except ValueError:
        return False
    return True
