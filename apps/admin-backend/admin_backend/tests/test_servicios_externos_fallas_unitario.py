"""Fallas de los servicios externos del admin: siempre un error de dominio, nunca un 500 ni una fuga.

Para Supabase Auth (login, MFA, refresco y cierre de sesión), la Auth Admin API (la invitación del owner, que envía el
email, y los factores TOTP que borra el reset) y la credencial del bot de Telegram (que el admin guarda cifrada en la
base y no consulta a Telegram), cada servicio se simula con un timeout, una respuesta 5xx y una respuesta con el cuerpo
inválido. En cada caso se verifica el estado y el código documentados, que ni la respuesta ni el log contienen el texto
de la excepción, la URL, la clave de servicio ni un secreto, y que una falla en medio de una operación que escribe en la
base la deja como estaba o con su rastro de auditoría. Una acción con reautenticación que falla por el servicio externo
no gasta la ventana: el mismo token vuelve a servir. Sin red ni base real.
"""

import asyncio
import copy
import json
import logging
import secrets
import uuid
from contextlib import asynccontextmanager

import asyncpg
import httpx
import pytest
from platform_auth import SupabaseAuthAdmin

from admin_backend.tests.soporte import (
    ORIGEN,
    SUPABASE_URL,
    ConnFalsa,
    SupabaseSimulado,
    app_de_prueba,
    bearer,
    http,
    sesion_json,
    token,
)

H = {"Origin": ORIGEN}
# Lo que no debe aparecer jamás en una respuesta ni en un log: texto de la excepción, host interno y secreto.
SECRETO = "secreto-" + secrets.token_hex(8)
DETALLE = f"detalle-interno-{secrets.token_hex(4)} host-interno.ejemplo.invalid {SECRETO}"
CLAVE_DE_SERVICIO = "service-role-" + secrets.token_urlsafe(24)
PROHIBIDOS = (DETALLE, "host-interno.ejemplo.invalid", SECRETO, "detalle-interno-", CLAVE_DE_SERVICIO)
EMAIL_OWNER = f"owner-{secrets.token_hex(4)}@ejemplo.invalid"


# --- Las formas de falla -------------------------------------------------------------------------------------------
# Cada una es una función `(request) -> Response` (o que lanza): el transporte de un servicio externo roto.


