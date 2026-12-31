"""Tope de pedidos de la API autenticada de la administración, por sesión (429 `demasiados_pedidos`)."""

import logging
import re
import uuid

import pytest
from turnos_http import claves_de_rutas
from turnos_http.tope_pedidos import TopePorSesion

from admin_backend.app import RUTAS_PUBLICAS, RUTAS_SIN_TOPE_DE_PEDIDOS
from admin_backend.config import Config, ConfigInvalida

from .soporte import ORIGEN, app_de_prueba, bearer, config_prueba, http, token

DATOS = "/settings"


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


def _app(*, sesion: int = 100):
    return app_de_prueba(config=config_prueba(pedidos_limite_sesion=sesion))


def _cabeceras(*, user_id=None, session_id=None, **extra):
    return {**bearer(user_id=user_id or uuid.uuid4(), session_id=str(session_id or uuid.uuid4()), **extra)}


def _es_tope(r) -> bool:
    return r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"


async def test_una_sesion_que_supera_su_tope_recibe_429_con_retry_after_y_no_llega_a_la_base():
    app, _, pool = _app(sesion=3)
    cabeceras = {**_cabeceras(), "Origin": ORIGEN}
    async with http(app) as c:
        for _ in range(3):
            assert (await c.get(DATOS, headers=cabeceras)).status_code == 200
        ejecutado = len(pool.conn.ejecutado)
        r = await c.get(DATOS, headers=cabeceras)
    assert r.status_code == 429, r.text
    assert r.json() == {
        "detail": {
            "codigo": "demasiados_pedidos",
            "mensaje": "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar.",
        }
    }
    assert 1 <= int(r.headers["Retry-After"]) <= 60
    assert r.headers["access-control-expose-headers"] == "Retry-After"  # el panel puede leer la espera
    assert len(pool.conn.ejecutado) == ejecutado


async def test_el_tope_es_de_cada_sesion_y_se_libera_pasada_la_ventana():
    app, _, _ = _app()
    reloj = Reloj()
    app.state.tope_pedidos = TopePorSesion(2, log=logging.getLogger("admin_backend.tope_pedidos"), reloj=reloj)
    cuenta = uuid.uuid4()
    una, otra = _cabeceras(user_id=cuenta), _cabeceras(user_id=cuenta)
    async with http(app) as c:
        for _ in range(2):
            assert (await c.get(DATOS, headers=una)).status_code == 200
        reloj.ahora += 20
        r = await c.get(DATOS, headers=una)
        assert _es_tope(r) and r.headers["Retry-After"] == "40"
        assert (await c.get(DATOS, headers=otra)).status_code == 200
        reloj.ahora += 40
        assert (await c.get(DATOS, headers=una)).status_code == 200


async def test_un_token_que_no_pasa_la_verificacion_no_gasta_el_cupo_de_nadie():
    app, _, _ = _app(sesion=1)
    cuenta, sesion = uuid.uuid4(), str(uuid.uuid4())
    legitimas = _cabeceras(user_id=cuenta, session_id=sesion)
    partes = token(user_id=cuenta, session_id=sesion).rsplit(".", 1)
    invalidos = [
        {"Authorization": f"Bearer {partes[0]}.firmaInventada"},
        _cabeceras(user_id=cuenta, session_id=sesion, exp=-10),
        _cabeceras(user_id=cuenta, session_id=sesion, is_platform_admin=False),
        _cabeceras(user_id=cuenta, session_id=sesion, aal="aal1"),
    ]
    async with http(app) as c:
        for cabeceras in invalidos:
            for _ in range(3):
                assert (await c.get(DATOS, headers=cabeceras)).status_code in (401, 403)
        assert (await c.get(DATOS, headers=legitimas)).status_code == 200


@pytest.mark.parametrize("ruta", ["/auth/mfa/enrolar", "/auth/mfa/verificar"])
async def test_el_segundo_factor_cuenta_para_la_sesion_antes_de_tocar_la_base(ruta):
    app, _, pool = _app(sesion=1)
    cabeceras = _cabeceras(aal="aal1", totp_hace=None)
    async with http(app) as c:
        assert not _es_tope(await c.post(ruta, headers=cabeceras, json={}))
        ejecutado = len(pool.conn.ejecutado)
        assert _es_tope(await c.post(ruta, headers=cabeceras, json={}))
    assert len(pool.conn.ejecutado) == ejecutado


