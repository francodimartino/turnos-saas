"""Una cuenta en dos negocios, de punta a punta por el panel y contra Postgres real con el rol `dashboard_service`:
login con un solo TOTP, datos y permisos por negocio, auditoría por negocio, invitación a una cuenta existente, baja
en un negocio y Google Calendar. Los escenarios que hace el panel de administración (suspender, purgar, resetear el
TOTP) están en `tests/integracion/test_multi_negocio_por_email.py`. Escenario y simulaciones: `soporte_multi_negocio`.
"""

import json
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from platform_auth import ErrorInvitacion

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import ORIGEN, http, sesion_json  # noqa: E402
from dashboard_backend.tests.soporte_multi_negocio import (  # noqa: E402
    INICIO_TURNO,
    PERMISOS_DE_ELLA_EN_A,
    TURNOS,
    Panel,
    audit_log_de,
    cadena_rota,
    codigo,
    foto_del_negocio,
    negocios_de_prueba,
)

NO_DISPONIBLE = (403, "negocio_no_disponible")


@pytest.fixture
async def escenario(db_superuser):
    async with negocios_de_prueba(db_superuser) as datos:
        yield datos


@pytest.fixture
async def panel(conectar_como, db_superuser, escenario):
    return Panel(db_superuser, await conectar_como("dashboard_service"), escenario)


def _ids(filas) -> set[str]:
    return {f["id"] for f in filas}


# --- un solo TOTP, dos negocios -------------------------------------------------------------------------------


async def test_con_un_solo_totp_entra_a_los_dos_y_cada_negocio_devuelve_solo_lo_suyo(panel, escenario, db_superuser):
    ella = escenario["cuenta"]["ella"]
    assert await db_superuser.fetchval("select count(*) from auth.mfa_factors where user_id = $1", ella) == 1
    tokens = await panel.simular_login("ella")
    catalogo = {f["key"] for f in await db_superuser.fetch("select key from public.permissions")}
    origen = {"Origin": ORIGEN}

    async with http(panel.app) as c:
        r = await c.post(
            "/auth/login",
            json={"email": escenario["correo"]["ella"], "password": "Clave-larga-de-prueba-1"},
            headers=origen,
        )
        assert r.status_code == 200, r.text
        assert r.json()["siguiente_paso"] == "verificar_mfa"
        r = await c.get("/turnos", headers={"X-Negocio-Id": str(escenario["a"])})
        assert codigo(r) == (403, "mfa_requerida")  # ni siquiera donde es staff: la regla es de la cuenta

        r = await c.post(
            "/auth/mfa/verificar", json={"factor_id": tokens["factor"], "codigo": "123456"}, headers=origen
        )
        assert r.status_code == 200, r.text

        r = await c.get("/auth/negocios")
        assert {(n["id"], n["nombre"], n["is_owner"]) for n in r.json()["negocios"]} == {
            (str(escenario["a"]), escenario["nombre"]["a"], False),
            (str(escenario["b"]), escenario["nombre"]["b"], True),
        }
        assert codigo(await c.get("/turnos")) == (409, "negocio_no_elegido")

        esperado = {
            "a": (False, set(PERMISOS_DE_ELLA_EN_A), {"owner_a", "ella_a", "staff_a"}, "b"),
            "b": (True, catalogo, {"ella_b", "staff_b"}, "a"),
        }
        for letra, (es_owner, permisos, equipo, otra) in esperado.items():
            h = {"X-Negocio-Id": str(escenario[letra])}
            propios, ajenos = escenario["datos"][letra], escenario["datos"][otra]

            sesion = (await c.get("/auth/sesion", headers=h)).json()
            assert (sesion["tenant_id"], sesion["is_owner"]) == (str(escenario[letra]), es_owner), letra
            assert set(sesion["permisos"]) == permisos, letra

            assert _ids((await c.get(TURNOS, headers=h)).json()["turnos"]) == {str(propios["turno"])}, letra
            assert _ids((await c.get("/clientes", headers=h)).json()["clientes"]) == {str(propios["cliente"])}, letra
            assert _ids((await c.get("/servicios", headers=h)).json()) == {str(propios["servicio"])}, letra
            assert _ids((await c.get("/profesionales", headers=h)).json()) == {str(propios["profesional"])}, letra
            assert _ids((await c.get("/staff", headers=h)).json()["staff"]) == {
                str(escenario["fila"][n]) for n in equipo
            }, letra

            # Con el negocio propio en el header, un id del otro no existe.
            assert (await c.get(f"/turnos/{ajenos['turno']}", headers=h)).status_code == 404, letra
            assert (await c.get(f"/clientes/{ajenos['cliente']}", headers=h)).status_code == 404, letra

        # El permiso de owner de B no se traslada a A.
        r = await c.put(
            f"/staff/{escenario['fila']['staff_a']}/permisos",
            json={"permission_keys": []},
            headers={**origen, "X-Negocio-Id": str(escenario["a"])},
        )
        assert codigo(r) == (403, "no_es_owner")

    assert [p.url.path for p in panel.supabase.llamadas].count(f"/auth/v1/factors/{tokens['factor']}/verify") == 1


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [("GET", "/turnos"), ("GET", "/auth/sesion"), ("GET", "/staff"), ("GET", "/clientes")],
)
async def test_el_header_de_un_tercer_negocio_responde_igual_que_el_de_uno_inexistente(panel, metodo, ruta):
    ajeno = await panel.pedir(metodo, ruta, "ella", "c")
    inexistente = await panel.pedir(metodo, ruta, "ella", uuid.uuid4())
    assert codigo(ajeno) == NO_DISPONIBLE
    assert (ajeno.status_code, ajeno.json()) == (inexistente.status_code, inexistente.json())