def _timeout_de_lectura(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout(DETALLE, request=request)


def _timeout_de_conexion(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout(DETALLE, request=request)


def _estado(estado: int):
    def atender(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(estado, json={"msg": DETALLE, "error": DETALLE})

    return atender


def _cuerpo(contenido: bytes, estado: int = 200):
    def atender(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(estado, content=contenido, headers={"Content-Type": "application/json"})

    return atender


FALLAS_DE_ESTADO = {
    "timeout_de_lectura": _timeout_de_lectura,
    "timeout_de_conexion": _timeout_de_conexion,
    "http_500": _estado(500),
    "http_502": _estado(502),
    "http_503": _estado(503),
    "http_504": _estado(504),
}
# Respuestas 200 cuyo cuerpo no sirve: lo que cada llamada hace con ellas depende de si lee el cuerpo.
FALLAS_DE_CUERPO = {
    "cuerpo_vacio": _cuerpo(b""),
    "cuerpo_no_json": _cuerpo(b"<html>" + DETALLE.encode() + b"</html>"),
    "cuerpo_binario": _cuerpo(b"\xff\xfe\x00\x01"),
    "cuerpo_json_truncado": _cuerpo(b'{"access_token": "' + DETALLE.encode()),
    "cuerpo_una_lista": _cuerpo(b"[1, 2, 3]"),
    "cuerpo_un_numero": _cuerpo(b"42"),
    "cuerpo_con_forma_inesperada": _cuerpo(b'{"otra_cosa": true}'),
}
FALLAS = {**FALLAS_DE_ESTADO, **FALLAS_DE_CUERPO}
IDS = list(FALLAS)
IDS_DE_ESTADO = list(FALLAS_DE_ESTADO)
# Rechazos 4xx: no son una caída, pero tampoco pueden terminar en 500 ni filtrar nada.
RECHAZOS = {"http_400": _estado(400), "http_401": _estado(401), "http_422": _estado(422), "http_429": _estado(429)}


def _registro(caplog) -> str:
    """Todo lo que quedó en el log: mensajes con su traza y cada dato extra de cada registro."""
    formato = logging.Formatter()
    partes = []
    for r in caplog.records:
        partes.append(formato.format(r))
        partes.extend(str(v) for v in r.__dict__.values())
    return "\n".join(partes)


def _sin_fuga(respuesta, caplog, *, tambien=()) -> None:
    visible = respuesta.text + "\n" + str(dict(respuesta.headers)) + "\n" + _registro(caplog)
    for prohibido in (*PROHIBIDOS, *tambien):
        assert prohibido not in visible, f"se filtró {prohibido!r}"
    assert "Traceback" not in respuesta.text


def _error_de_dominio(respuesta, estados: tuple[int, ...]) -> str:
    """Exige una respuesta de dominio (`{detail: {codigo, mensaje}}`) con uno de los estados; devuelve el código."""
    assert respuesta.status_code in estados, (respuesta.status_code, respuesta.text)
    assert respuesta.status_code != 500
    detalle = respuesta.json()["detail"]
    assert isinstance(detalle["codigo"], str) and detalle["codigo"]
    assert isinstance(detalle["mensaje"], str) and detalle["mensaje"]
    return detalle["codigo"]


# --- Doble de la base: un negocio con su owner, transacciones que se deshacen y auditoría -------------------------


class ConnPanel(ConnFalsa):
    """Base en memoria para el panel: negocios, owners, integraciones y `audit_log`, con ROLLBACK de verdad.

    Cada BEGIN toma una foto del estado y cada ROLLBACK la restaura: lo que una transacción escribió y no confirmó
    desaparece, como en Postgres. `fallas[fragmento] = excepción` rompe cualquier sentencia que lo contenga.
    """

    def __init__(self):
        super().__init__()
        self.tenants: dict = {}
        self.owners: dict = {}
        self.integraciones: dict = {}
        self.cuentas: dict[str, uuid.UUID] = {}  # email en minúsculas -> cuenta de Auth que ya existe
        self.auditoria: list[tuple[str, str | None, dict]] = []
        self.cierres_de_sesion = 0
        self.sesiones_por_cierre = 2
        self.fallas: dict[str, Exception] = {}
        self._fotos: list[dict] = []

    # Estado ----------------------------------------------------------------------------------------------------
    def _foto(self) -> dict:
        return copy.deepcopy(
            {"tenants": self.tenants, "owners": self.owners, "integraciones": self.integraciones}
            | {"auditoria": self.auditoria, "cierres": self.cierres_de_sesion}
        )

    def _restaurar(self, foto: dict) -> None:
        self.tenants, self.owners, self.integraciones = foto["tenants"], foto["owners"], foto["integraciones"]
        self.auditoria, self.cierres_de_sesion = foto["auditoria"], foto["cierres"]

    def crear_negocio(self, *, con_cuenta: bool = True, email_pendiente: str | None = None, slug="sol"):
        tenant_id, owner_id = uuid.uuid4(), uuid.uuid4()
        self.tenants[tenant_id] = {"slug": slug}
        self.owners[owner_id] = {
            "id": owner_id,
            "tenant_id": tenant_id,
            "auth_user_id": uuid.uuid4() if con_cuenta else None,
            "pending_invite_email": email_pendiente,
            "pending_invite_name": "Ana Pérez" if email_pendiente else None,
        }
        return tenant_id, owner_id

    def acciones(self) -> list[str]:
        return [a[0] for a in self.auditoria]

    def metadata_de(self, accion: str) -> dict:
        [meta] = [a[2] for a in self.auditoria if a[0] == accion]
        return meta

    def _romper_si_corresponde(self, sql: str) -> None:
        for fragmento, error in self.fallas.items():
            if fragmento in sql:
                raise error

    # Sentencias ------------------------------------------------------------------------------------------------
    async def execute(self, sql, *args):
        self.ejecutado.append((sql, args))
        if sql.startswith("BEGIN"):
            self._fotos.append(self._foto())
            return "OK"
        if sql == "COMMIT":
            self._fotos.pop()
            return "OK"
        if sql == "ROLLBACK":
            self._restaurar(self._fotos.pop())
            return "OK"
        self._romper_si_corresponde(sql)
        if sql.startswith("update public.tenant_users set pending_invite_email"):
            owner = self.owners[args[0]]
            if owner["auth_user_id"] is None:
                owner["pending_invite_email"], owner["pending_invite_name"] = args[1], args[2]
        elif sql.startswith("update public.tenant_users set auth_user_id"):
            owner = self.owners[args[0]]
            owner["auth_user_id"], owner["pending_invite_email"], owner["pending_invite_name"] = args[1], None, None
        return "OK"

    async def fetchrow(self, sql, *args):
        if "platform_admins" in sql:
            return await super().fetchrow(sql, *args)
        self.ejecutado.append((sql, args))
        self._romper_si_corresponde(sql)
        if "from public.tenant_users where tenant_id = $1 and is_owner order by" in sql:
            for owner in self.owners.values():
                if owner["tenant_id"] == args[0]:
                    return dict(owner)
        return None

    async def fetchval(self, sql, *args):
        self.ejecutado.append((sql, args))
        self._romper_si_corresponde(sql)
        if "buscar_cuenta_por_email" in sql:
            return self.cuentas.get(args[0].lower())
        if "write_audit_log" in sql:
            accion, _entidad, entidad_id, cuerpo, _tenant = args
            self.auditoria.append((accion, None if entidad_id is None else str(entidad_id), json.loads(cuerpo or "{}")))
            return uuid.uuid4()
        if sql.startswith("insert into public.tenants"):
            if any(t["slug"] == args[1] for t in self.tenants.values()):
                raise asyncpg.UniqueViolationError()
            tenant_id = uuid.uuid4()
            self.tenants[tenant_id] = {"slug": args[1]}
            return tenant_id
        if sql.startswith("insert into public.tenant_users"):
            owner_id = uuid.uuid4()
            self.owners[owner_id] = {
                "id": owner_id,
                "tenant_id": args[0],
                "auth_user_id": None,
                "pending_invite_email": None,
                "pending_invite_name": None,
            }
            return owner_id
        if sql in ("select 1 from public.tenants where id = $1", "select id from public.tenants where id = $1"):
            return args[0] if args[0] in self.tenants else None
        if "select public.revoke_user_sessions" in sql:
            self.cierres_de_sesion += 1
            return self.sesiones_por_cierre
        if "from public.tenant_integrations where integration_type" in sql:
            return 1 if any(i["bot_id"] == args[1] and t != args[2] for t, i in self.integraciones.items()) else None
        if "select config from public.tenant_integrations" in sql:
            return None
        if "select public.store_tenant_integration" in sql:
            config = json.loads(args[2])
            self.integraciones[args[0]] = {"bot_id": config.get("bot_id"), "config": config}
            return uuid.uuid4()
        return await super().fetchval(sql, *args)


class PoolPanel:
    """Una sola conexión que sirve de a un pedido por vez (como una transacción a la vez sobre el mismo estado)."""

    def __init__(self):
        self.conn = ConnPanel()
        self._cerrojo = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self):
        async with self._cerrojo:
            yield self.conn


# --- Doble de la Auth Admin API real (HTTP), con una falla en el paso que se pida ------------------------------------


class AuthAdminSimulada:
    """`SupabaseAuthAdmin` real sobre un transporte simulado: sano salvo en el paso (`solo`) que falla con `falla`.

    Los pasos son `invitar` (POST /auth/v1/invite), `listar` (GET del usuario) y `borrar` (DELETE de un factor).
    """

    def __init__(self, falla=None, solo: str | None = None):
        self.falla = falla
        self.solo = solo
        self.llamadas: list[httpx.Request] = []
        self.usuario = uuid.uuid4()
        self.factor = uuid.uuid4()
        self.cliente = SupabaseAuthAdmin(
            SUPABASE_URL, CLAVE_DE_SERVICIO, http=httpx.AsyncClient(transport=httpx.MockTransport(self._atender))
        )

    @staticmethod
    def _paso(request: httpx.Request) -> str:
        if request.url.path == "/auth/v1/invite":
            return "invitar"
        return "borrar" if request.method == "DELETE" else "listar"

    def pasos(self) -> list[str]:
        return [self._paso(r) for r in self.llamadas]

    def _atender(self, request: httpx.Request) -> httpx.Response:
        self.llamadas.append(request)
        paso = self._paso(request)
        if self.falla is not None and self.solo in (None, paso):
            return self.falla(request)
        if paso == "invitar":
            return httpx.Response(200, json={"id": str(self.usuario)})
        if paso == "listar":
            return httpx.Response(200, json={"factors": [{"id": str(self.factor), "factor_type": "totp"}]})
        return httpx.Response(204)


def _app_panel(auth: AuthAdminSimulada | None = None, **kwargs):
    pool = PoolPanel()
    auth = auth or AuthAdminSimulada()
    app, sb, _ = app_de_prueba(pool=pool, auth_admin=auth.cliente, **kwargs)
    return app, pool.conn, auth, sb


# --- Supabase Auth: login, MFA, refresco y cierre de sesión --------------------------------------------------------


def _supabase_con(falla) -> SupabaseSimulado:
    sb = SupabaseSimulado()
    sb.cliente_http = httpx.AsyncClient(transport=httpx.MockTransport(falla))
    return sb


FACTOR = str(uuid.uuid4())
PEDIDOS_DE_AUTH = {
    "login": ("POST", "/auth/login", {"json": {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}}),
    "refrescar": ("POST", "/auth/refrescar", {"headers": {"Cookie": "__Host-adm_refresco=refresco-de-prueba"}}),
    "mfa_enrolar": ("POST", "/auth/mfa/enrolar", {"con_acceso": True}),
    "mfa_verificar": (
        "POST",
        "/auth/mfa/verificar",
        {"json": {"factor_id": FACTOR, "codigo": "123456"}, "con_acceso": True},
    ),
}


@pytest.mark.parametrize("falla", IDS)
@pytest.mark.parametrize("pedido", list(PEDIDOS_DE_AUTH))
async def test_supabase_auth_roto_en_login_y_mfa_es_502_de_dominio_sin_cookies_ni_fuga(pedido, falla, caplog):
    metodo, ruta, kw = PEDIDOS_DE_AUTH[pedido]
    app, _, _ = app_de_prueba(supabase=_supabase_con(FALLAS[falla]))
    kw = dict(kw)
    cabeceras = {**H, **kw.pop("headers", {})}
    if kw.pop("con_acceso", False):
        cabeceras["Cookie"] = f"__Host-adm_acceso={token(aal='aal1')}"
    with caplog.at_level(logging.DEBUG):
        r = await http(app).request(metodo, ruta, headers=cabeceras, **kw)
    # Una caída o una respuesta ilegible del proveedor nunca es un 500 ni un éxito: 502 con el código documentado.
    assert _error_de_dominio(r, (502,)) == "auth_no_disponible", (pedido, falla, r.text)
    assert r.headers.get_list("set-cookie") == [] or all("Max-Age=0" in c for c in r.headers.get_list("set-cookie"))
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("rechazo", list(RECHAZOS))
async def test_supabase_auth_que_rechaza_el_login_es_error_de_dominio_sin_cookies_ni_fuga(rechazo, caplog):
    app, _, _ = app_de_prueba(supabase=_supabase_con(RECHAZOS[rechazo]))
    cuerpo = {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/auth/login", json=cuerpo, headers=H)
    assert 400 <= r.status_code < 500 or r.status_code == 502, (rechazo, r.status_code, r.text)
    _error_de_dominio(r, (r.status_code,))
    assert r.headers.get_list("set-cookie") == []
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("falla", ["timeout_de_lectura", "http_503", "cuerpo_no_json"])
async def test_el_logout_con_supabase_roto_cierra_la_sesion_local_igual(falla, caplog):
    app, _, _ = app_de_prueba(supabase=_supabase_con(FALLAS[falla]))
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/auth/logout", headers={**H, "Cookie": f"__Host-adm_acceso={token(aal='aal1')}"})
    assert r.status_code == 204, r.text
    borradas = r.headers.get_list("set-cookie")
    assert borradas and all("Max-Age=0" in c for c in borradas)
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("falla", ["timeout_de_lectura", "http_503", "cuerpo_no_json"])
async def test_varios_logins_a_la_vez_con_supabase_roto_terminan_todos_en_502_de_dominio(falla, caplog):
    app, _, _ = app_de_prueba(supabase=_supabase_con(FALLAS[falla]))
    cuerpo = {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}
    cliente = http(app)
    with caplog.at_level(logging.DEBUG):
        respuestas = await asyncio.gather(*[cliente.post("/auth/login", json=cuerpo, headers=H) for _ in range(4)])
    for r in respuestas:
        assert _error_de_dominio(r, (502,)) == "auth_no_disponible"
        assert r.headers.get_list("set-cookie") == []
    assert not any(p in "\n".join(r.text for r in respuestas) + _registro(caplog) for p in PROHIBIDOS)


async def test_un_login_sano_despues_de_la_caida_funciona_y_no_quedo_nada_a_medias():
    llamadas = {"n": 0}
    sano = SupabaseSimulado()
    sano.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1")))
    transporte = httpx.MockTransport(sano._atender)

    def atender(request: httpx.Request) -> httpx.Response:
        llamadas["n"] += 1
        return _timeout_de_lectura(request) if llamadas["n"] == 1 else transporte.handler(request)

    sb = SupabaseSimulado()
    sb.cliente_http = httpx.AsyncClient(transport=httpx.MockTransport(atender))
    app, _, _ = app_de_prueba(supabase=sb)
    cuerpo = {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}
    primero = await http(app).post("/auth/login", json=cuerpo, headers=H)
    segundo = await http(app).post("/auth/login", json=cuerpo, headers=H)
    assert _error_de_dominio(primero, (502,)) == "auth_no_disponible"
    assert segundo.status_code == 200, segundo.text
    assert any("__Host-adm_acceso" in c for c in segundo.headers.get_list("set-cookie"))


# --- Auth Admin API: la invitación del owner (el email lo envía Supabase Auth) en el alta ---------------------------

CUERPO_ALTA = {"name": "Estética Sol", "slug": "estetica-sol", "owner_email": EMAIL_OWNER, "owner_nombre": "Ana Pérez"}
INVITACION_FALLIDA = {
    **FALLAS,
    "cuerpo_con_id_invalido": _cuerpo(b'{"id": "no-es-un-uuid"}'),
    "cuerpo_con_id_nulo": _cuerpo(b'{"id": null}'),
    **RECHAZOS,
}


@pytest.mark.parametrize("falla", list(INVITACION_FALLIDA))
async def test_alta_con_la_invitacion_rota_deja_el_negocio_con_la_invitacion_pendiente_y_su_rastro(falla, caplog):
    # Una falla del servicio de email no deshace el alta: el negocio y su owner existen y la invitación queda
    # pendiente para reenviarla. Vale también para un 200 con cuerpo ilegible: sin el id de la cuenta no hay vínculo.
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(INVITACION_FALLIDA[falla], solo="invitar"))
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201, r.text
    assert r.json()["estado_invitacion"] == "invite_pendiente"
    assert [t["slug"] for t in conn.tenants.values()] == ["estetica-sol"]
    [owner] = conn.owners.values()
    assert owner["auth_user_id"] is None
    assert owner["pending_invite_email"] == EMAIL_OWNER and owner["pending_invite_name"] == "Ana Pérez"
    assert conn.acciones() == ["tenant_create", "tenant_invite_failed"]
    assert conn.metadata_de("tenant_invite_failed") == {"motivo": "ErrorInvitacion"}
    assert auth.pasos() == ["invitar"]
    _sin_fuga(r, caplog, tambien=(EMAIL_OWNER,))


async def test_alta_con_la_invitacion_sana_vincula_la_cuenta_y_no_deja_pendientes():
    app, conn, auth, _ = _app_panel()
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201 and r.json()["estado_invitacion"] == "ok"
    [owner] = conn.owners.values()
    assert owner["auth_user_id"] == auth.usuario and owner["pending_invite_email"] is None
    assert conn.acciones() == ["tenant_create", "tenant_invite_sent"]


async def test_alta_que_falla_en_la_base_despues_de_invitar_se_deshace_entera():
    # La invitación salió bien y la base cae al vincular la cuenta: la transacción del alta se revierte (ni negocio ni
    # owner ni auditoría) y la respuesta es el 503 de la base, no un 500.
    app, conn, auth, _ = _app_panel()
    conn.fallas["update public.tenant_users set auth_user_id"] = asyncpg.InterfaceError(DETALLE)
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert _error_de_dominio(r, (503,)) == "base_no_disponible"
    assert conn.tenants == {} and conn.owners == {} and conn.auditoria == []
    assert auth.pasos() == ["invitar"]
    assert DETALLE not in r.text


async def test_alta_con_un_slug_repetido_es_409_y_no_invita_a_nadie_aunque_el_servicio_este_roto():
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    conn.crear_negocio(slug="estetica-sol")
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert _error_de_dominio(r, (409,)) == "slug_en_uso"
    assert auth.llamadas == [] and len(conn.tenants) == 1 and len(conn.owners) == 1
    assert conn.auditoria == []


def _alta_de_quien_ya_tiene_cuenta(respuesta_del_invite):
    """El email ya tiene cuenta y una invitación pendiente en otro negocio."""
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(respuesta_del_invite, solo="invitar"))
    conn.crear_negocio(con_cuenta=False, email_pendiente=EMAIL_OWNER.upper(), slug="otro")
    conn.cuentas[EMAIL_OWNER.lower()] = cuenta = uuid.uuid4()
    return app, conn, auth, cuenta


def _vinculados(conn, cuenta):
    return [o["auth_user_id"] for o in conn.owners.values()].count(cuenta)


async def test_alta_con_una_cuenta_confirmada_la_vincula_y_avisa_en_vez_de_invitar():
    app, conn, auth, cuenta = _alta_de_quien_ya_tiene_cuenta(
        lambda request: httpx.Response(422, json={"error_code": "email_exists"})
    )
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201 and r.json()["estado_invitacion"] == "ok" and r.json()["cuenta_existente"] is True
    assert auth.pasos() == ["invitar"] and len(conn.tenants) == 2
    assert _vinculados(conn, cuenta) == 1


async def test_alta_con_una_cuenta_sin_confirmar_invita_y_responde_como_con_una_cuenta_nueva():
    app, conn, auth, cuenta = _alta_de_quien_ya_tiene_cuenta(
        lambda request: httpx.Response(200, json={"id": str(conn.cuentas[EMAIL_OWNER.lower()])})
    )
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201 and r.json()["estado_invitacion"] == "ok" and r.json()["cuenta_existente"] is False
    assert auth.pasos() == ["invitar"]
    assert _vinculados(conn, cuenta) == 1


async def test_alta_con_una_cuenta_existente_y_la_api_caida_queda_pendiente_de_reenviar():
    # Sin respuesta de la API no se sabe si la cuenta confirmó: no se vincula, para que el reenvío pueda invitarla.
    app, conn, auth, cuenta = _alta_de_quien_ya_tiene_cuenta(FALLAS["http_503"])
    r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201 and r.json()["estado_invitacion"] == "invite_pendiente"
    assert r.json()["cuenta_existente"] is False and _vinculados(conn, cuenta) == 0


async def test_altas_simultaneas_del_mismo_slug_con_el_servicio_roto_crean_un_solo_negocio():
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    cliente = http(app)
    # Cada pedido trae un email distinto: lo que los une es el slug.
    respuestas = await asyncio.gather(
        *[
            cliente.post("/tenants", json={**CUERPO_ALTA, "owner_email": f"{i}-{EMAIL_OWNER}"}, headers=bearer())
            for i in range(6)
        ]
    )
    estados = sorted(r.status_code for r in respuestas)
    assert estados == [201] + [409] * 5, estados
    assert all(r.json()["detail"]["codigo"] == "slug_en_uso" for r in respuestas if r.status_code == 409)
    assert len(conn.tenants) == 1 and len(conn.owners) == 1
    assert auth.pasos() == ["invitar"]


@pytest.mark.parametrize(
    ("owner_email", "estado"),
    [("a" * 242 + "@ejemplo.com", 201), ("a" * 243 + "@ejemplo.com", 422)],
    ids=["email_de_254", "email_de_255"],
)
async def test_el_email_en_el_borde_del_largo_con_el_servicio_roto_nunca_es_500(owner_email, estado):
    assert len(owner_email) == (254 if estado == 201 else 255)
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    r = await http(app).post("/tenants", json={**CUERPO_ALTA, "owner_email": owner_email}, headers=bearer())
    assert r.status_code == estado, r.text
    if estado == 422:
        assert auth.llamadas == [] and conn.tenants == {}
        assert owner_email not in r.text
    else:
        assert r.json()["estado_invitacion"] == "invite_pendiente"


@pytest.mark.parametrize(
    ("nombre", "estado"),
    [("x" * 120, 201), ("x" * 121, 422), ("", 422), ("   ", 422), ("Ana\x00Pérez", 422)],
    ids=["nombre_de_120", "nombre_de_121", "vacio", "solo_espacios", "caracter_de_control"],
)
async def test_el_nombre_del_owner_en_el_borde_con_el_servicio_roto_nunca_es_500(nombre, estado):
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    r = await http(app).post("/tenants", json={**CUERPO_ALTA, "owner_nombre": nombre}, headers=bearer())
    assert r.status_code == estado, r.text
    if estado == 422:
        assert auth.llamadas == [] and conn.tenants == {}


# --- Auth Admin API: reenviar la invitación (con reautenticación) --------------------------------------------------


@pytest.mark.parametrize("falla", list(INVITACION_FALLIDA))
async def test_reenviar_con_la_invitacion_rota_deja_el_estado_pendiente_y_no_gasta_la_ventana(falla, caplog):
    auth = AuthAdminSimulada(INVITACION_FALLIDA[falla], solo="invitar")
    app, conn, auth, _ = _app_panel(auth)
    tenant, owner_id = conn.crear_negocio(con_cuenta=False, email_pendiente=EMAIL_OWNER)
    ruta = f"/tenants/{tenant}/reenviar-invitacion"
    encabezados = bearer(totp_hace=5)
    async with http(app) as c:
        with caplog.at_level(logging.DEBUG):
            r = await c.post(ruta, headers=encabezados)
        assert r.status_code == 200, r.text
        assert r.json()["estado_invitacion"] == "invite_pendiente"
        assert conn.owners[owner_id]["auth_user_id"] is None
        assert conn.owners[owner_id]["pending_invite_email"] == EMAIL_OWNER
        assert conn.acciones() == ["tenant_invite_failed"]
        _sin_fuga(r, caplog, tambien=(EMAIL_OWNER,))
        # El mismo token, sin volver a pedir un código: el servicio se recuperó y el reenvío completa el vínculo.
        auth.falla = None
        otra = await c.post(ruta, headers=encabezados)
    assert otra.status_code == 200 and otra.json()["estado_invitacion"] == "ok", otra.text
    assert conn.owners[owner_id]["auth_user_id"] == auth.usuario
    assert conn.owners[owner_id]["pending_invite_email"] is None
    assert conn.acciones() == ["tenant_invite_failed", "tenant_invite_sent"]


async def test_reenviar_sin_totp_reciente_es_403_y_no_llama_al_servicio():
    app, conn, auth, _ = _app_panel()
    tenant, _ = conn.crear_negocio(con_cuenta=False, email_pendiente=EMAIL_OWNER)
    r = await http(app).post(f"/tenants/{tenant}/reenviar-invitacion", headers=bearer(totp_hace=None))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert auth.llamadas == [] and conn.auditoria == []


@pytest.mark.parametrize(
    ("preparar", "estado", "codigo"),
    [
        (lambda c: (uuid.uuid4(), None), 404, "tenant_no_encontrado"),
        (lambda c: (c.crear_negocio(con_cuenta=True)[0], None), 409, "invitacion_no_pendiente"),
        (lambda c: (c.crear_negocio(con_cuenta=False)[0], None), 409, "invitacion_no_pendiente"),
    ],
    ids=["negocio_inexistente", "owner_ya_con_cuenta", "sin_email_guardado"],
)
async def test_reenviar_donde_no_hay_nada_pendiente_es_error_de_dominio_sin_llamar_al_servicio(
    preparar, estado, codigo
):
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    tenant, _ = preparar(conn)
    r = await http(app).post(f"/tenants/{tenant}/reenviar-invitacion", headers=bearer(totp_hace=1))
    assert _error_de_dominio(r, (estado,)) == codigo
    assert auth.llamadas == [] and conn.auditoria == []


@pytest.mark.parametrize("cuerpo", [{"owner_email": ""}, {"owner_email": "sin-arroba"}, {"owner_email": "x" * 300}])
async def test_reenviar_con_un_email_invalido_es_error_de_dominio_sin_llamar_al_servicio(cuerpo):
    app, conn, auth, _ = _app_panel()
    tenant, _ = conn.crear_negocio(con_cuenta=False, email_pendiente=EMAIL_OWNER)
    r = await http(app).post(f"/tenants/{tenant}/reenviar-invitacion", json=cuerpo, headers=bearer(totp_hace=1))
    assert 400 <= r.status_code < 500, r.text
    assert auth.llamadas == [] and conn.auditoria == []
    assert cuerpo["owner_email"] == "" or cuerpo["owner_email"] not in r.text


# --- Auth Admin API: el reset del TOTP del owner (con reautenticación) ---------------------------------------------


def _ruta_reset(tenant) -> str:
    return f"/tenants/{tenant}/owner/reset-totp"


MOTIVO = {"motivo": "llamada al teléfono registrado en el alta"}
LISTADO_FALLIDO = {k: v for k, v in FALLAS.items() if k != "cuerpo_con_forma_inesperada"}
# Al borrar un factor solo cuenta el estado: un 200 con cuerpo ilegible es un borrado hecho.
BORRADO_FALLIDO = {k: v for k, v in FALLAS.items() if k in FALLAS_DE_ESTADO}


async def _reset_roto_y_luego_sano(falla, paso, caplog):
    auth = AuthAdminSimulada(falla, solo=paso)
    app, conn, auth, _ = _app_panel(auth)
    tenant, owner_id = conn.crear_negocio()
    encabezados = bearer(totp_hace=5)
    async with http(app) as c:
        with caplog.at_level(logging.DEBUG):
            r = await c.post(_ruta_reset(tenant), json=MOTIVO, headers=encabezados)
        roto = (r, caplog)
        # El servicio se recupera: el mismo token (la ventana de reautenticación no se gastó) completa el reset.
        auth.falla = None
        otra = await c.post(_ruta_reset(tenant), json=MOTIVO, headers=encabezados)
    return roto, otra, conn, auth, owner_id


@pytest.mark.parametrize("falla", list(LISTADO_FALLIDO))
async def test_reset_con_la_lectura_de_factores_rota_es_502_de_dominio_y_deja_su_rastro(falla, caplog):
    (r, _), otra, conn, auth, owner_id = await _reset_roto_y_luego_sano(LISTADO_FALLIDO[falla], "listar", caplog)
    assert _error_de_dominio(r, (502,)) == "auth_no_disponible"
    assert r.json()["detail"]["mensaje"] == "No se pudo borrar el factor: reintentá en unos segundos"
    _sin_fuga(r, caplog)
    # Antes del fallo: pedido registrado y sesiones ya cerradas; después, el fallo con el paso. Nunca "hecho".
    assert conn.acciones()[:3] == [
        "owner_totp_reset_requested",
        "owner_totp_reset_failed",
        "owner_totp_reset_requested",
    ]
    assert "owner_totp_reset" not in conn.acciones()[:2]
    assert conn.auditoria[1][2]["paso"] == "factores" and conn.auditoria[1][2]["sesiones_cerradas"] == 2
    assert "factor" not in str(conn.auditoria[1][2]).replace("factores", "")
    assert not any(p in str(conn.auditoria) for p in PROHIBIDOS)
    # El reintento con el mismo token funciona y borra el factor.
    assert otra.status_code == 200, otra.text
    assert otra.json()["factores_eliminados"] == 1
    # Un cierre antes del fallo y, en el reintento, el cierre previo y el de después del borrado.
    assert conn.acciones()[-1] == "owner_totp_reset" and conn.cierres_de_sesion == 3
    assert auth.pasos() == ["listar", "listar", "borrar"]


@pytest.mark.parametrize("falla", list(BORRADO_FALLIDO))
async def test_reset_con_el_borrado_del_factor_roto_es_502_de_dominio_y_el_reintento_lo_completa(falla, caplog):
    (r, _), otra, conn, auth, _ = await _reset_roto_y_luego_sano(BORRADO_FALLIDO[falla], "borrar", caplog)
    assert _error_de_dominio(r, (502,)) == "auth_no_disponible"
    _sin_fuga(r, caplog)
    assert conn.acciones()[:2] == ["owner_totp_reset_requested", "owner_totp_reset_failed"]
    assert conn.auditoria[1][2]["paso"] == "factores"
    assert otra.status_code == 200 and otra.json()["factores_eliminados"] == 1, otra.text
    assert conn.acciones().count("owner_totp_reset") == 1
    assert auth.pasos() == ["listar", "borrar", "listar", "borrar"]


@pytest.mark.parametrize("falla", list(FALLAS_DE_CUERPO))
async def test_reset_con_un_200_de_cuerpo_ilegible_al_borrar_cuenta_como_borrado_y_lo_audita(falla, caplog):
    # Ambiguo a propósito: al borrar un factor la Auth Admin API se juzga por el estado, no por el cuerpo.
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS[falla], solo="borrar"))
    tenant, _ = conn.crear_negocio()
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=1))
    assert r.status_code == 200, r.text
    # Cierra las sesiones antes y después del borrado.
    assert r.json()["factores_eliminados"] == 1 and r.json()["sesiones_cerradas"] == 4
    assert conn.cierres_de_sesion == 2
    assert conn.acciones() == ["owner_totp_reset_requested", "owner_totp_reset"]
    assert conn.metadata_de("owner_totp_reset")["factores_eliminados"] == 1
    _sin_fuga(r, caplog)


