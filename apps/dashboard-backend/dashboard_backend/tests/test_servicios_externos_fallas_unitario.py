"""Fallas de los servicios externos del dashboard: siempre un error de dominio, nunca un 500 ni una fuga.

Para Supabase Auth (sesión, MFA, invitación aceptada, cambio de contraseña), el almacenamiento de logos, Google Calendar
(conexión, desconexión y sincronización de turnos) y el email (la invitación del staff, que envía Supabase Auth), cada
servicio se simula con un timeout, una respuesta 5xx y una respuesta con el cuerpo inválido. En cada caso se verifica el
estado y el código de error documentados, que ni la respuesta ni el log contienen el texto de la excepción, la URL ni un
secreto, y que una falla en medio de una operación que escribe en la base la deja como estaba. Sin red ni base real.
"""

import io
import logging
import os
import secrets
import uuid

import httpx
import pytest
from PIL import Image
from platform_auth import SupabaseAuthAdmin
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_almacenamiento.testing import imagen_png

from dashboard_backend.tests.soporte import (
    ORIGEN,
    SUPABASE_URL,
    SupabaseSimulado,
    app_de_prueba,
    config_prueba,
    http,
    sesion_json,
    token,
)
from dashboard_backend.tests.soporte_calendar import GoogleSimulado, app_calendar
from dashboard_backend.tests.soporte_staff import app_staff

TENANT = uuid.uuid4()
YO = uuid.uuid4()
# Lo que no debe aparecer jamás en una respuesta ni en un log: texto de la excepción, host interno y secreto.
SECRETO = "secreto-" + secrets.token_hex(8)
DETALLE = f"detalle-interno-{secrets.token_hex(4)} host-interno.ejemplo.invalid {SECRETO}"
PROHIBIDOS = (DETALLE, "host-interno.ejemplo.invalid", SECRETO, "detalle-interno-")
H = {"Origin": ORIGEN}
PNG = imagen_png()


# --- Las tres formas de falla --------------------------------------------------------------------------------------
# Cada una es una función `(request) -> Response` (o que lanza), el transporte de un servicio externo roto.