async def test_entrar_a_un_tercer_negocio_responde_igual_que_a_uno_inexistente_y_no_audita(
    panel, escenario, db_superuser
):
    ajeno = await panel.pedir("POST", f"/auth/negocios/{escenario['c']}/entrar", "ella")
    inexistente = await panel.pedir("POST", f"/auth/negocios/{uuid.uuid4()}/entrar", "ella")
    assert codigo(ajeno) == NO_DISPONIBLE
    assert (ajeno.status_code, ajeno.json()) == (inexistente.status_code, inexistente.json())
    assert await audit_log_de(db_superuser, escenario["c"]) == []


# --- auditoría por negocio ------------------------------------------------------------------------------------


async def _actuar_en_b(panel, escenario, db_superuser) -> None:
    """Login, entrada, escrituras de cada área, refresco y logout en B. Cada paso tiene que dejar rastro en B."""
    tenant, datos = escenario["b"], escenario["datos"]["b"]
    staff_b = escenario["fila"]["staff_b"]
    sufijo = escenario["sufijo"]

    async def paso(nombre, pedido, estado=200):
        antes = len(await audit_log_de(db_superuser, tenant))
        r = await pedido
        assert r.status_code == estado, (nombre, r.text)
        assert len(await audit_log_de(db_superuser, tenant)) > antes, f"{nombre} no quedó auditado en B"
        return r

    def en_b(metodo, ruta, **opciones):
        return panel.pedir(metodo, ruta, "ella", "b", **opciones)

    await paso("entrar", en_b("POST", f"/auth/negocios/{tenant}/entrar"))
    await paso(
        "alta de cliente",
        en_b("POST", "/clientes", json={"phone": "+5491155550199", "name": f"Nuevo Reservada {sufijo}"}),
        201,
    )
    await paso(
        "alta de servicio",
        en_b("POST", "/servicios", json={"name": f"Color Reservada {sufijo}", "duration_minutes": 30, "price": 100}),
        201,
    )
    await paso(
        "alta de profesional",
        en_b("POST", "/profesionales", json={"name": f"Ayudante Reservada {sufijo}"}),
        201,
    )
    await paso("settings", en_b("PATCH", "/local/settings", json={"settings": {"booking_approval_timeout_hours": 12}}))
    await paso("cancelar turno", en_b("POST", f"/turnos/{datos['turno']}/cancelar"))
    await paso(
        "invitar",
        en_b(
            "POST",
            "/staff/invitaciones",
            json={
                "email": f"nueva.reservada.{sufijo}@prueba.invalid",
                "nombre": f"Nueva Reservada {sufijo}",
                "permission_keys": ["view_bookings"],
            },
        ),
        201,
    )
    await paso(
        "permisos",
        en_b("PUT", f"/staff/{staff_b}/permisos", json={"permission_keys": ["approve_bookings", "view_bookings"]}),
    )
    await paso("hacer owner", en_b("PUT", f"/staff/{staff_b}/owner", json={"is_owner": True}))
    await paso("quitar owner", en_b("PUT", f"/staff/{staff_b}/owner", json={"is_owner": False}))
    await paso("desactivar", en_b("POST", f"/staff/{staff_b}/desactivar"))
    await paso("reactivar", en_b("POST", f"/staff/{staff_b}/reactivar"))

    profesional = datos["profesional"]
    r = await en_b("POST", f"/profesionales/{profesional}/calendar/conexion")
    assert r.status_code == 200, r.text
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    await paso("conectar calendar", en_b("POST", "/calendar/callback", json={"code": "codigo", "state": state}))
    await paso("desconectar calendar", en_b("DELETE", f"/profesionales/{profesional}/calendar"))

    tokens = await panel.simular_login("ella")
    async with http(panel.app) as c:
        cabeceras = {"Origin": ORIGEN, "X-Negocio-Id": str(tenant)}
        r = await c.post(
            "/auth/login",
            json={"email": escenario["correo"]["ella"], "password": "Clave-larga-de-prueba-1"},
            headers={"Origin": ORIGEN},
        )
        assert r.status_code == 200, r.text
        r = await c.post(
            "/auth/mfa/verificar", json={"factor_id": tokens["factor"], "codigo": "123456"}, headers=cabeceras
        )
        assert r.status_code == 200, r.text
        panel.supabase.responder("POST", "/auth/v1/token", 200, sesion_json(access=tokens["aal2"]))
        await paso("refrescar", c.post("/auth/refrescar", headers=cabeceras))
        await paso("cerrar sesión", c.post("/auth/logout", headers=cabeceras), 204)