async def test_reset_con_un_200_sin_la_clave_de_factores_cuenta_cero_factores_y_lo_audita():
    # Ambiguo a propósito: la Auth Admin API omite `factors` cuando el usuario no tiene ninguno.
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["cuerpo_con_forma_inesperada"], solo="listar"))
    tenant, _ = conn.crear_negocio()
    r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=1))
    assert r.status_code == 200 and r.json()["factores_eliminados"] == 0, r.text
    assert conn.metadata_de("owner_totp_reset")["factores_eliminados"] == 0
    assert auth.pasos() == ["listar"]


@pytest.mark.parametrize("paso", ["listar", "borrar"])
async def test_reset_con_el_usuario_ya_borrado_en_auth_es_200_con_cero_factores(paso):
    # 404 al listar: no hay cuenta ni factores. 404 al borrar: otro reset ya lo borró. Ninguno es un error.
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(_estado(404), solo=paso))
    tenant, _ = conn.crear_negocio()
    r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=1))
    assert r.status_code == 200 and r.json()["factores_eliminados"] == 0, r.text
    assert conn.acciones() == ["owner_totp_reset_requested", "owner_totp_reset"]


@pytest.mark.parametrize(
    ("preparar", "estado", "codigo"),
    [
        (lambda c: uuid.uuid4(), 404, "tenant_no_encontrado"),
        (lambda c: c.crear_negocio(con_cuenta=False)[0], 409, "owner_sin_cuenta"),
    ],
    ids=["negocio_inexistente", "owner_sin_cuenta"],
)
async def test_reset_donde_no_hay_cuenta_es_error_de_dominio_sin_llamar_al_servicio_roto(preparar, estado, codigo):
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS["http_503"]))
    r = await http(app).post(_ruta_reset(preparar(conn)), json=MOTIVO, headers=bearer(totp_hace=1))
    assert _error_de_dominio(r, (estado,)) == codigo
    assert auth.llamadas == [] and conn.cierres_de_sesion == 0
    assert "owner_totp_reset_failed" not in conn.acciones()


