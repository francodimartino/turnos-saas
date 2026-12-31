"""Tope de pedidos de la API autenticada del panel: por sesión y por negocio (429 `demasiados_pedidos`)."""

import json
import logging
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Any

import pytest
from fastapi import Depends
from turnos_http import claves_de_rutas
from turnos_observabilidad.logs import FormateadorJson

import dashboard_backend
from dashboard_backend import tope_pedidos
from dashboard_backend.app import RUTAS_PUBLICAS, RUTAS_SIN_TOPE_DE_PEDIDOS
from dashboard_backend.config import Config, ConfigInvalida
from dashboard_backend.dependencias import sesion_actual
from dashboard_backend.tope_pedidos import TopePedidos

from .soporte import ORIGEN, ConnFalsa, PoolFalso, app_de_prueba, config_prueba, http, token

DATOS = "/reglas-disponibilidad"


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


class ConnDeNegocios(ConnFalsa):
    """Solo los pares (negocio, cuenta) de `miembros` tienen pertenencia viva; el resto, como un negocio ajeno."""

    def __init__(self) -> None:
        super().__init__()
        self.miembros: set[tuple[uuid.UUID, uuid.UUID]] = set()

    async def fetchrow(self, sql, *args):
        if "from public.tenants t" in sql and (args[0], args[1]) not in self.miembros:
            return None
        return await super().fetchrow(sql, *args)


def _app(*, sesion: int = 100, negocio: int = 100, pool=None):
    app, supabase, pool = app_de_prueba(
        pool=pool, config=config_prueba(pedidos_limite_sesion=sesion, pedidos_limite_negocio=negocio)
    )
    return app, supabase, pool


def _cabeceras(*, negocio=None, user_id=None, session_id=None, **extra):
    acceso = token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=negocio or uuid.uuid4(),
        session_id=session_id or uuid.uuid4(),
        **extra,
    )
    return {"Authorization": f"Bearer {acceso}", "Origin": ORIGEN}


def _es_tope(r) -> bool:
    return r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"


async def test_una_sesion_que_supera_su_tope_recibe_429_en_espanol_con_retry_after():
    app, _, pool = _app(sesion=3)
    cabeceras = _cabeceras()
    async with http(app) as c:
        for _ in range(3):
            assert (await c.get(DATOS, headers=cabeceras)).status_code == 200
        adquisiciones = pool.adquisiciones
        r = await c.get(DATOS, headers=cabeceras)
    assert r.status_code == 429, r.text
    assert r.json() == {
        "detail": {
            "codigo": "demasiados_pedidos",
            "mensaje": "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar.",
        }
    }
    assert 1 <= int(r.headers["Retry-After"]) <= 60
    assert pool.adquisiciones == adquisiciones  # el tope por sesión corta antes de tocar la base


async def test_el_tope_es_de_cada_sesion_y_se_libera_pasada_la_ventana():
    app, _, _ = _app(sesion=2)
    reloj = Reloj()
    app.state.tope_pedidos = TopePedidos(por_sesion=2, por_negocio=100, reloj=reloj)
    negocio, cuenta = uuid.uuid4(), uuid.uuid4()
    una = _cabeceras(negocio=negocio, user_id=cuenta)
    otra = _cabeceras(negocio=negocio, user_id=cuenta)
    async with http(app) as c:
        for _ in range(2):
            assert (await c.get(DATOS, headers=una)).status_code == 200
        reloj.ahora += 20
        r = await c.get(DATOS, headers=una)
        assert _es_tope(r) and r.headers["Retry-After"] == "40"
        assert (await c.get(DATOS, headers=otra)).status_code == 200
        reloj.ahora += 40
        assert (await c.get(DATOS, headers=una)).status_code == 200


async def test_el_tope_por_negocio_suma_todas_sus_sesiones_y_no_toca_a_otro_negocio():
    app, _, _ = _app(negocio=3)
    lleno, libre = uuid.uuid4(), uuid.uuid4()
    async with http(app) as c:
        for _ in range(3):
            assert (await c.get(DATOS, headers=_cabeceras(negocio=lleno))).status_code == 200
        r = await c.get(DATOS, headers=_cabeceras(negocio=lleno))
        assert _es_tope(r), r.text
        assert 1 <= int(r.headers["Retry-After"]) <= 60
        for _ in range(3):
            assert (await c.get(DATOS, headers=_cabeceras(negocio=libre))).status_code == 200