async def test_lo_hecho_en_b_queda_solo_en_el_audit_log_de_b(panel, escenario, db_superuser):
    # A con historia propia, para que la comparación de su cadena sea sobre algo.
    for quien in ("owner_a", "ella"):
        r = await panel.pedir("POST", f"/auth/negocios/{escenario['a']}/entrar", quien)
        assert r.status_code == 200, r.text
    antes_a = await audit_log_de(db_superuser, escenario["a"])
    antes_c = await audit_log_de(db_superuser, escenario["c"])
    assert len(antes_a) == 2 and await cadena_rota(db_superuser, escenario["a"]) is None

    await _actuar_en_b(panel, escenario, db_superuser)

    assert await audit_log_de(db_superuser, escenario["a"]) == antes_a
    assert await audit_log_de(db_superuser, escenario["c"]) == antes_c
    assert await cadena_rota(db_superuser, escenario["a"]) is None
    assert await cadena_rota(db_superuser, escenario["b"]) is None


async def test_el_owner_de_a_no_encuentra_ninguna_pista_de_b_en_el_panel(panel, escenario, db_superuser):
    for quien in ("owner_a", "ella"):
        r = await panel.pedir("POST", f"/auth/negocios/{escenario['a']}/entrar", quien)
        assert r.status_code == 200, r.text
    await _actuar_en_b(panel, escenario, db_superuser)

    datos_a = escenario["datos"]["a"]
    # Todas las lecturas sin parámetros en la ruta (una nueva entra sola) y los detalles de lo que tiene `ella` en A.
    listados = [
        ruta
        for ruta, operaciones in panel.app.openapi()["paths"].items()
        if "get" in operaciones and "{" not in ruta and ruta not in ("/health", "/calendar/callback")
    ]
    assert {"/staff", "/auth/sesion", "/auth/negocios", "/clientes", "/turnos"} <= set(listados)
    detalles = [
        f"/turnos/{datos_a['turno']}",
        f"/clientes/{datos_a['cliente']}",
        f"/profesionales/{datos_a['profesional']}",
        f"/profesionales/{datos_a['profesional']}/calendar",
        f"/profesionales/{datos_a['profesional']}/servicios",
    ]
    con_parametros = {"/turnos": TURNOS, "/agenda": f"/agenda?dia={INICIO_TURNO.date()}"}
    vistas = {}
    for ruta in (*listados, *detalles):
        # El listado de turnos exige un rango de fechas y la agenda, un día.
        r = await panel.pedir("GET", con_parametros.get(ruta, ruta), "owner_a", "a")
        assert r.status_code == 200, (ruta, r.text)
        vistas[ruta] = r.text
    assert escenario["correo"]["ella"] in vistas["/staff"]  # control: a `ella` sí la ve, como empleada de A

    ids_de_b = {str(v) for k, v in escenario["datos"]["b"].items() if k != "telefono"}
    pistas = {
        str(escenario["b"]),
        "Reservada",  # el nombre de B y el de todo lo suyo, incluido cómo se llama `ella` allá
        "reservada",
        escenario["datos"]["b"]["telefono"],
        escenario["correo"]["staff_b"],
        str(escenario["fila"]["ella_b"]),
        str(escenario["fila"]["staff_b"]),
        "2017-03-05",  # el último ingreso de la cuenta
        *ids_de_b,
    }
    # El `audit_log` de A no se lee desde el panel: se mira en la base lo que quedó escrito.
    vistas["audit_log de A"] = json.dumps(await audit_log_de(db_superuser, escenario["a"]), default=str)
    encontradas = {(donde, pista) for donde, texto in vistas.items() for pista in pistas if pista in texto}
    assert encontradas == set()
    assert codigo(await panel.pedir("GET", "/staff", "owner_a", "b")) == NO_DISPONIBLE