async def test_reset_sin_totp_reciente_es_403_y_no_toca_ni_la_base_ni_el_servicio():
    app, conn, auth, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=24 * 3600))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert auth.llamadas == [] and conn.auditoria == [] and conn.cierres_de_sesion == 0


@pytest.mark.parametrize("falla", ["timeout_de_lectura", "http_503", "cuerpo_no_json"])
async def test_resets_simultaneos_con_el_servicio_roto_terminan_todos_en_502_de_dominio(falla, caplog):
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS[falla], solo="listar"))
    tenant, _ = conn.crear_negocio()
    cliente = http(app)
    with caplog.at_level(logging.DEBUG):
        respuestas = await asyncio.gather(
            *[cliente.post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=1)) for _ in range(6)]
        )
    for r in respuestas:
        assert _error_de_dominio(r, (502,)) == "auth_no_disponible"
    assert conn.acciones().count("owner_totp_reset_requested") == 6
    assert conn.acciones().count("owner_totp_reset_failed") == 6
    assert "owner_totp_reset" not in conn.acciones()
    assert not any(p in "\n".join(r.text for r in respuestas) + _registro(caplog) for p in PROHIBIDOS)


async def test_el_cierre_de_sesiones_roto_en_la_base_no_toca_los_factores_ni_llama_al_servicio():
    app, conn, auth, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    conn.fallas["revoke_user_sessions"] = asyncpg.InterfaceError(DETALLE)
    r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=1))
    assert _error_de_dominio(r, (502,)) == "sesiones_no_cerradas"
    assert auth.llamadas == []
    assert conn.acciones() == ["owner_totp_reset_requested", "owner_totp_reset_failed"]
    assert DETALLE not in r.text


