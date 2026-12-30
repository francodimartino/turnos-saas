"""Cambiar la propia contraseña: reautenticación (TOTP del owner, contraseña actual del staff), política, tope de
intentos, cierre de las demás sesiones, eventos sin datos y aislamiento entre negocios. Supabase Auth es simulado."""

import asyncio
import secrets
import uuid

import pytest
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales
from turnos_proteccion_login import LimitesLogin

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http, sesion_json, token

EMAIL = "ana.perez@ejemplo.test"
RUTA = "/cuenta/contrasena"
AHORA = 1_900_000_000
VENTANA = 300


def _clave() -> str:
    """Una contraseña que cumple la política (largo y cuatro clases), distinta en cada llamada."""
    return "Aa1!" + secrets.token_urlsafe(14)


ACTUAL = _clave()
NUEVA = _clave()


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _preparar(sb, *, email=EMAIL, otras=(200, None), cambio=(200, {"id": "usuario"})):
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": email})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", *otras)
    sb.responder("PUT", "/auth/v1/user", *cambio)


def _jwt(*, owner=False, aal=None, totp_hace=0, tenant=None, usuario=None, amr=None):
    aal = aal or ("aal2" if owner else "aal1")
    if amr is None and totp_hace is not None:
        amr = [{"method": "totp", "timestamp": AHORA - totp_hace}]
    return token(
        user_id=usuario or uuid.uuid4(), tenant_id=tenant or uuid.uuid4(), is_owner=owner, aal=aal, amr=amr or None
    )


def _app(**config):
    config.setdefault("reloj_sesion", lambda: AHORA)
    app, sb, pool = app_de_prueba(config=config_prueba(**config))
    pool.conn.estado_tenant = {"status": "active", "is_owner": False, "is_active": True, "aceptada": True}
    return app, sb, pool


def _como_owner(pool):
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}


def _pedir(app, jwt, actual=ACTUAL, nueva=NUEVA, **extra):
    return http(app).post(
        RUTA,
        json={"contrasena_actual": actual, "contrasena_nueva": nueva, **extra},
        headers={"Authorization": f"Bearer {jwt}", "Origin": ORIGEN},
    )


def _rutas(sb):
    return [(r.method, r.url.path, r.url.params.get("scope")) for r in sb.llamadas]


def _sin_datos(eventos, *extra):
    for e in eventos.todos():
        sin_datos_personales(e, EMAIL, "ana.perez", ACTUAL, NUEVA, *extra)


# --- El owner, con TOTP reciente --------------------------------------------------------------------------------


async def test_el_owner_con_totp_reciente_cambia_la_contrasena_y_se_cierran_las_demas_sesiones(eventos):
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    jwt = _jwt(owner=True)
    r = await _pedir(app, jwt)
    assert r.status_code == 200 and r.json() == {"otras_sesiones_cerradas": True}
    assert r.headers["cache-control"] == "no-store"
    # Se leyó el email de la cuenta, se comprobó la actual con un login de prueba (que se cerró), se cambió y se
    # cerraron las demás sesiones: en ese orden.
    assert _rutas(sb) == [
        ("GET", "/auth/v1/user", None),
        ("POST", "/auth/v1/token", None),
        ("POST", "/auth/v1/logout", "local"),
        ("GET", "/auth/v1/user", None),  # el email, como contexto de la política
        ("PUT", "/auth/v1/user", None),
        ("POST", "/auth/v1/logout", "others"),
    ]
    assert sb.cuerpo(1) == {"email": EMAIL, "password": ACTUAL}
    assert sb.cuerpo(4) == {"password": NUEVA}
    assert sb.llamadas[3].headers["authorization"] == f"Bearer {jwt}"
    assert sb.llamadas[4].headers["authorization"] == f"Bearer {jwt}"
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["recurso"], evento["motivo"]) == ("ok", "cuenta", "contrasena_cambiada")
    assert ACTUAL not in r.text and NUEVA not in r.text
    _sin_datos(eventos)


async def test_la_auditoria_deja_el_cambio_sin_la_contrasena():
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    assert (await _pedir(app, _jwt(owner=True))).status_code == 200
    filas = [a for a in pool.conn.auditoria if "auth_password_changed" in a]
    assert len(filas) == 1
    assert ACTUAL not in str(filas) and NUEVA not in str(filas) and EMAIL not in str(filas)


@pytest.mark.parametrize("totp_hace", [None, VENTANA + 1, 10_000, -3600])
async def test_el_owner_sin_totp_reciente_recibe_403_y_no_se_toca_nada(eventos, totp_hace):
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    r = await _pedir(app, _jwt(owner=True, totp_hace=totp_hace))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert sb.llamadas == []
    assert eventos.tipos() == ["acceso_denegado"]
    _sin_datos(eventos)