# --- ciclo de vida: invitar a una cuenta existente ------------------------------------------------------------


async def _invitar_a_staff_b_desde_a(panel, escenario) -> str:
    panel.auth_admin.error = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    r = await panel.pedir(
        "POST",
        "/staff/invitaciones",
        "owner_a",
        "a",
        json={
            "email": escenario["correo"]["staff_b"],
            "nombre": "Nombre en Alfa",
            "permission_keys": ["view_bookings"],
        },
    )
    assert r.status_code == 201, r.text
    assert [m["destino"] for m in panel.correo.enviados] == [escenario["correo"]["staff_b"]]
    return r.json()["tenant_user_id"]


async def _turnos_de(panel, quien, negocio=None) -> set[str]:
    r = await panel.pedir("GET", TURNOS, quien, negocio, aal="aal1")
    assert r.status_code == 200, r.text
    return _ids(r.json()["turnos"])


async def test_aceptar_la_invitacion_suma_el_negocio_sin_tocar_el_que_ya_tenia(panel, escenario, db_superuser):
    antes_b = await foto_del_negocio(db_superuser, escenario, "b")
    audit_b = await audit_log_de(db_superuser, escenario["b"])
    invitacion = await _invitar_a_staff_b_desde_a(panel, escenario)

    r = await panel.pedir("POST", f"/auth/invitaciones/{invitacion}/aceptar", "staff_b", aal="aal1")
    assert r.status_code == 200 and r.json() == {"tenant_id": str(escenario["a"]), "ya_era_parte": False}, r.text

    assert await panel.negocios_de("staff_b") == sorted([str(escenario["a"]), str(escenario["b"])])
    assert await _turnos_de(panel, "staff_b", "a") == {str(escenario["datos"]["a"]["turno"])}
    assert await _turnos_de(panel, "staff_b", "b") == {str(escenario["datos"]["b"]["turno"])}
    assert await foto_del_negocio(db_superuser, escenario, "b") == antes_b
    assert await audit_log_de(db_superuser, escenario["b"]) == audit_b


async def test_una_invitacion_sin_aceptar_no_da_acceso_ni_cambia_nada_en_el_otro_negocio(
    panel, escenario, db_superuser
):
    antes_b = await foto_del_negocio(db_superuser, escenario, "b")
    audit_b = await audit_log_de(db_superuser, escenario["b"])
    invitacion = await _invitar_a_staff_b_desde_a(panel, escenario)

    assert await panel.negocios_de("staff_b") == [str(escenario["b"])]
    pendiente = await panel.pedir("GET", TURNOS, "staff_b", "a", aal="aal1")
    inexistente = await panel.pedir("GET", TURNOS, "staff_b", uuid.uuid4(), aal="aal1")
    assert codigo(pendiente) == NO_DISPONIBLE
    assert pendiente.json() == inexistente.json()
    # Sin declarar el negocio sigue teniendo uno solo: la pendiente no lo obliga a elegir.
    assert await _turnos_de(panel, "staff_b") == {str(escenario["datos"]["b"]["turno"])}

    r = await panel.pedir("GET", "/staff", "owner_a", "a")
    assert {f["id"]: f["invitacion_pendiente"] for f in r.json()["staff"]}[invitacion] is True
    r = await panel.pedir("PUT", f"/staff/{invitacion}/owner", "owner_a", "a", json={"is_owner": True})
    assert codigo(r) == (409, "invitacion_pendiente")

    assert await foto_del_negocio(db_superuser, escenario, "b") == antes_b
    assert await audit_log_de(db_superuser, escenario["b"]) == audit_b