async def test_una_cuenta_no_gasta_el_cupo_de_un_negocio_ajeno_declarandolo_en_el_encabezado():
    pool = PoolFalso()
    conn = pool.conn = ConnDeNegocios()
    app, _, _ = _app(negocio=2, pool=pool)
    victima, propio = uuid.uuid4(), uuid.uuid4()
    duenia, intrusa = uuid.uuid4(), uuid.uuid4()
    conn.miembros = {(victima, duenia), (propio, intrusa)}
    ataque = {**_cabeceras(negocio=propio, user_id=intrusa), "X-Negocio-Id": str(victima)}
    async with http(app) as c:
        for _ in range(5):
            r = await c.get(DATOS, headers=ataque)
            assert r.status_code == 403 and r.json()["detail"]["codigo"] == "negocio_no_disponible", r.text
        legitima = _cabeceras(negocio=victima, user_id=duenia)
        for _ in range(2):
            assert (await c.get(DATOS, headers=legitima)).status_code == 200
        assert _es_tope(await c.get(DATOS, headers=legitima))


async def test_entrar_a_un_negocio_cuenta_para_ese_negocio():
    app, _, _ = _app(negocio=1)
    elegido = uuid.uuid4()
    cabeceras = _cabeceras()
    async with http(app) as c:
        r = await c.post(f"/auth/negocios/{elegido}/entrar", headers=cabeceras)
        assert r.status_code == 200, r.text
        assert _es_tope(await c.get(DATOS, headers=_cabeceras(negocio=elegido)))


async def test_una_ruta_nueva_que_usa_la_sesion_viva_queda_con_el_tope_del_negocio():
    app, _, _ = _app(negocio=1)

    @app.get("/ruta-nueva")
    async def nueva(sesion: Annotated[Any, Depends(sesion_actual)]):
        return {"ok": True}

    negocio = uuid.uuid4()
    async with http(app) as c:
        assert (await c.get("/ruta-nueva", headers=_cabeceras(negocio=negocio))).status_code == 200
        assert _es_tope(await c.get("/ruta-nueva", headers=_cabeceras(negocio=negocio)))


def test_un_pedido_que_abre_varias_transacciones_cuenta_una_sola_vez_por_negocio():
    tope = TopePedidos(por_sesion=100, por_negocio=1)
    pedido, negocio = SimpleNamespace(), uuid.uuid4()
    for _ in range(3):
        tope.contar_negocio(pedido, negocio)
    with pytest.raises(Exception) as error:
        tope.contar_negocio(SimpleNamespace(), negocio)
    assert error.value.status_code == 429


async def test_toda_ruta_autenticada_tiene_tope_o_una_excepcion_declarada():
    app, _, _ = _app(sesion=1)

    @app.get("/ruta-nueva-sin-pensar-en-el-tope")
    async def nueva():
        return {"dato": "x"}

    cabeceras = _cabeceras(is_owner=True, aal="aal2", has_mfa=True)
    sin_tope = []
    async with http(app) as c:
        assert (await c.get("/auth/negocios", headers=cabeceras)).status_code == 200  # gasta el cupo de la sesión
        for metodo, plantilla in sorted(claves_de_rutas(app) - RUTAS_PUBLICAS - RUTAS_SIN_TOPE_DE_PEDIDOS):
            ruta = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), plantilla)
            if not _es_tope(await c.request(metodo, ruta, headers=cabeceras)):
                sin_tope.append(f"{metodo} {plantilla}")
    assert sin_tope == []


def test_las_excepciones_del_tope_son_rutas_que_existen():
    app, _, _ = _app()
    assert claves_de_rutas(app) >= RUTAS_SIN_TOPE_DE_PEDIDOS
    assert {("POST", "/auth/refrescar")} == RUTAS_SIN_TOPE_DE_PEDIDOS