@pytest.mark.parametrize(
    "amr", [[], [{"method": "password", "timestamp": AHORA}], "texto", [None], [{"method": "totp"}]]
)
async def test_una_marca_de_totp_ausente_o_inutilizable_no_vale(amr):
    app, sb, pool = _app()
    _como_owner(pool)
    r = await _pedir(app, _jwt(owner=True, totp_hace=None, amr=amr or ["vacio"]))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert sb.llamadas == []


async def test_el_borde_de_la_ventana_es_inclusivo():
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    assert (await _pedir(app, _jwt(owner=True, totp_hace=VENTANA))).status_code == 200
    assert (await _pedir(app, _jwt(owner=True, totp_hace=VENTANA + 1))).status_code == 403


async def test_la_ventana_sale_de_la_configuracion():
    app, sb, pool = _app(reautenticacion_totp_seg=60)
    _como_owner(pool)
    _preparar(sb)
    assert (await _pedir(app, _jwt(owner=True, totp_hace=60))).status_code == 200
    assert (await _pedir(app, _jwt(owner=True, totp_hace=61))).status_code == 403


async def test_una_marca_en_el_futuro_mas_alla_de_la_tolerancia_no_vale():
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    assert (await _pedir(app, _jwt(owner=True, totp_hace=-30))).status_code == 200
    assert (await _pedir(app, _jwt(owner=True, totp_hace=-31))).status_code == 403


async def test_el_owner_confirma_tambien_con_la_contrasena_actual(eventos):
    app, sb, pool = _app()
    _como_owner(pool)
    _preparar(sb)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await _pedir(app, _jwt(owner=True))
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "contrasena_actual_incorrecta"
    assert not any(c[0] == "PUT" for c in _rutas(sb))


# --- El staff sin segundo factor --------------------------------------------------------------------------------