def _timeout_de_lectura(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout(DETALLE, request=request)


def _timeout_de_conexion(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout(DETALLE, request=request)


def _5xx(estado: int):
    def atender(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(estado, json={"msg": DETALLE, "error": DETALLE})

    return atender


def _cuerpo(contenido: bytes, estado: int = 200):
    def atender(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(estado, content=contenido, headers={"Content-Type": "application/json"})

    return atender


FALLAS = {
    "timeout_de_lectura": _timeout_de_lectura,
    "timeout_de_conexion": _timeout_de_conexion,
    "http_500": _5xx(500),
    "http_502": _5xx(502),
    "http_503": _5xx(503),
    "http_504": _5xx(504),
    "cuerpo_vacio": _cuerpo(b""),
    "cuerpo_no_json": _cuerpo(b"<html>" + DETALLE.encode() + b"</html>"),
    "cuerpo_binario": _cuerpo(b"\xff\xfe\x00\x01"),
    "cuerpo_json_truncado": _cuerpo(b'{"access_token": "' + DETALLE.encode()),
    "cuerpo_una_lista": _cuerpo(b"[1, 2, 3]"),
    "cuerpo_un_numero": _cuerpo(b"42"),
    "cuerpo_con_forma_inesperada": _cuerpo(b'{"otra_cosa": true}'),
}
IDS = list(FALLAS)


def _registro(caplog) -> str:
    """Todo lo que quedó en el log: mensajes con su traza y cada dato extra de cada registro."""
    formato = logging.Formatter()
    partes = []
    for r in caplog.records:
        partes.append(formato.format(r))
        partes.extend(str(v) for v in r.__dict__.values())
    return "\n".join(partes)


def _sin_fuga(respuesta, caplog) -> None:
    visible = respuesta.text + "\n" + str(dict(respuesta.headers)) + "\n" + _registro(caplog)
    for prohibido in PROHIBIDOS:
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


# --- Supabase Auth: sesión, MFA, invitación aceptada y cambio de contraseña ----------------------------------------


def _supabase_con(falla):
    """Supabase Auth simulado cuyo transporte entero es `falla`."""
    sb = SupabaseSimulado()
    sb.cliente_http = httpx.AsyncClient(transport=httpx.MockTransport(falla))
    return sb


def _owner_aal1_y_aal2():
    return (
        token(tenant_id=TENANT, is_owner=True, aal="aal1"),
        token(tenant_id=TENANT, is_owner=True, aal="aal2"),
    )


FACTOR = str(uuid.uuid4())

# (nombre, método, ruta, pedido, el usuario es owner)
PEDIDOS_DE_AUTH = {
    "login": (
        "POST",
        "/auth/login",
        {"json": {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}},
        False,
    ),
    "refrescar": ("POST", "/auth/refrescar", {"headers": {"Cookie": "dash_refresco=refresco-de-prueba"}}, False),
    "mfa_enrolar": ("POST", "/auth/mfa/enrolar", {"con_acceso": True}, True),
    "mfa_verificar": (
        "POST",
        "/auth/mfa/verificar",
        {"json": {"factor_id": FACTOR, "codigo": "123456"}, "con_acceso": True},
        True,
    ),
    "invitacion_aceptar": (
        "POST",
        "/auth/invitacion/aceptar",
        {"json": {"token_hash": "hash-de-prueba", "password": "una-clave-nueva-123"}},
        False,
    ),
}


@pytest.mark.parametrize("falla", IDS)
@pytest.mark.parametrize("pedido", list(PEDIDOS_DE_AUTH))
async def test_supabase_auth_roto_en_sesion_y_mfa_es_502_de_dominio_sin_cookies_ni_fuga(pedido, falla, caplog):
    metodo, ruta, kw, owner = PEDIDOS_DE_AUTH[pedido]
    sb = _supabase_con(FALLAS[falla])
    app, _, pool = app_de_prueba(supabase=sb)
    pool.conn.estado_tenant = {"status": "active", "is_owner": owner, "is_active": True}
    kw = dict(kw)
    cabeceras = {**H, **kw.pop("headers", {})}
    if kw.pop("con_acceso", False):
        cabeceras["Cookie"] = f"dash_acceso={_owner_aal1_y_aal2()[0]}"
    with caplog.at_level(logging.DEBUG):
        r = await http(app).request(metodo, ruta, headers=cabeceras, **kw)
    estado_5xx = falla.startswith("http_")
    # Una caída o una respuesta ilegible del proveedor nunca es un 500 ni un éxito: 502 con el código documentado.
    assert _error_de_dominio(r, (502,)) == "auth_no_disponible", (pedido, falla, r.text)
    assert not estado_5xx or r.json()["detail"]["mensaje"] == "El servicio de autenticación no está disponible"
    assert r.headers.get_list("set-cookie") == [] or all("Max-Age=0" in c for c in r.headers.get_list("set-cookie"))
    _sin_fuga(r, caplog)


def _preparar_cambio_de_contrasena(falla_en: tuple[str, str], falla):
    """Supabase Auth que responde bien salvo en `falla_en` (método, ruta)."""
    sb = SupabaseSimulado()
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": "ana@ejemplo.invalid"})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", 204)
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "usuario"})
    sano = httpx.MockTransport(sb._atender)

    def transporte(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == falla_en:
            return falla(request)
        return sano.handler(request)

    sb.cliente_http = httpx.AsyncClient(transport=httpx.MockTransport(transporte))
    return sb


CLAVE_ACTUAL = "Aa1!" + secrets.token_urlsafe(14)
CLAVE_NUEVA = "Bb2!" + secrets.token_urlsafe(14)


@pytest.mark.parametrize("falla", IDS)
@pytest.mark.parametrize(
    "paso",
    [("GET", "/auth/v1/user"), ("POST", "/auth/v1/token"), ("PUT", "/auth/v1/user")],
    ids=["leer_cuenta", "confirmar_contrasena", "cambiar_contrasena"],
)
async def test_supabase_auth_roto_al_cambiar_la_contrasena_es_502_de_dominio_y_no_cambia_nada(paso, falla, caplog):
    sb = _preparar_cambio_de_contrasena(paso, FALLAS[falla])
    app, _, pool = app_de_prueba(supabase=sb)
    pool.conn.estado_tenant = {"status": "active", "is_owner": False, "is_active": True}
    jwt = token(user_id=uuid.uuid4(), tenant_id=TENANT)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post(
            "/cuenta/contrasena",
            json={"contrasena_actual": CLAVE_ACTUAL, "contrasena_nueva": CLAVE_NUEVA},
            headers={"Authorization": f"Bearer {jwt}", **H},
        )
    if paso[0] == "PUT" and falla.startswith("cuerpo_") and r.status_code == 200:
        # Un 200 con un objeto JSON es el cambio hecho (el cuerpo no se usa); uno ilegible es un 502 de dominio.
        _sin_fuga(r, caplog)
        return
    assert _error_de_dominio(r, (502,)) == "auth_no_disponible", (paso, falla, r.text)
    if paso[0] != "PUT":
        assert not any(c.method == "PUT" for c in sb.llamadas), "no se cambia la contraseña si falló un paso previo"
    visible = r.text + _registro(caplog)
    assert CLAVE_ACTUAL not in visible and CLAVE_NUEVA not in visible
    _sin_fuga(r, caplog)
    assert not any("auth_password_changed" in a for a in pool.conn.auditoria), "no se audita un cambio que no ocurrió"


# --- Email: la invitación del staff la envía Supabase Auth (Auth Admin API) ----------------------------------------


def _auth_admin_con(falla) -> SupabaseAuthAdmin:
    return SupabaseAuthAdmin(
        SUPABASE_URL,
        "service-role-" + secrets.token_hex(6),
        http=httpx.AsyncClient(transport=httpx.MockTransport(falla)),
    )


CUERPO_INVITACION = {"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}


def _cookie_owner():
    return {"Cookie": f"dash_acceso={token(tenant_id=TENANT, is_owner=True, aal='aal2')}", **H}


@pytest.mark.parametrize("falla", IDS)
async def test_la_invitacion_con_el_email_roto_es_503_o_502_de_dominio_y_no_deja_filas(falla, caplog):
    app, conn = app_staff(cliente_admin=_auth_admin_con(FALLAS[falla]))
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_cookie_owner())
    codigo = _error_de_dominio(r, (502, 503))
    # Un timeout o un 5xx se puede reintentar (503); una respuesta inválida o un rechazo, no (502).
    esperado = {
        503: "invitacion_no_enviada",
        502: "invitacion_rechazada",
    }[r.status_code]
    assert codigo == esperado
    assert (r.status_code == 503) == (falla.startswith(("timeout", "http_50")))
    assert not [s for s in conn.sentencias_de_escritura() if "tenant_users" in s or "tenant_user_permissions" in s]
    assert conn.auditoria == []
    _sin_fuga(r, caplog)


# --- Almacenamiento de logos ---------------------------------------------------------------------------------------


def _app_con_storage(falla, *, solo=None):
    """App con un Storage cuyo transporte falla (todo, o solo los pedidos de ese método)."""
    from dashboard_backend.tests.soporte import PoolFalso
    from dashboard_backend.tests.test_marca_unitario import ConnMarca  # la conexión con settings en memoria

    eventos: list[str] = []
    pool = PoolFalso()
    pool.conn = ConnMarca(eventos)

    def atender(request: httpx.Request) -> httpx.Response:
        if solo is not None and request.method != solo:
            return httpx.Response(200, json=[])
        return falla(request)

    almacenamiento = ClienteAlmacenamiento(
        "https://proy.supabase.co",
        "service-role-" + secrets.token_hex(6),
        http=httpx.AsyncClient(transport=httpx.MockTransport(atender)),
    )
    app, _, _ = app_de_prueba(pool=pool, almacenamiento=almacenamiento)
    return app, pool.conn


def _con_sesion():
    return {"Cookie": f"dash_acceso={token(user_id=YO, tenant_id=TENANT)}", **H}


FALLAS_DE_STORAGE = [
    f
    for f in IDS
    if f
    not in (
        "cuerpo_no_json",
        "cuerpo_binario",
        "cuerpo_vacio",
        "cuerpo_json_truncado",
        "cuerpo_una_lista",
        "cuerpo_un_numero",
        "cuerpo_con_forma_inesperada",
    )
]


@pytest.mark.parametrize("falla", FALLAS_DE_STORAGE)
async def test_storage_roto_al_subir_el_logo_es_503_de_dominio_y_la_base_no_cambia(falla, caplog):
    app, conn = _app_con_storage(FALLAS[falla])
    conn.settings = {"color_principal": "#112233"}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/local/logo", content=PNG, headers=_con_sesion())
    assert _error_de_dominio(r, (503,)) == "almacenamiento_no_disponible"
    assert conn.actualizaciones() == []
    assert conn.settings == {"color_principal": "#112233"}
    assert "COMMIT" not in [s.upper() for s in conn.sentencias()[-1:]] or conn.actualizaciones() == []
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("falla", FALLAS_DE_STORAGE)
async def test_storage_roto_al_borrar_el_logo_deja_la_clave_quitada_y_responde_200_sin_fuga(falla, caplog):
    # La clave se quita primero y el objeto se borra tras el COMMIT: si Storage falla, la ruta ya no apunta a nada
    # y el objeto sobrante queda registrado, pero el negocio no ve un error ni un dato a medias.
    app, conn = _app_con_storage(FALLAS[falla])
    ruta = f"{TENANT}/logo-{'a' * 32}.png"
    conn.settings = {"logo_ruta": ruta}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).request("DELETE", "/local/logo", headers=_con_sesion())
    assert r.status_code == 200, r.text
    assert conn.settings.get("logo_ruta") is None
    _sin_fuga(r, caplog)


CUERPOS_INVALIDOS_DE_LISTADO = {
    "no_json": b"<html>" + DETALLE.encode(),
    "vacio": b"",
    "objeto": b'{"otra_cosa": 1}',
    "numero": b"42",
    "elementos_raros": b'[1, "x", null, {"name": 5}, {"name": "../../etc"}]',
}


@pytest.mark.parametrize("cuerpo", list(CUERPOS_INVALIDOS_DE_LISTADO))
async def test_un_listado_ilegible_en_la_limpieza_no_rompe_la_subida_ni_filtra(cuerpo, caplog):
    # El listado que barre los logos viejos es de mejor esfuerzo: la subida ya está guardada y se responde 200.
    from dashboard_backend.tests.soporte import PoolFalso
    from dashboard_backend.tests.test_marca_unitario import ConnMarca

    pool = PoolFalso()
    pool.conn = ConnMarca([])

    def atender(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/storage/v1/object/list/"):
            return httpx.Response(200, content=CUERPOS_INVALIDOS_DE_LISTADO[cuerpo])
        return httpx.Response(200, json={"Key": "x"})

    almacenamiento = ClienteAlmacenamiento(
        "https://proy.supabase.co",
        "service-role-" + secrets.token_hex(6),
        http=httpx.AsyncClient(transport=httpx.MockTransport(atender)),
    )
    app, _, _ = app_de_prueba(pool=pool, almacenamiento=almacenamiento)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/local/logo", content=PNG, headers=_con_sesion())
    assert r.status_code == 200, r.text
    assert pool.conn.settings["logo_ruta"].startswith(f"{TENANT}/logo-")
    _sin_fuga(r, caplog)


async def test_un_logo_vacio_o_en_el_borde_nunca_es_500():
    from dashboard_backend.tests.soporte import PoolFalso
    from dashboard_backend.tests.test_marca_unitario import ConnMarca

    pool = PoolFalso()
    pool.conn = ConnMarca([])
    almacenamiento = ClienteAlmacenamiento(
        "https://proy.supabase.co",
        "service-role-" + secrets.token_hex(6),
        http=httpx.AsyncClient(transport=httpx.MockTransport(_5xx(500))),
    )
    app, _, _ = app_de_prueba(pool=pool, almacenamiento=almacenamiento)
    for contenido in (b"", b"\x89", b"\x89PNG", b"\x00" * 8):
        r = await http(app).post("/local/logo", content=contenido, headers=_con_sesion())
        assert r.status_code in (413, 415, 422), (contenido, r.status_code, r.text)
        assert r.json()["detail"]["codigo"]
    assert pool.conn.actualizaciones() == []


# --- Google Calendar: conexión ------------------------------------------------------------------------------------


def _h_calendar():
    return {"Cookie": "dash_acceso=" + token(user_id=YO, tenant_id=TENANT), **H}


class _GoogleRoto(GoogleSimulado):
    """Google cuyo endpoint de tokens falla de la forma que se le pida."""

    def __init__(self, falla):
        super().__init__()
        self.falla = falla

    def _atender(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        return self.falla(request)


@pytest.mark.parametrize("falla", IDS)
async def test_google_roto_en_el_canje_es_error_de_dominio_sin_guardar_nada_ni_filtrar(falla, caplog):
    google = _GoogleRoto(FALLAS[falla])
    app, conn, google = app_calendar(google=google)
    profesional = conn.agregar_profesional(TENANT, vinculado_a=YO)
    conn.estado_staff = {"is_owner": False, "is_active": True, "tiene": False}
    state = google.state_de(TENANT, profesional, YO)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/calendar/callback", json={"code": "c", "state": state}, headers=_h_calendar())
    codigo = _error_de_dominio(r, (502, 503))
    assert codigo in ("google_rechazo", "google_no_disponible"), (falla, codigo)
    assert conn.integraciones == {}
    assert conn.sentencias_de_escritura_directa() == []
    assert not [s for s in conn.sentencias() if "store_professional_integration" in s]
    visible = r.text + _registro(caplog)
    for secreto in (google.config.client_secret, google.refresh_token):
        assert secreto not in visible
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("falla", ["timeout_de_lectura", "http_500", "http_503", "cuerpo_no_json", "cuerpo_una_lista"])
async def test_google_roto_en_la_revocacion_no_impide_desconectar_ni_filtra(falla, caplog):
    # La integración se borra (y se confirma) antes de avisar a Google: si la revocación falla, la desconexión sigue
    # valiendo y la falla queda en el log y en la auditoría para revocar a mano, sin el token.
    google = _GoogleRoto(FALLAS[falla])
    app, conn, google = app_calendar(google=google)
    profesional = conn.agregar_profesional(TENANT, vinculado_a=YO)
    conn.estado_staff = {"is_owner": False, "is_active": True, "tiene": False}
    conn.conectar(profesional, refresh_token=google.refresh_token)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).delete(f"/profesionales/{profesional}/calendar", headers=_h_calendar())
    assert r.status_code < 400, (falla, r.status_code, r.text)
    assert profesional not in conn.integraciones
    visible = r.text + _registro(caplog)
    assert google.refresh_token not in visible and google.config.client_secret not in visible
    _sin_fuga(r, caplog)


# --- Google Calendar: sincronización de los turnos -----------------------------------------------------------------


def _errores_de_calendar():

    from platform_calendar import (
        ErrorApiCalendar,
        ErrorCalendar,
        ErrorConexionEliminada,
        ErrorLecturaIntegracion,
        ErrorRedCalendar,
        ErrorTokenVencido,
    )

    return {
        "timeout_de_lectura": httpx.ReadTimeout(DETALLE),
        "timeout_de_conexion": httpx.ConnectTimeout(DETALLE),
        "timeout_del_runtime": TimeoutError(DETALLE),
        "timeout_de_asyncio": TimeoutError(DETALLE),
        "red": ErrorRedCalendar(DETALLE),
        "http_500": ErrorApiCalendar(500),
        "http_502": ErrorApiCalendar(502),
        "http_503": ErrorApiCalendar(503),
        "http_504": ErrorApiCalendar(504),
        "cuerpo_invalido": ValueError(DETALLE),
        "cuerpo_sin_la_forma_esperada": KeyError(DETALLE),
        "respuesta_de_calendar": ErrorCalendar(DETALLE),
        "token_vencido": ErrorTokenVencido(DETALLE),
        "integracion_eliminada": ErrorConexionEliminada(DETALLE),
        "lectura_de_la_integracion": ErrorLecturaIntegracion(DETALLE),
    }


ERRORES_DE_CALENDAR = _errores_de_calendar()


@pytest.mark.parametrize("accion", ["aprobar", "cancelar"])
@pytest.mark.parametrize("falla", list(ERRORES_DE_CALENDAR))
async def test_calendar_roto_al_sincronizar_un_turno_no_revierte_el_cambio_ni_filtra(accion, falla, caplog):
    # El cambio del turno ya está confirmado cuando se toca Calendar: una falla del servicio externo es un aviso
    # (`calendario.estado == "error"`), nunca un 500, y deja su rastro en la auditoría sin el texto de la excepción.
    from dashboard_backend.tests.soporte_turnos import CalendarioSimulado, ConnTurnos, app_turnos, fila_turno

    conn = ConnTurnos()
    app, conn, _, _ = app_turnos(conn=conn, calendario=CalendarioSimulado(conn, error=ERRORES_DE_CALENDAR[falla]))
    if accion == "aprobar":
        fila = fila_turno(TENANT)
        esperado = "confirmed"
    else:
        fila = fila_turno(TENANT, status="confirmed", pending_expires_at=None, google_calendar_event_id="evt-1")
        esperado = "cancelled"
    conn.turnos[fila["id"]] = fila
    cabeceras = {"Cookie": "dash_acceso=" + token(user_id=YO, tenant_id=TENANT), **H}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post(f"/turnos/{fila['id']}/{accion}", headers=cabeceras)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == esperado
    assert r.json()["calendario"]["estado"] == "error"
    assert conn.turnos[fila["id"]]["status"] == esperado
    fallos = [a for a in conn.auditoria if a[0] == "calendar_sync_failed"]
    assert len(fallos) == 1
    for prohibido in PROHIBIDOS:
        assert prohibido not in str(fallos[0])
    _sin_fuga(r, caplog)


# --- Casos límite: concurrencia, duplicados, vacíos y bordes -------------------------------------------------------


@pytest.mark.parametrize("falla", ["timeout_de_lectura", "http_503", "cuerpo_no_json"])
async def test_varios_logins_a_la_vez_con_supabase_roto_terminan_todos_en_502_de_dominio(falla, caplog):
    import asyncio

    app, _, _ = app_de_prueba(supabase=_supabase_con(FALLAS[falla]), config=config_prueba())
    cuerpo = {"email": "ana@ejemplo.invalid", "password": "clave-de-prueba-1"}
    cliente = http(app)
    with caplog.at_level(logging.DEBUG):
        respuestas = await asyncio.gather(*[cliente.post("/auth/login", json=cuerpo, headers=H) for _ in range(8)])
    for r in respuestas:
        assert _error_de_dominio(r, (502,)) == "auth_no_disponible"
        assert r.headers.get_list("set-cookie") == []
    visible = "\n".join(r.text for r in respuestas) + _registro(caplog)
    assert not any(p in visible for p in PROHIBIDOS)


async def test_la_misma_invitacion_repetida_con_el_email_roto_falla_igual_cada_vez_y_no_deja_filas(caplog):
    import asyncio

    app, conn = app_staff(cliente_admin=_auth_admin_con(FALLAS["http_503"]))
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    cliente = http(app)
    with caplog.at_level(logging.DEBUG):
        respuestas = [
            *await asyncio.gather(
                *[
                    cliente.post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_cookie_owner())
                    for _ in range(5)
                ]
            ),
            await cliente.post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_cookie_owner()),
        ]
    for r in respuestas:
        assert _error_de_dominio(r, (503,)) == "invitacion_no_enviada"
        assert r.json()["detail"].get("reintentable") is True
    assert not [s for s in conn.sentencias_de_escritura() if "tenant_users" in s or "tenant_user_permissions" in s]
    assert not any(p in _registro(caplog) for p in PROHIBIDOS)


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"token_hash": "", "password": "una-clave-nueva-123"},
        {"token_hash": "x", "password": ""},
        {"token_hash": "x" * 10_000, "password": "una-clave-nueva-123"},
        {"token_hash": "x", "password": "p" * 10_000},
    ],
    ids=["vacio", "hash_vacio", "clave_vacia", "hash_enorme", "clave_enorme"],
)
async def test_aceptar_la_invitacion_con_valores_vacios_o_en_el_borde_es_de_dominio_aunque_supabase_este_roto(cuerpo):
    peticiones: list = []

    def atender(request: httpx.Request) -> httpx.Response:
        peticiones.append(request)
        return httpx.Response(500, json={"msg": DETALLE})

    app, _, _ = app_de_prueba(supabase=_supabase_con(atender))
    r = await http(app).post("/auth/invitacion/aceptar", json=cuerpo, headers=H)
    assert r.status_code in (400, 422, 502), (r.status_code, r.text)
    assert r.status_code != 500
    assert DETALLE not in r.text
    if r.status_code == 422:
        assert peticiones == []


async def test_un_logo_en_el_borde_del_tamano_con_storage_roto_es_503_y_uno_de_mas_es_413_sin_llamar():
    from dashboard_backend.tests.test_marca_unitario import MEGA

    llamadas: list = []

    def atender(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        return httpx.Response(503, json={"message": DETALLE})

    app, conn = _app_con_storage(atender)
    grande = io.BytesIO()
    Image.frombytes("RGB", (500, 500), os.urandom(500 * 500 * 3)).save(grande, format="PNG")  # ~750 KB, no comprime
    r = await http(app).post("/local/logo", content=grande.getvalue(), headers=_con_sesion())
    assert _error_de_dominio(r, (503,)) == "almacenamiento_no_disponible"
    asignadas = len(llamadas)
    r = await http(app).post("/local/logo", content=PNG + b"\x00" * MEGA, headers=_con_sesion())
    assert _error_de_dominio(r, (413,))
    assert len(llamadas) == asignadas
    assert conn.actualizaciones() == []