def test_el_negocio_solo_se_valida_donde_se_cuenta_su_cupo():
    """Quien resuelva el negocio por fuera de `dependencias.py` se saltearía el tope por negocio."""
    paquete = Path(dashboard_backend.__file__).parent
    patron = re.compile(r"\b(sesion_dashboard_en_vivo|autenticar_dashboard|dependencia_dashboard)\b")
    usan = {r.name for r in paquete.glob("*.py") if patron.search(r.read_text(encoding="utf-8"))}
    assert usan == {"dependencias.py"}


async def test_las_rutas_publicas_no_gastan_ni_miran_el_tope():
    app, supabase, _ = _app(sesion=1)
    supabase.responder("POST", "/auth/v1/logout", 204)
    cabeceras = _cabeceras()
    async with http(app) as c:
        await c.get(DATOS, headers=cabeceras)
        for _ in range(3):
            assert (await c.get("/health", headers=cabeceras)).status_code == 200
            assert (await c.post("/auth/logout", headers=cabeceras)).status_code != 429


async def test_el_429_no_deja_la_sesion_ni_la_cuenta_en_los_logs(caplog):
    app, _, _ = _app(sesion=1)
    cuenta, sesion = uuid.uuid4(), uuid.uuid4()
    cabeceras = _cabeceras(user_id=cuenta, session_id=sesion)
    caplog.set_level(logging.DEBUG)
    async with http(app) as c:
        await c.get(DATOS, headers=cabeceras)
        assert _es_tope(await c.get(DATOS, headers=cabeceras))
    avisos = [r for r in caplog.records if r.getMessage() == "tope_de_pedidos"]
    assert [r.motivo for r in avisos] == ["sesion"]
    registrado = " ".join(str(vars(r)) for r in caplog.records if r.name.startswith("dashboard_backend"))
    assert str(sesion) not in registrado
    assert str(sesion) not in str(vars(app.state.tope_pedidos._sesiones))


def _avisos(caplog) -> list[dict]:
    """Los `tope_de_pedidos` tal como salen escritos: pasados por el formateador, que descarta lo no declarado."""
    formateador = FormateadorJson()
    return [json.loads(formateador.format(r)) for r in caplog.records if r.getMessage() == "tope_de_pedidos"]


async def test_el_aviso_del_tope_por_negocio_dice_de_que_negocio_es(caplog):
    app, _, _ = _app(negocio=1)
    negocio, cuenta, sesion = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with http(app) as c:
        await c.get(DATOS, headers=_cabeceras(negocio=negocio))
        assert _es_tope(await c.get(DATOS, headers=_cabeceras(negocio=negocio, user_id=cuenta, session_id=sesion)))
    [aviso] = _avisos(caplog)
    assert (aviso["motivo"], aviso["tenant_id"]) == ("negocio", str(negocio))
    assert str(sesion) not in json.dumps(aviso) and str(cuenta) not in json.dumps(aviso)


async def test_el_aviso_del_tope_por_sesion_dice_el_ultimo_negocio_validado_en_ella(caplog):
    # El tope por sesión corta antes de validar la pertenencia: el negocio se sabe por los pedidos anteriores.
    app, _, _ = _app(sesion=1)
    negocio, sesion = uuid.uuid4(), uuid.uuid4()
    cabeceras = _cabeceras(negocio=negocio, session_id=sesion)
    async with http(app) as c:
        assert (await c.get(DATOS, headers=cabeceras)).status_code == 200
        assert _es_tope(await c.get(DATOS, headers=cabeceras))
    [aviso] = _avisos(caplog)
    assert (aviso["motivo"], aviso["tenant_id"]) == ("sesion", str(negocio))
    assert str(sesion) not in json.dumps(aviso)
    assert str(sesion) not in str(vars(app.state.tope_pedidos))


