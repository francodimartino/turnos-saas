"""Soporte común de los tests del dashboard-backend: tokens efímeros, pool falso y Supabase Auth simulado.

Nada de claves reales: el secreto del JWT y la anon key se generan en cada corrida.
"""

import base64
import json
import secrets
import time
import uuid
from contextlib import asynccontextmanager

import httpx
import jwt
from platform_auth import VerificadorJWT
from platform_tenancy.testing import TransaccionPorExecute
from turnos_sesion import MarcaSesion
from turnos_sesion.cookies import sesion_de_acceso
from turnos_supabase_proxy import ClienteSupabaseAuth

from dashboard_backend.app import crear_app
from dashboard_backend.config import Config

AUD = "authenticated"
# El `session_id` de los tokens de prueba (Supabase lo pone en todos): el mismo salvo que un test pida otro.
SESION_DE_PRUEBA = "sesion-de-prueba"
SECRETO = secrets.token_urlsafe(48)
ANON_KEY = "anon-" + secrets.token_urlsafe(24)
ORIGEN = "https://panel.ejemplo.test"
SUPABASE_URL = "https://supabase.ejemplo.test"
BASE = "https://api.ejemplo.test"


def token(
    *,
    user_id=None,
    tenant_id=None,
    is_owner=False,
    is_platform_admin=False,
    has_mfa=None,
    aal="aal1",
    exp=600,
    totp_hace=None,
    amr=None,
    session_id=SESION_DE_PRUEBA,
    tiene_negocio=None,
):
    """JWT firmado. `totp_hace` son los segundos desde el último código TOTP verificado (`None`: sin marca) y `amr`
    reemplaza el claim entero (para probar formas raras). `tiene_negocio` sale de `tenant_id` si no se indica.

    El claim `tenant_id` no lo lee la aplicación: lo usa `http` para mandar `X-Negocio-Id`, como hace el panel."""
    ahora = int(time.time())
    if amr is None and totp_hace is not None:
        amr = [{"method": "totp", "timestamp": ahora - totp_hace}, {"method": "password", "timestamp": ahora - 600}]
    claims = {
        "sub": str(user_id or uuid.uuid4()),
        "aud": AUD,
        "role": "authenticated",
        "exp": ahora + exp,
        "aal": aal,
        "tenant_id": None if tenant_id is None else str(tenant_id),
        "is_owner": is_owner,
        "is_platform_admin": is_platform_admin,
        "tiene_negocio": tenant_id is not None if tiene_negocio is None else tiene_negocio,
    }
    if session_id is not None:
        claims["session_id"] = session_id
    if has_mfa is not None:
        claims["has_mfa"] = has_mfa
    if amr is not None:
        claims["amr"] = amr
    if session_id is not None:
        claims["session_id"] = str(session_id)
    return jwt.encode(claims, SECRETO, algorithm="HS256")


