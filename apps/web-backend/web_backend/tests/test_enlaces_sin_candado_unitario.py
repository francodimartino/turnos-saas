"""Los enlaces privados no hacen fila en ningún candado cuando sirven, las rutas con enlace o código tienen un máximo de
pedidos en curso por IP, reservar no espera el candado de la IP y los cambios de los propios datos tienen un tope por
hora. Base: el doble en memoria, con candados simulados; contra Postgres, la integración ejercita los intentos fallidos
con enlaces en secuencia, no a la vez.
"""

import asyncio
from contextlib import asynccontextmanager

import pytest
from platform_tenancy.pool import TAMANOS_POOL

from web_backend import dependencias
from web_backend.datos_propios import MAX_CAMBIOS_DE_DATOS_HORA
from web_backend.dependencias import MAX_PEDIDOS_SIMULTANEOS_IP
from web_backend.tests import test_aviso_hueco_unitario as hueco
from web_backend.tests import test_enlace_turno_unitario as turno
from web_backend.tests.avance import CORTE_SI_SE_CUELGA_SEG
from web_backend.tests.soporte import ORIGEN, TENANT_A, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import EMAIL_NORMALIZADO, _con_cookie, _sesion_abierta
from web_backend.tests.test_reservas_idempotencia_unitario import _reservar as _reservar_con_clave
from web_backend.tests.test_reservas_unitario import _entrar, _escenario, _reservar
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA

IP = "203.0.113.10"
RUTAS_CON_TOPE_SIMULTANEO = (
    "/negocios/sol/enlace-turno",
    "/negocios/sol/enlace-turno/confirmar",
    "/negocios/sol/enlace-turno/cancelar",
    "/negocios/sol/enlace-turno/horarios",
    "/negocios/sol/enlace-turno/mover",
    "/negocios/sol/aviso-hueco",
    "/negocios/sol/aviso-hueco/confirmar",
    "/negocios/sol/sesion",
    "/negocios/sol/sesion/reautenticar",
    "/negocios/sol/mis-datos/email",
)


# --- Enlaces ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("accion", turno.ACCIONES)
async def test_un_enlace_de_turno_que_sirve_no_espera_ningun_candado_por_ip(accion):
    app, pool, _, token = turno._con_enlace()
    assert (await turno._pedir(app, token, accion)).status_code == 200
    assert pool.conn.acceso.esperados == []


async def test_leer_y_tomar_un_hueco_con_un_enlace_que_sirve_no_espera_ningun_candado_por_ip():
    app, pool, cookie, _, _, token = await hueco._con_aviso()
    pool.conn.acceso.esperados.clear()  # los del ingreso con código, que no son de estas rutas
    assert (await hueco._leer(app, token)).status_code == 200
    assert (await hueco._confirmar(app, cookie, token)).status_code == 201
    assert pool.conn.acceso.esperados == []


async def test_los_fallos_de_una_red_no_bloquean_el_aviso_de_hueco_que_sirve():
    app, _, _, _, _, token = await hueco._con_aviso()
    for _ in range(MAX_FALLOS_ENLACE_IP_HORA):
        assert hueco._detalle(await hueco._leer(app, "A" * 43)) == hueco.NO_DISPONIBLE
    assert hueco._detalle(await hueco._leer(app, "A" * 43)) == (429, "demasiados_intentos")
    assert (await hueco._leer(app, token)).status_code == 200


async def test_con_el_candado_ocupado_no_se_espera_ni_se_anota_y_el_enlace_que_sirve_sigue_andando():
    app, pool, _, token = turno._con_enlace()
    pool.conn.acceso.candados_ocupados = True
    r = await turno._pedir(app, "A" * 43)
    assert turno._detalle(r) == (429, "demasiados_intentos") and r.headers["retry-after"] == "1"
    assert pool.conn.acceso.fallos == []
    assert (await turno._pedir(app, token)).status_code == 200


# --- Reservar no espera el candado de la IP ------------------------------------------------------------------------


async def test_con_otra_reserva_de_la_red_en_curso_no_se_espera_y_reintentar_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.acceso.candados_ocupados = True
    antes = pool.conn.reservas._estado()
    r = await _reservar(app, cookie)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "reintentar_reserva"), r.text
    assert r.headers["retry-after"] == "1"
    assert pool.conn.reservas._estado() == antes
    pool.conn.acceso.candados_ocupados = False
    assert (await _reservar(app, cookie)).status_code == 201


async def test_reintentar_con_la_misma_clave_una_reserva_hecha_la_devuelve_aunque_el_candado_este_ocupado():
    app, pool = _escenario()
    cookie = await _entrar(app)
    hecha = await _reservar_con_clave(app, cookie)
    assert hecha.status_code == 201, hecha.text
    pool.conn.acceso.candados_ocupados = True
    repetida = await _reservar_con_clave(app, cookie)
    assert repetida.status_code == 201 and repetida.json()["id"] == hecha.json()["id"]


# --- Máximo de pedidos en curso por IP ----------------------------------------------------------------------------