async def test_el_aviso_del_tope_por_sesion_sin_negocio_validado_no_inventa_ninguno(caplog):
    app, _, _ = _app(sesion=1)
    cabeceras = {**_cabeceras(), "X-Negocio-Id": str(uuid.uuid4())}
    async with http(app) as c:
        assert (await c.get("/auth/negocios", headers=cabeceras)).status_code == 200  # no valida ningún negocio
        assert _es_tope(await c.get(DATOS, headers=cabeceras))
    [aviso] = _avisos(caplog)
    assert aviso["motivo"] == "sesion" and "tenant_id" not in aviso


async def test_el_aviso_no_atribuye_a_un_negocio_un_pedido_que_declara_otro(caplog):
    app, _, _ = _app(sesion=1)
    cabeceras = _cabeceras()
    async with http(app) as c:
        assert (await c.get(DATOS, headers={**cabeceras, "X-Negocio-Id": str(uuid.uuid4())})).status_code == 200
        assert _es_tope(await c.get(DATOS, headers={**cabeceras, "X-Negocio-Id": str(uuid.uuid4())}))
    [aviso] = _avisos(caplog)
    assert "tenant_id" not in aviso


def test_lo_que_se_recuerda_de_las_sesiones_tiene_un_maximo(monkeypatch):
    monkeypatch.setattr(tope_pedidos, "SESIONES_RECORDADAS", 2)
    tope = TopePedidos(por_sesion=100, por_negocio=100)
    for _ in range(5):
        pedido = SimpleNamespace()
        tope.contar_sesion(SimpleNamespace(session_id=uuid.uuid4(), user_id=uuid.uuid4(), estado_pedido=pedido))
        tope.contar_negocio(pedido, uuid.uuid4())
    assert len(tope._negocio_de_sesion) == 2


async def test_el_panel_puede_leer_retry_after_entre_origenes():
    app, _, _ = _app(sesion=1)
    cabeceras = _cabeceras()
    async with http(app) as c:
        await c.get(DATOS, headers=cabeceras)
        r = await c.get(DATOS, headers=cabeceras)
    assert r.headers["access-control-allow-origin"] == ORIGEN
    assert r.headers["access-control-expose-headers"] == "Retry-After"


ENTORNO = {
    "DASHBOARD_DATABASE_URL": "postgresql://u:c@localhost/x?sslmode=require",
    "SUPABASE_URL": "http://127.0.0.1:54321",
    "SUPABASE_ANON_KEY": "anon",
    "DASHBOARD_ORIGIN": "http://localhost:5173",
    "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1",
}


def test_el_tope_por_defecto_es_300_por_sesion_y_900_por_negocio_y_se_configura_por_entorno():
    config = Config.desde_entorno(ENTORNO)
    assert (config.pedidos_limite_sesion, config.pedidos_limite_negocio) == (300, 900)
    cambiado = Config.desde_entorno(
        {**ENTORNO, "PANEL_LIMITE_PEDIDOS_SESION": "120", "PANEL_LIMITE_PEDIDOS_NEGOCIO": "600"}
    )
    assert (cambiado.pedidos_limite_sesion, cambiado.pedidos_limite_negocio) == (120, 600)


async def test_con_los_valores_por_defecto_una_sola_sesion_no_agota_el_cupo_del_negocio():
    config = Config.desde_entorno(ENTORNO)
    app, _, _ = _app()
    app.state.tope_pedidos = TopePedidos(config.pedidos_limite_sesion, config.pedidos_limite_negocio, reloj=Reloj())
    negocio = uuid.uuid4()
    una, otra = _cabeceras(negocio=negocio), _cabeceras(negocio=negocio)
    async with http(app) as c:
        for _ in range(config.pedidos_limite_sesion):
            assert (await c.get(DATOS, headers=una)).status_code == 200
        assert _es_tope(await c.get(DATOS, headers=una))
        assert (await c.get(DATOS, headers=otra)).status_code == 200


@pytest.mark.parametrize("variable", ["PANEL_LIMITE_PEDIDOS_SESION", "PANEL_LIMITE_PEDIDOS_NEGOCIO"])
@pytest.mark.parametrize("valor", ["0", "-1", "muchos"])
def test_un_tope_invalido_impide_arrancar(variable, valor):
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**ENTORNO, variable: valor})