# --- ciclo de vida: baja en un negocio ------------------------------------------------------------------------


async def test_desactivarla_en_a_corta_su_acceso_en_a_y_no_toca_b(panel, escenario, db_superuser):
    antes_b = await foto_del_negocio(db_superuser, escenario, "b")
    audit_b = await audit_log_de(db_superuser, escenario["b"])
    assert (await panel.pedir("GET", TURNOS, "ella", "a")).status_code == 200

    r = await panel.pedir("POST", f"/staff/{escenario['fila']['ella_a']}/desactivar", "owner_a", "a")
    assert r.status_code == 200, r.text

    assert codigo(await panel.pedir("GET", TURNOS, "ella", "a")) == NO_DISPONIBLE
    assert await panel.negocios_de("ella") == [str(escenario["b"])]
    for negocio in ("b", None):
        r = await panel.pedir("GET", TURNOS, "ella", negocio)
        assert r.status_code == 200, r.text
        assert _ids(r.json()["turnos"]) == {str(escenario["datos"]["b"]["turno"])}
    assert await foto_del_negocio(db_superuser, escenario, "b") == antes_b
    assert await audit_log_de(db_superuser, escenario["b"]) == audit_b


# --- Google Calendar ------------------------------------------------------------------------------------------


async def _conectar_calendar(panel, escenario, letra: str, refresh_token: str) -> None:
    panel.google.refresh_token = refresh_token
    profesional = escenario["datos"][letra]["profesional"]
    r = await panel.pedir("POST", f"/profesionales/{profesional}/calendar/conexion", "ella", letra)
    assert r.status_code == 200, r.text
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    r = await panel.pedir("POST", "/calendar/callback", "ella", letra, json={"code": "codigo", "state": state})
    assert r.status_code == 200 and r.json()["resultado"] == "ok", r.text


async def _integraciones(db, escenario, letra: str) -> list[tuple]:
    """(integración, profesional, secret) de cada conexión de Calendar del negocio, con el secret descifrado."""
    filas = await db.fetch(
        "select i.id, i.professional_id, s.decrypted_secret from public.tenant_integrations i "
        "left join vault.decrypted_secrets s on s.id = i.secret_id "
        "where i.tenant_id = $1 and i.integration_type = 'google_calendar'",
        escenario[letra],
    )
    return [tuple(f) for f in filas]


async def test_la_misma_persona_conecta_calendar_en_a_y_en_b_y_desconectar_en_a_no_toca_b(
    panel, escenario, db_superuser
):
    refresco_a, refresco_b = f"refresco-a-{uuid.uuid4().hex}", f"refresco-b-{uuid.uuid4().hex}"
    await _conectar_calendar(panel, escenario, "a", refresco_a)
    await _conectar_calendar(panel, escenario, "b", refresco_b)

    en_a, en_b = await _integraciones(db_superuser, escenario, "a"), await _integraciones(db_superuser, escenario, "b")
    assert len(en_a) == 1 and len(en_b) == 1 and en_a[0][0] != en_b[0][0]
    assert en_a[0][1] == escenario["datos"]["a"]["profesional"]
    assert en_b[0][1] == escenario["datos"]["b"]["profesional"]
    assert refresco_a in en_a[0][2] and refresco_b not in en_a[0][2]
    assert refresco_b in en_b[0][2] and refresco_a not in en_b[0][2]
    secret_a = await db_superuser.fetchval("select secret_id from public.tenant_integrations where id = $1", en_a[0][0])

    r = await panel.pedir("DELETE", f"/profesionales/{escenario['datos']['a']['profesional']}/calendar", "ella", "a")
    assert r.status_code == 200 and r.json()["habia_conexion"] is True, r.text

    assert await _integraciones(db_superuser, escenario, "a") == []
    # La credencial pasa a la cola: la revoca (o no) el enviador.
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.calendar_retiros where secret_id = $1 and sin_eventos", secret_a
        )
        == 1
    )
    assert await _integraciones(db_superuser, escenario, "b") == en_b
    assert panel.google.revocaciones == []  # el panel no revoca: eso lo decide la base al atender la cola
    r = await panel.pedir("GET", f"/profesionales/{escenario['datos']['b']['profesional']}/calendar", "ella", "b")
    assert r.status_code == 200 and r.json()["conectado"] is True, r.text