async def test_el_segundo_factor_de_quien_no_es_administrador_no_gasta_cupo():
    app, _, _ = _app(sesion=1)
    sesion = uuid.uuid4()
    ajeno = _cabeceras(session_id=sesion, is_platform_admin=False)
    async with http(app) as c:
        for _ in range(3):
            assert (await c.post("/auth/mfa/enrolar", headers=ajeno)).status_code == 403
        assert (await c.get(DATOS, headers=_cabeceras(session_id=sesion))).status_code == 200


async def test_toda_ruta_autenticada_tiene_tope_o_una_excepcion_declarada():
    app, _, _ = _app(sesion=1)

    @app.get("/ruta-nueva-sin-pensar-en-el-tope")
    async def nueva():
        return {"dato": "x"}

    cabeceras = _cabeceras()
    sin_tope = []
    async with http(app) as c:
        assert (await c.get(DATOS, headers=cabeceras)).status_code == 200  # gasta el cupo de la sesión
        for metodo, plantilla in sorted(claves_de_rutas(app) - RUTAS_PUBLICAS - RUTAS_SIN_TOPE_DE_PEDIDOS):
            ruta = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), plantilla)
            if not _es_tope(await c.request(metodo, ruta, headers=cabeceras)):
                sin_tope.append(f"{metodo} {plantilla}")
    assert sin_tope == []


def test_las_excepciones_del_tope_son_rutas_que_existen():
    app, _, _ = _app()
    assert claves_de_rutas(app) >= RUTAS_SIN_TOPE_DE_PEDIDOS
    assert {("POST", "/auth/refrescar")} == RUTAS_SIN_TOPE_DE_PEDIDOS


async def test_las_rutas_publicas_no_gastan_ni_miran_el_tope():
    app, supabase, _ = _app(sesion=1)
    supabase.responder("POST", "/auth/v1/logout", 204)
    cabeceras = {**_cabeceras(), "Origin": ORIGEN}
    async with http(app) as c:
        await c.get(DATOS, headers=cabeceras)
        for _ in range(3):
            assert (await c.get("/health", headers=cabeceras)).status_code == 200
            assert (await c.post("/auth/logout", headers=cabeceras)).status_code != 429


def test_el_tope_general_no_cambia_los_de_login_refresco_y_mfa():
    app, _, _ = _app(sesion=1)
    auth = app.state.auth
    limites = [
        limitador._limite for limitador in (auth.por_ip, auth.por_email, auth.por_ip_refresco, auth.por_cuenta_mfa)
    ]
    assert limites == [20, 5, 60, 5]


async def test_el_429_no_deja_la_sesion_ni_la_cuenta_en_los_logs(caplog):
    app, _, _ = _app(sesion=1)
    cuenta, sesion = uuid.uuid4(), uuid.uuid4()
    cabeceras = _cabeceras(user_id=cuenta, session_id=sesion)
    caplog.set_level(logging.DEBUG)
    async with http(app) as c:
        await c.get(DATOS, headers=cabeceras)
        assert _es_tope(await c.get(DATOS, headers=cabeceras))
    avisos = [r for r in caplog.records if r.getMessage() == "tope_de_pedidos"]
    assert [(r.motivo, r.codigo_error) for r in avisos] == [("sesion", "demasiados_pedidos")]
    registrado = " ".join(str(vars(r)) for r in avisos)
    assert str(sesion) not in registrado and str(cuenta) not in registrado
    assert str(sesion) not in str(vars(app.state.tope_pedidos._sesiones))


ENTORNO = {
    "ADMIN_DATABASE_URL": "postgresql://u:c@localhost/x?sslmode=require",
    "ADMIN_READONLY_DATABASE_URL": "postgresql://r:c@localhost/x?sslmode=require",
    "SUPABASE_URL": "http://127.0.0.1:54321",
    "SUPABASE_ANON_KEY": "anon",
    "ADMIN_ORIGIN": "http://localhost:5174",
    "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1",
}


def test_el_tope_por_defecto_es_300_por_sesion_y_se_configura_por_entorno():
    assert Config.desde_entorno(ENTORNO).pedidos_limite_sesion == 300
    cambiado = Config.desde_entorno({**ENTORNO, "ADMIN_LIMITE_PEDIDOS_SESION": "120"})
    assert cambiado.pedidos_limite_sesion == 120


@pytest.mark.parametrize("valor", ["0", "-1", "muchos", "1.5"])
def test_un_tope_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="ADMIN_LIMITE_PEDIDOS_SESION"):
        Config.desde_entorno({**ENTORNO, "ADMIN_LIMITE_PEDIDOS_SESION": valor})