# --- Credencial del bot de Telegram: el admin la guarda cifrada en la base y no consulta a Telegram ------------------


def _credencial(*, bot_id: int = 123456789, largo_del_secreto: int = 64) -> str:
    return json.dumps(
        {
            "bot_token": f"{bot_id}:{secrets.token_urlsafe(30)}",
            "webhook_secret": secrets.token_hex(largo_del_secreto // 2 + 1)[:largo_del_secreto],
        }
    )


def _ruta_bot(tenant) -> str:
    return f"/tenants/{tenant}/integraciones/telegram_bot"


FALLAS_DE_LA_BASE = {
    "base_caida": asyncpg.InterfaceError(DETALLE),
    "conexion_cortada": asyncpg.ConnectionDoesNotExistError(DETALLE),
    "sin_conexiones": asyncpg.TooManyConnectionsError(DETALLE),
    "servidor_apagandose": asyncpg.AdminShutdownError(DETALLE),
    "red": OSError(DETALLE),
}


@pytest.mark.parametrize("falla", list(FALLAS_DE_LA_BASE))
async def test_la_base_o_vault_rotos_al_guardar_la_credencial_es_503_de_dominio_sin_dejar_nada(falla, caplog):
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    conn.fallas["store_tenant_integration"] = FALLAS_DE_LA_BASE[falla]
    credencial = _credencial()
    encabezados = bearer(totp_hace=5)
    async with http(app) as c:
        with caplog.at_level(logging.DEBUG):
            r = await c.put(_ruta_bot(tenant), json={"config": {}, "secret": credencial}, headers=encabezados)
        assert _error_de_dominio(r, (503,)) == "base_no_disponible"
        assert "retry-after" in r.headers
        assert conn.integraciones == {}
        _sin_fuga(r, caplog, tambien=(credencial, json.loads(credencial)["bot_token"]))
        # El mismo token sirve cuando la base vuelve: la ventana no se gastó con la falla.
        del conn.fallas["store_tenant_integration"]
        otra = await c.put(_ruta_bot(tenant), json={"config": {}, "secret": credencial}, headers=encabezados)
    assert otra.status_code == 200, otra.text
    assert list(conn.integraciones) == [tenant]
    assert credencial not in otra.text


@pytest.mark.parametrize(
    "error",
    [asyncpg.InsufficientPrivilegeError(DETALLE), asyncpg.DataError(DETALLE), RuntimeError(DETALLE)],
    ids=lambda e: type(e).__name__,
)
async def test_un_defecto_al_guardar_la_credencial_es_un_500_generico_que_no_filtra_ni_guarda(error, caplog):
    # Un permiso denegado o un error de programación no es una caída del servicio: sigue siendo un 500 visible, pero
    # sin el texto de la excepción ni el secreto, y sin dejar la integración a medias.
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    conn.fallas["store_tenant_integration"] = error
    credencial = _credencial()
    with caplog.at_level(logging.DEBUG):
        r = await http(app).put(_ruta_bot(tenant), json={"secret": credencial}, headers=bearer(totp_hace=1))
    assert r.status_code == 500
    assert r.json()["detail"]["codigo"] == "error_interno"
    _sin_fuga(r, caplog, tambien=(credencial,))
    assert conn.integraciones == {}


@pytest.mark.parametrize("falla", list(FALLAS))
async def test_el_admin_nunca_consulta_a_telegram_al_guardar_la_credencial(falla, monkeypatch):
    # No hay servicio de Telegram que pueda fallar: el webhook se registra a mano. Si alguien agregara una llamada,
    # este test la vería (el transporte de cualquier cliente httpx de la prueba anota a dónde fue).
    destinos: list[str] = []
    original = httpx.AsyncClient.send

    async def espiar(self, request, **kwargs):
        destinos.append(request.url.host)
        return await original(self, request, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", espiar)
    app, conn, auth, _ = _app_panel(AuthAdminSimulada(FALLAS[falla]))
    tenant, _ = conn.crear_negocio()
    r = await http(app).put(_ruta_bot(tenant), json={"secret": _credencial()}, headers=bearer(totp_hace=1))
    assert r.status_code == 200, r.text
    assert "api.telegram.org" not in destinos
    assert auth.llamadas == []


def _recortar(credencial: str, **cambios) -> str:
    datos = json.loads(credencial)
    datos.update(cambios)
    return json.dumps({k: v for k, v in datos.items() if v is not None})


CREDENCIALES_INVALIDAS = {
    "no_es_json": lambda: "esto no es json " + SECRETO,
    "vacia": lambda: "",
    "una_lista": lambda: json.dumps([SECRETO]),
    "un_numero": lambda: "42",
    "un_texto_json": lambda: json.dumps(SECRETO),
    "anidamiento_extremo": lambda: "[" * 50_000 + "]" * 50_000,
    "sin_token": lambda: _recortar(_credencial(), bot_token=None),
    "token_sin_dos_puntos": lambda: _recortar(_credencial(), bot_token=SECRETO),
    "token_no_numerico": lambda: _recortar(_credencial(), bot_token=f"abc:{secrets.token_urlsafe(20)}"),
    "token_con_espacio": lambda: _recortar(_credencial(), bot_token=f"123:{secrets.token_hex(4)} {SECRETO}"),
    "token_no_texto": lambda: _recortar(_credencial(), bot_token=123456),
    "sin_secreto_de_webhook": lambda: _recortar(_credencial(), webhook_secret=None),
    "secreto_de_63": lambda: _recortar(_credencial(), webhook_secret=secrets.token_hex(32)[:63]),
    "secreto_de_257": lambda: _recortar(_credencial(), webhook_secret=secrets.token_hex(129)[:257]),
    "secreto_con_simbolos": lambda: _recortar(_credencial(), webhook_secret=secrets.token_hex(32) + "!" + SECRETO),
}


@pytest.mark.parametrize("nombre", list(CREDENCIALES_INVALIDAS))
async def test_una_credencial_invalida_es_422_de_dominio_que_no_repite_el_valor_y_no_guarda(nombre, caplog):
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    credencial = CREDENCIALES_INVALIDAS[nombre]()
    with caplog.at_level(logging.DEBUG):
        r = await http(app).put(_ruta_bot(tenant), json={"secret": credencial}, headers=bearer(totp_hace=1))
    assert _error_de_dominio(r, (422,)) == "datos_invalidos"
    assert conn.integraciones == {} and conn.auditoria == []
    assert all(p not in r.text + _registro(caplog) for p in (SECRETO, 'bot_token": "'))


@pytest.mark.parametrize("secreto", [None, 7, [], {}, True], ids=["nulo", "numero", "lista", "objeto", "booleano"])
async def test_un_secret_que_no_es_texto_es_error_de_dominio_y_no_guarda(secreto):
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    cuerpo = {"config": {}} if secreto is None else {"config": {}, "secret": secreto}
    r = await http(app).put(_ruta_bot(tenant), json=cuerpo, headers=bearer(totp_hace=1))
    assert 400 <= r.status_code < 500 and r.status_code != 500, r.text
    assert r.json()["detail"], r.text
    assert conn.integraciones == {}


@pytest.mark.parametrize("largo", [64, 256])
async def test_el_secreto_de_webhook_en_el_borde_del_largo_se_guarda(largo):
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    r = await http(app).put(
        _ruta_bot(tenant), json={"secret": _credencial(largo_del_secreto=largo)}, headers=bearer(totp_hace=1)
    )
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"integration_id", "tenant_id", "integration_type", "webhook_key"}
    assert list(conn.integraciones) == [uuid.UUID(r.json()["tenant_id"])]


async def test_el_mismo_bot_en_otro_negocio_es_409_aunque_la_base_falle_despues(caplog):
    app, conn, _, _ = _app_panel()
    uno, _ = conn.crear_negocio(slug="uno")
    dos, _ = conn.crear_negocio(slug="dos")
    bot = 987654321
    async with http(app) as c:
        primero = await c.put(_ruta_bot(uno), json={"secret": _credencial(bot_id=bot)}, headers=bearer(totp_hace=1))
        with caplog.at_level(logging.DEBUG):
            segundo = await c.put(_ruta_bot(dos), json={"secret": _credencial(bot_id=bot)}, headers=bearer(totp_hace=1))
    assert primero.status_code == 200, primero.text
    assert _error_de_dominio(segundo, (409,)) == "bot_ya_conectado"
    assert list(conn.integraciones) == [uno]
    assert str(uno) not in segundo.text and "uno" not in segundo.json()["detail"]["mensaje"].split()
    _sin_fuga(segundo, caplog)


async def test_el_mismo_bot_cargado_a_la_vez_en_dos_negocios_queda_en_uno_solo():
    app, conn, _, _ = _app_panel()
    negocios = [conn.crear_negocio(slug=f"n{i}")[0] for i in range(5)]
    bot = 555000111
    cliente = http(app)
    respuestas = await asyncio.gather(
        *[
            cliente.put(_ruta_bot(t), json={"secret": _credencial(bot_id=bot)}, headers=bearer(totp_hace=1))
            for t in negocios
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [200, 409, 409, 409, 409]
    assert len(conn.integraciones) == 1


async def test_la_credencial_de_un_negocio_inexistente_es_404_de_dominio():
    app, conn, _, _ = _app_panel()
    r = await http(app).put(_ruta_bot(uuid.uuid4()), json={"secret": _credencial()}, headers=bearer(totp_hace=1))
    assert _error_de_dominio(r, (404,)) == "tenant_no_encontrado"
    assert conn.integraciones == {}


@pytest.mark.parametrize("tipo", ["whatsapp_business", "google_calendar", "", "x" * 300])
async def test_un_tipo_de_integracion_que_no_se_carga_desde_el_panel_es_error_de_dominio(tipo):
    app, conn, _, _ = _app_panel()
    tenant, _ = conn.crear_negocio()
    r = await http(app).put(
        f"/tenants/{tenant}/integraciones/{tipo or '-'}", json={"secret": _credencial()}, headers=bearer(totp_hace=1)
    )
    assert 400 <= r.status_code < 500, r.text
    assert conn.integraciones == {}