@pytest.mark.parametrize("ruta", RUTAS_CON_TOPE_SIMULTANEO)
async def test_con_el_cupo_de_la_ip_lleno_se_rechaza_antes_de_tomar_una_conexion(ruta):
    app, pool = app_de_prueba()
    if ruta.endswith("/sesion"):
        cuerpo = {"email": "ana@ejemplo.test", "codigo": "123456"}
    else:
        cuerpo = {"token": "A" * 43}
        if ruta.endswith("/horarios"):
            cuerpo |= {"desde": "2026-11-09", "hasta": "2026-11-09"}
        if ruta.endswith("/mover"):
            cuerpo |= {"inicio": "2026-11-09T10:00:00-03:00"}
    app.state.pedidos_simultaneos.espera_seg = 0.05
    ocupados = [app.state.pedidos_simultaneos.lugar(IP) for _ in range(MAX_PEDIDOS_SIMULTANEOS_IP)]
    for lugar in ocupados:
        lugar.__enter__()
    r = await http(app).post(ruta, json=cuerpo, headers={"Origin": ORIGEN, "CF-Connecting-IP": IP})
    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert r.headers["retry-after"] == "1"
    assert pool.adquisiciones == 0


async def test_una_ip_no_tiene_mas_pedidos_en_curso_que_el_maximo_y_al_terminar_se_liberan(monkeypatch):
    assert TAMANOS_POOL["web"][1] > MAX_PEDIDOS_SIMULTANEOS_IP
    app, pool, _, token = turno._con_enlace()
    soltar, llenos, adentro = asyncio.Event(), asyncio.Event(), []
    original = dependencias.tenant_tx
    app.state.pedidos_simultaneos.espera_seg = 0.05

    @asynccontextmanager
    async def lento(pool_, tenant_id):
        if len(adentro) < MAX_PEDIDOS_SIMULTANEOS_IP:
            adentro.append(1)
            if len(adentro) == MAX_PEDIDOS_SIMULTANEOS_IP:
                llenos.set()
            await soltar.wait()
        async with original(pool_, tenant_id) as conn:
            yield conn

    monkeypatch.setattr(dependencias, "tenant_tx", lento)
    en_curso = [asyncio.create_task(turno._pedir(app, token)) for _ in range(MAX_PEDIDOS_SIMULTANEOS_IP)]
    await asyncio.wait_for(llenos.wait(), timeout=CORTE_SI_SE_CUELGA_SEG)
    antes = pool.adquisiciones
    assert turno._detalle(await turno._pedir(app, token)) == (429, "demasiados_intentos")
    assert pool.adquisiciones == antes
    assert (await turno._pedir(app, token, ip="203.0.113.99")).status_code == 200  # otra red no se ve afectada
    soltar.set()
    assert [r.status_code for r in await asyncio.gather(*en_curso)] == [200] * MAX_PEDIDOS_SIMULTANEOS_IP
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_el_recorrido_normal_de_un_enlace_no_llega_al_maximo_de_pedidos_en_curso():
    app, _, _, token = turno._con_enlace()
    for accion in ("", "/horarios", "/mover", "", "/horarios", "/confirmar", "", "/cancelar"):
        r = await turno._pedir(app, token, accion)
        assert r.status_code == 200, (accion, r.text)
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_con_los_fallos_agotados_el_hueco_que_sirve_se_puede_tomar():
    app, _, cookie, _, _, token = await hueco._con_aviso()
    for _ in range(MAX_FALLOS_ENLACE_IP_HORA):
        await hueco._leer(app, "A" * 43, ip=IP)
    assert hueco._detalle(await hueco._leer(app, "A" * 43, ip=IP)) == (429, "demasiados_intentos")
    assert (await hueco._confirmar(app, cookie, token)).status_code == 201


# --- Tope de cambios de los propios datos -------------------------------------------------------------------------

MIS_DATOS = "/negocios/sol/mis-datos"


async def _editar(app, token, nombre):
    return await http(app).patch(MIS_DATOS, json={"nombre": nombre}, headers=_con_cookie(token, Origin=ORIGEN))


async def test_los_cambios_de_datos_tienen_un_tope_por_ficha_y_por_hora_cambien_algo_o_no():
    assert MAX_CAMBIOS_DE_DATOS_HORA == 20
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    for n in range(MAX_CAMBIOS_DE_DATOS_HORA - 1):
        assert (await _editar(app, token, f"Ana {n % 2}")).status_code == 200
    ultimo = f"Ana {(MAX_CAMBIOS_DE_DATOS_HORA - 2) % 2}"
    assert (await _editar(app, token, ultimo)).status_code == 200  # sin diferencias también gasta
    assert (await _editar(app, token, ultimo)).status_code == 429
    auditadas = len(pool.conn.acceso.auditoria)
    r = await _editar(app, token, "Otra")
    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    ficha = pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)]
    assert pool.conn.acceso.datos[ficha]["nombre"] == ultimo
    assert len(pool.conn.acceso.auditoria) == auditadas


async def test_el_tope_de_cambios_de_una_ficha_no_alcanza_a_las_demas():
    app, _ = app_de_prueba()
    ana = await _sesion_abierta(app)
    beto = await _sesion_abierta(app, email="beto@ejemplo.test")
    for n in range(MAX_CAMBIOS_DE_DATOS_HORA):
        assert (await _editar(app, ana, f"Ana {n % 2}")).status_code == 200
    assert (await _editar(app, ana, "Otra")).status_code == 429
    assert (await _editar(app, beto, "Beto")).status_code == 200