class ConnFalsa(TransaccionPorExecute):
    """Conexión asyncpg mínima: registra lo ejecutado y devuelve el estado vivo configurado."""

    def __init__(self):
        self.ejecutado: list[tuple[str, tuple]] = []
        self.estado_tenant = {"status": "active", "is_owner": False, "is_active": True, "aceptada": True}
        # Las pertenencias vigentes de la cuenta, para los pedidos sin `X-Negocio-Id`.
        self.negocios: list[uuid.UUID] = []
        # Las invitaciones que la cuenta todavía no aceptó (ids de `tenant_users`).
        self.invitaciones_pendientes: set[uuid.UUID] = set()
        self.invitaciones_aceptadas: set = set()
        self.estado_staff = {"is_owner": False, "is_active": True, "tiene": True}
        self.ping_falla = False
        self.nombre_negocio = "Negocio de prueba"
        self.auditoria: list[tuple] = []
        self.permisos_staff: list[str] = []
        self.catalogo_permisos = [
            "approve_bookings",
            "delete_customers",
            "edit_prices",
            "manage_customers",
            "manage_schedule",
            "manage_staff",
            "view_bookings",
        ]

    async def execute(self, sql, *args):
        self.ejecutado.append((sql, args))

    async def fetchrow(self, sql, *args):
        self.ejecutado.append((sql, args))
        if "aceptar_pertenencia" in sql:
            pendiente = args[0] in self.invitaciones_pendientes
            if not pendiente and args[0] not in self.invitaciones_aceptadas:
                return None
            return {"tenant_id": uuid.uuid4(), "aceptada_ahora": pendiente}
        if "from public.tenants t" in sql:
            return self.estado_tenant
        if "tenant_user_permissions" in sql:
            return self.estado_staff
        return None

    async def fetch(self, sql, *args):
        self.ejecutado.append((sql, args))
        if "listar_negocios_de_cuenta" in sql:
            return [{"tenant_id": n, "nombre": self.nombre_negocio, "is_owner": False} for n in self.negocios]
        if "listar_invitaciones_de_cuenta" in sql:
            return [{"tenant_user_id": i, "nombre": self.nombre_negocio} for i in self.invitaciones_pendientes]
        if "public.permissions" in sql:
            return [{"permission_key": k} for k in self.catalogo_permisos]
        if "tenant_user_permissions" in sql:
            return [{"permission_key": k} for k in self.permisos_staff]
        return []

    async def fetchval(self, sql, *args):
        if "select name from public.tenants" in sql:
            return self.nombre_negocio
        if "write_audit_log" in sql:
            self.ejecutado.append((sql, args))
            self.auditoria.append(args)
            return uuid.uuid4()
        if self.ping_falla:
            raise ConnectionError("detalle interno de la base: no debe filtrarse")
        return 1

    def sentencias(self) -> list[str]:
        return [s for s, _ in self.ejecutado]


class PoolFalso:
    adquisiciones = 0

    def __init__(self):
        self.conn = ConnFalsa()

    @asynccontextmanager
    async def acquire(self):
        self.adquisiciones += 1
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
        "user": {"id": str(uuid.uuid4()), "email": "persona@ejemplo.test", "factors": [dict(f) for f in factores]},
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


def config_prueba(**cambios) -> Config:
    base = {
        "database_url": "postgresql://no-se-usa@localhost/x",
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": ANON_KEY,
        "dashboard_origin": ORIGEN,
    }
    base.update(cambios)
    return Config(**base)


def app_de_prueba(
    *,
    supabase: SupabaseSimulado | None = None,
    pool=None,
    config: Config | None = None,
    verificador_turnstile=None,
    almacenamiento=None,
):
    supabase = supabase or SupabaseSimulado()
    pool = pool or PoolFalso()
    app = crear_app(
        config or config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        cliente_auth=supabase.cliente(),
        verificador_turnstile=verificador_turnstile,
        almacenamiento=almacenamiento,
        configurar_observabilidad=False,
    )
    return app, supabase, pool


def _negocio_del_token(acceso: str) -> str | None:
    try:
        return jwt.decode(acceso, options={"verify_signature": False}).get("tenant_id")
    except jwt.PyJWTError:
        return None


class _ConNegocio(httpx.ASGITransport):
    """El panel manda `X-Negocio-Id` en cada pedido: acá sale del `tenant_id` del token de prueba."""

    def __init__(self, app, *, completar_negocio: bool = True, **opciones):
        super().__init__(app=app, **opciones)
        self._completar_negocio = completar_negocio

    async def handle_async_request(self, request):
        if self._completar_negocio and "x-negocio-id" not in request.headers:
            acceso = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not acceso:
                galletas = request.headers.get("cookie", "").split("; ")
                acceso = next((c.split("=", 1)[1] for c in galletas if "dash_acceso=" in c), "")
            negocio = _negocio_del_token(acceso) if acceso else None
            if negocio:
                request.headers["X-Negocio-Id"] = negocio
        return await super().handle_async_request(request)


class _TransporteConActividad(_ConNegocio):
    """La cookie de actividad es obligatoria: el pedido que lleva la sesión (cookie de acceso o de refresco, o
    `Bearer`) y no la de actividad recibe una marca recién firmada para esa sesión, y así los tests que no hablan de la
    duración de la sesión se leen como un navegador con sesión abierta. Los de la cookie ausente piden
    `http(app, completar_actividad=False)`."""

    def __init__(self, app, **opciones):
        super().__init__(app, **opciones)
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
    clase = _TransporteConActividad if completar_actividad else _ConNegocio
    transporte = clase(app, **opciones)
    return httpx.AsyncClient(transport=transporte, base_url=BASE)