async def test_el_staff_sin_totp_confirma_con_la_contrasena_actual_y_cambia(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    r = await _pedir(app, _jwt(owner=False, totp_hace=None))
    assert r.status_code == 200
    assert ("PUT", "/auth/v1/user", None) in _rutas(sb) and _rutas(sb)[-1] == ("POST", "/auth/v1/logout", "others")
    assert eventos.de("cambio_credenciales")[0]["motivo"] == "contrasena_cambiada"


async def test_el_staff_con_contrasena_actual_incorrecta_recibe_400_y_no_cambia_nada(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await _pedir(app, _jwt(), actual=_clave())
    assert r.status_code == 400
    assert r.json()["detail"]["codigo"] == "contrasena_actual_incorrecta"
    assert not any(c[0] == "PUT" or c[2] == "others" for c in _rutas(sb))
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["motivo"]) == ("fallido", "contrasena_actual_incorrecta")
    assert r.headers.get_list("set-cookie") == []
    _sin_datos(eventos)


async def test_un_staff_con_sesion_aal2_tambien_pide_el_codigo_reciente():
    app, sb, _ = _app()
    _preparar(sb)
    r = await _pedir(app, _jwt(owner=False, aal="aal2", totp_hace=None))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"


async def test_tras_cinco_fallos_el_sexto_intento_es_429_sin_llamar_a_supabase(eventos):
    app, sb, _ = _app(login_limites=LimitesLogin(por_ip=100, por_email=5, ventana_seg=900))
    _preparar(sb)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    jwt = _jwt()
    for _ in range(5):
        assert (await _pedir(app, jwt)).status_code == 400
    antes = len(sb.llamadas)
    r = await _pedir(app, jwt)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1
    assert len(sb.llamadas) == antes
    # Aunque ahora acierte, sigue bloqueado hasta que pase la ventana.
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    assert (await _pedir(app, jwt)).status_code == 429
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "limite_intentos"
    _sin_datos(eventos)


async def test_el_bloqueo_es_de_la_persona_y_no_de_otra_ni_de_otro_negocio():
    app, sb, _ = _app(login_limites=LimitesLogin(por_ip=100, por_email=2, ventana_seg=900))
    _preparar(sb)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    ana = _jwt(tenant=uuid.uuid4())
    for _ in range(2):
        await _pedir(app, ana)
    assert (await _pedir(app, ana)).status_code == 429
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    otra = _jwt(tenant=uuid.uuid4())
    assert (await _pedir(app, otra)).status_code == 200


async def test_los_aciertos_no_cuentan_para_el_tope():
    app, sb, _ = _app(login_limites=LimitesLogin(por_ip=100, por_email=2, ventana_seg=900))
    _preparar(sb)
    jwt = _jwt()
    for _ in range(6):
        assert (await _pedir(app, jwt)).status_code == 200


# --- La política y las respuestas de Supabase -------------------------------------------------------------------


@pytest.mark.parametrize("nueva", ["corta1!A", "Password123!", "contrasena1234", "aaaaaaaaaaaaaaaa", "x" * 600])
async def test_una_contrasena_que_no_cumple_la_politica_se_rechaza_antes_de_llamar_a_supabase(eventos, nueva):
    app, sb, _ = _app()
    _preparar(sb)
    r = await _pedir(app, _jwt(), nueva=nueva)
    assert r.status_code == 422
    assert sb.llamadas == []
    if len(nueva) <= 1024:
        assert r.json()["detail"]["codigo"] == "contrasena_debil"
        assert eventos.de("cambio_credenciales")[0]["motivo"] == "contrasena_debil"
    assert nueva not in r.text


async def test_una_frase_larga_en_minusculas_y_con_enie_se_acepta_y_llega_a_supabase(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    frase = "ñandú pingüino cigüeña ñoño mañana camión águila ñu"
    r = await _pedir(app, _jwt(), nueva=frase)
    assert r.status_code == 200, r.text
    assert frase not in r.text


async def test_una_contrasena_armada_con_el_email_de_la_persona_se_rechaza_antes_de_cambiarla(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    r = await _pedir(app, _jwt(), nueva="ana.perez.2026")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert ("PUT", "/auth/v1/user", None) not in _rutas(sb)
    assert eventos.de("cambio_credenciales")[0]["motivo"] == "contrasena_debil"


async def test_una_contrasena_armada_con_el_nombre_del_negocio_se_rechaza():
    app, sb, pool = _app()
    pool.conn.nombre_negocio = "Peluqueria Lola"
    _preparar(sb)
    r = await _pedir(app, _jwt(), nueva="peluqueria lola 99")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert ("PUT", "/auth/v1/user", None) not in _rutas(sb)


async def test_si_no_se_puede_leer_el_nombre_del_negocio_el_cambio_sigue_con_el_email_como_contexto():
    app, sb, pool = _app()
    pool.conn.nombre_negocio = None
    _preparar(sb)
    assert (await _pedir(app, _jwt(), nueva="un mate amargo al atardecer")).status_code == 200


async def test_la_nueva_igual_a_la_actual_es_un_error_de_dominio_y_no_cambia_nada(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    r = await _pedir(app, _jwt(), actual=ACTUAL, nueva=ACTUAL)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_igual_a_la_actual"
    assert not any(c[0] == "PUT" for c in _rutas(sb))
    assert eventos.de("cambio_credenciales")[0]["motivo"] == "contrasena_igual_a_la_actual"


@pytest.mark.parametrize(
    ("cuerpo", "codigo", "motivo"),
    [
        ({"error_code": "weak_password"}, "contrasena_debil", "contrasena_debil"),
        ({"error_code": "same_password"}, "contrasena_igual_a_la_actual", "contrasena_igual_a_la_actual"),
    ],
)
async def test_si_supabase_rechaza_la_nueva_el_error_es_de_dominio(eventos, cuerpo, codigo, motivo):
    app, sb, _ = _app()
    _preparar(sb, cambio=(422, cuerpo))
    r = await _pedir(app, _jwt())
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo
    assert not any(c[2] == "others" for c in _rutas(sb))
    assert eventos.de("cambio_credenciales")[0]["motivo"] == motivo
    assert eventos.de("cambio_credenciales")[0]["resultado"] == "fallido"


async def test_si_no_se_pueden_cerrar_las_otras_sesiones_el_cambio_queda_registrado_y_la_respuesta_lo_dice(eventos):
    app, sb, pool = _app()
    _preparar(sb, otras=(500, None))
    r = await _pedir(app, _jwt())
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "sesiones_no_cerradas"
    assert [(e["resultado"], e["motivo"]) for e in eventos.de("cambio_credenciales")] == [
        ("ok", "contrasena_cambiada"),
        ("fallido", "sesiones_no_cerradas"),
    ]
    assert any("auth_password_changed" in a for a in pool.conn.auditoria)


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [("GET", "/auth/v1/user"), ("POST", "/auth/v1/token"), ("PUT", "/auth/v1/user")],
)
@pytest.mark.parametrize("falla", ["red", 503])
async def test_si_supabase_no_responde_es_un_error_de_dominio_y_no_cambia_nada(metodo, ruta, falla):
    app, sb, _ = _app()
    _preparar(sb)
    if falla == "red":
        sb.fallar_red(metodo, ruta)
    else:
        sb.responder(metodo, ruta, 503, {})
    r = await _pedir(app, _jwt())
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    if metodo != "PUT":
        assert not any(c[0] == "PUT" for c in _rutas(sb))


async def test_si_la_base_no_responde_al_validar_la_sesion_el_error_es_de_dominio():
    app, sb, pool = _app()
    _preparar(sb)

    def sin_conexion():
        raise OSError("conexión cortada")

    pool.acquire = sin_conexion
    r = await _pedir(app, _jwt())
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "servicio_no_disponible"
    assert sb.llamadas == []


# --- Forma del pedido, sesión y aislamiento ---------------------------------------------------------------------


async def test_sin_sesion_es_401_y_con_un_token_invalido_tambien():
    app, sb, _ = _app()
    r = await http(app).post(
        RUTA, json={"contrasena_actual": ACTUAL, "contrasena_nueva": NUEVA}, headers={"Origin": ORIGEN}
    )
    assert r.status_code == 401 and sb.llamadas == []
    r = await _pedir(app, "no-es-un-jwt")
    assert r.status_code == 401 and sb.llamadas == []


async def test_un_token_sin_negocio_no_es_una_sesion_del_panel():
    app, sb, _ = _app()
    sin_negocio = token(user_id=uuid.uuid4(), tenant_id=None)
    r = await _pedir(app, sin_negocio)
    assert r.status_code in (401, 403) and sb.llamadas == []


CUERPOS_MALOS = [
    {},
    {"contrasena_actual": ACTUAL},
    {"contrasena_nueva": NUEVA},
    {"contrasena_actual": "", "contrasena_nueva": NUEVA},
    {"contrasena_actual": ACTUAL, "contrasena_nueva": ""},
    {"contrasena_actual": 1, "contrasena_nueva": NUEVA},
    {"contrasena_actual": "a" * 2000, "contrasena_nueva": NUEVA},
    [],
]


@pytest.mark.parametrize("cuerpo", CUERPOS_MALOS)
async def test_un_cuerpo_mal_formado_es_422_y_no_llega_a_supabase(cuerpo):
    app, sb, _ = _app()
    r = await http(app).post(RUTA, json=cuerpo, headers={"Authorization": f"Bearer {_jwt()}", "Origin": ORIGEN})
    assert r.status_code == 422 and sb.llamadas == []
    assert ACTUAL not in r.text and NUEVA not in r.text


async def test_solo_se_cambia_la_cuenta_del_token_aunque_el_cuerpo_nombre_a_otra():
    app, sb, _ = _app()
    _preparar(sb)
    ajena = str(uuid.uuid4())
    jwt = _jwt()
    r = await _pedir(app, jwt, user_id=ajena, email="otra@ejemplo.test", tenant_id=ajena)
    assert r.status_code == 200
    assert ajena not in "".join(str(x.content) for x in sb.llamadas)
    assert {x.headers["authorization"] for x in sb.llamadas if x.method == "PUT"} == {f"Bearer {jwt}"}
    assert sb.cuerpo(1)["email"] == EMAIL  # el email sale de la cuenta del token, no del cuerpo


async def test_dos_negocios_cada_uno_cambia_la_suya_con_su_propio_token(eventos):
    app, sb, _ = _app()
    _preparar(sb)
    a, b = _jwt(tenant=uuid.uuid4()), _jwt(tenant=uuid.uuid4())
    assert (await _pedir(app, a)).status_code == 200
    assert (await _pedir(app, b)).status_code == 200
    puts = [x.headers["authorization"] for x in sb.llamadas if x.method == "PUT"]
    assert puts == [f"Bearer {a}", f"Bearer {b}"]
    tenants = {e["tenant_id"] for e in eventos.de("cambio_credenciales")}
    assert len(tenants) == 2


async def test_tres_pedidos_a_la_vez_terminan_todos_en_una_respuesta_de_dominio():
    app, sb, _ = _app()
    _preparar(sb)
    jwt = _jwt()
    respuestas = await asyncio.gather(*[_pedir(app, jwt) for _ in range(3)])
    assert all(r.status_code < 500 for r in respuestas)


async def test_en_paralelo_con_contrasena_incorrecta_supabase_recibe_como_mucho_el_tope():
    tope = 3
    app, sb, _ = _app(login_limites=LimitesLogin(por_ip=100, por_email=tope, ventana_seg=900))
    _preparar(sb)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    jwt = _jwt()
    respuestas = await asyncio.gather(*[_pedir(app, jwt) for _ in range(tope * 4)])
    estados = sorted(r.status_code for r in respuestas)
    assert estados == [400] * tope + [429] * (tope * 3)
    intentos = [x for x in sb.llamadas if x.method == "POST" and x.url.path == "/auth/v1/token"]
    assert len(intentos) == tope
