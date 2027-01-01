"""El máximo de pedidos en curso por IP vale para toda ruta que toma una conexión, con una espera corta antes del 429,
y el cuerpo se lee (con plazo) antes de ocupar un lugar. El pool es el doble en memoria, limitado a las conexiones
reales de la web."""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_tenancy.pool import TAMANOS_POOL
from turnos_email import ErrorEmail

from web_backend import dependencias, entrada, rutas_negocio
from web_backend.tests import test_enlace_turno_unitario as turno
from web_backend.tests.avance import CORTE_SI_SE_CUELGA_SEG, en_fila, hasta_que
from web_backend.tests.soporte import ORIGEN, PROFESIONAL_1, SERVICIO_1, TENANT_A, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import _pedir as _pedir_codigo

CONEXIONES = TAMANOS_POOL["web"][1]
IP = "203.0.113.10"
OTRA_IP = "203.0.113.99"
ID = str(uuid.UUID("99999999-0000-4000-8000-000000000001"))
HUECOS = (
    f"/negocios/sol/huecos?servicio_id={SERVICIO_1}&profesional_id={PROFESIONAL_1}&desde=2026-11-09&hasta=2026-11-09"
)
RUTAS_QUE_HACIAN_FILA = [
    ("GET", HUECOS),
    ("GET", "/negocios/sol/mis-datos"),
    ("PATCH", "/negocios/sol/mis-datos"),
    ("POST", f"/negocios/sol/reservas/{ID}/mover"),
    ("POST", f"/negocios/sol/reservas/{ID}/cancelar"),
    ("POST", "/negocios/sol/lista-espera"),
]


def _pedir(app, metodo, ruta, ip=IP):
    cuerpo = None if metodo == "GET" else {}
    return http(app).request(metodo, ruta, json=cuerpo, headers={"Origin": ORIGEN, "CF-Connecting-IP": ip})


def _pool_chico(monkeypatch, demora):
    """Cada transacción ocupa una de las conexiones del pool; `demora` corre con la conexión tomada."""
    conexiones, ocupadas = asyncio.Semaphore(CONEXIONES), {"ahora": 0, "maximo": 0}
    original = dependencias.tenant_tx

    @asynccontextmanager
    async def chica(pool, tenant_id):
        async with conexiones:
            es_de_a = tenant_id == TENANT_A
            ocupadas["ahora"] += es_de_a
            ocupadas["maximo"] = max(ocupadas["maximo"], ocupadas["ahora"])
            try:
                await demora(tenant_id)
                async with original(pool, tenant_id) as conn:
                    yield conn
            finally:
                ocupadas["ahora"] -= es_de_a

    monkeypatch.setattr(dependencias, "tenant_tx", chica)
    return ocupadas


@pytest.mark.parametrize(("metodo", "ruta"), RUTAS_QUE_HACIAN_FILA)
async def test_veinte_pedidos_de_una_ip_no_dejan_sin_conexion_a_otro_negocio(monkeypatch, metodo, ruta):
    app, _ = app_de_prueba()
    soltar = asyncio.Event()
    retenidos = 0

    async def demora(tenant_id):
        nonlocal retenidos
        if tenant_id == TENANT_A:
            retenidos += 1
            await soltar.wait()

    ocupadas = _pool_chico(monkeypatch, demora)
    muchos = [asyncio.create_task(_pedir(app, metodo, ruta)) for _ in range(20)]
    try:
        # Cada pedido queda retenido, en fila por un lugar o respondido; o el pool de A se llena.
        await hasta_que(
            lambda: ocupadas["maximo"] == CONEXIONES or retenidos + en_fila(app) + sum(p.done() for p in muchos) == 20
        )
        otro = await asyncio.wait_for(_pedir(app, "GET", "/negocios/luna", ip=OTRA_IP), timeout=CORTE_SI_SE_CUELGA_SEG)
        assert otro.status_code == 200, otro.text
        assert ocupadas["maximo"] == dependencias.MAX_PEDIDOS_SIMULTANEOS_IP
    finally:
        soltar.set()
        await asyncio.gather(*muchos)
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_el_uso_normal_de_la_web_no_recibe_429(monkeypatch):
    """La página pide el negocio, la sesión y de a 3 horarios; al cambiar rápido de semana o de servicio, los pedidos
    que el navegador ya canceló siguen en curso en el servidor."""
    app, _ = app_de_prueba()

    soltar = asyncio.Event()

    async def demora(_tenant_id):
        await soltar.wait()

    _pool_chico(monkeypatch, demora)
    limite = app.state.pedidos_simultaneos
    limite.espera_seg = CORTE_SI_SE_CUELGA_SEG  # que la máquina cargada no venza la espera
    rutas = ["/negocios/sol", "/negocios/sol/sesion", *[HUECOS] * 16]

    pedidos = [asyncio.create_task(_pedir(app, "GET", ruta)) for ruta in rutas]
    # Los dieciocho se superponen de verdad: cada uno tiene su lugar, está en fila o ya respondió.
    await hasta_que(
        lambda: sum(limite._en_curso.values()) + en_fila(app) + sum(p.done() for p in pedidos) == len(rutas)
    )
    assert en_fila(app) > 0
    soltar.set()
    respuestas = await asyncio.gather(*pedidos)

    assert [r.status_code for r in respuestas] == [200, 401, *[200] * 16]


async def _con_el_cupo_lleno(app):
    ocupados = [app.state.pedidos_simultaneos.lugar(IP) for _ in range(dependencias.MAX_PEDIDOS_SIMULTANEOS_IP)]
    for lugar in ocupados:
        assert lugar.__enter__()
    return ocupados


@pytest.mark.parametrize("ruta", ["/negocios/sol", HUECOS, "/negocios/sol/mis-datos"])
async def test_sin_lugar_tras_la_espera_es_429_sin_tomar_una_conexion(ruta):
    app, pool = app_de_prueba()
    app.state.pedidos_simultaneos.espera_seg = 0.05
    ocupados = await _con_el_cupo_lleno(app)

    r = await _pedir(app, "GET", ruta)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert r.headers["retry-after"] == "1"
    assert pool.adquisiciones == 0
    assert len(ocupados) == dependencias.MAX_PEDIDOS_SIMULTANEOS_IP


async def test_con_un_lugar_que_se_libera_durante_la_espera_el_pedido_sigue():
    app, _ = app_de_prueba()
    app.state.pedidos_simultaneos.espera_seg = CORTE_SI_SE_CUELGA_SEG
    ocupados = await _con_el_cupo_lleno(app)
    pedido = asyncio.create_task(_pedir(app, "GET", "/negocios/sol"))
    await hasta_que(lambda: pedido.done() or en_fila(app) == 1)
    assert not pedido.done()

    ocupados[0].__exit__(None, None, None)

    assert (await asyncio.wait_for(pedido, timeout=CORTE_SI_SE_CUELGA_SEG)).status_code == 200


async def test_la_fila_de_una_ip_tambien_tiene_tope():
    app, pool = app_de_prueba()
    app.state.pedidos_simultaneos.max_en_fila = 2
    app.state.pedidos_simultaneos.espera_seg = CORTE_SI_SE_CUELGA_SEG
    ocupados = await _con_el_cupo_lleno(app)
    esperando = [asyncio.create_task(_pedir(app, "GET", "/negocios/sol")) for _ in range(2)]
    await hasta_que(lambda: en_fila(app) == 2)

    r = await asyncio.wait_for(_pedir(app, "GET", "/negocios/sol"), timeout=CORTE_SI_SE_CUELGA_SEG)

    assert r.status_code == 429
    for lugar in ocupados:
        lugar.__exit__(None, None, None)
    assert [x.status_code for x in await asyncio.gather(*esperando)] == [200, 200]
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_un_pedido_que_toma_varias_conexiones_seguidas_libera_el_lugar_entre_una_y_otra():
    app, _ = app_de_prueba()
    app.state.pedidos_simultaneos = type(app.state.pedidos_simultaneos)(1, espera_seg=0.05, max_en_fila=0)

    r = await _pedir(app, "GET", "/negocios/sol")  # resuelve el slug y después abre la transacción del negocio

    assert r.status_code == 200, r.text
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_un_pedido_ya_admitido_que_vuelve_por_una_conexion_no_se_rechaza_por_la_fila_llena(monkeypatch):
    app, _ = app_de_prueba()
    app.state.pedidos_simultaneos.max_en_fila = 0
    app.state.pedidos_simultaneos.espera_seg = CORTE_SI_SE_CUELGA_SEG
    original, ocupados, tareas = rutas_negocio.resolver_negocio, [], []

    async def resolver_y_llenar_el_cupo(pool, slug):
        resuelto = await original(pool, slug)  # el pedido ya consiguió lugar una vez
        ocupados.extend(await _con_el_cupo_lleno(app))
        tareas.append(asyncio.create_task(liberar_cuando_haga_fila()))
        return resuelto

    async def liberar_cuando_haga_fila():
        await hasta_que(lambda: en_fila(app) == 1)
        ocupados[0].__exit__(None, None, None)

    monkeypatch.setattr(rutas_negocio, "resolver_negocio", resolver_y_llenar_el_cupo)

    r = await asyncio.wait_for(_pedir(app, "GET", "/negocios/sol"), timeout=CORTE_SI_SE_CUELGA_SEG)

    assert r.status_code == 200, r.text
    await asyncio.gather(*tareas)  # el lugar se liberó con el pedido ya en la fila


@pytest.mark.parametrize("falla_el_envio", [False, True], ids=["activacion", "abandono"])
async def test_lo_que_sigue_al_envio_de_un_codigo_espera_su_lugar_sin_rechazo(falla_el_envio):
    """Mientras el email sale, otros pedidos de la IP ocupan sus lugares más tiempo que la espera normal."""
    app, pool = app_de_prueba()
    app.state.pedidos_simultaneos.espera_seg = 0.02
    ocupados, tareas = [], []

    async def liberar_pasada_la_espera():
        await hasta_que(lambda: en_fila(app) == 1)
        # El plazo de la fila, si lo hubiera, vence antes que esta pausa: los temporizadores corren en orden.
        await asyncio.sleep(5 * app.state.pedidos_simultaneos.espera_seg)
        ocupados[0].__exit__(None, None, None)

    async def durante_el_envio(_texto):
        ocupados.extend(await _con_el_cupo_lleno(app))
        tareas.append(asyncio.create_task(liberar_pasada_la_espera()))

    app.state.cliente_email.durante_envio = durante_el_envio
    if falla_el_envio:
        app.state.cliente_email.error = ErrorEmail()

    r = await asyncio.wait_for(_pedir_codigo(http(app), ip=IP), timeout=CORTE_SI_SE_CUELGA_SEG)

    [codigo] = pool.conn.acceso.codigos
    if falla_el_envio:
        assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "envio_no_disponible"), r.text
        assert codigo["usado"] and not codigo["activado"]
    else:
        assert r.status_code == 202, r.text
        assert codigo["activado"]
    await asyncio.gather(*tareas)


class CuerpoQueNoLlega:
    """Un cliente que declara un cuerpo y no lo manda, por ASGI directo."""

    def __init__(self, app, ruta, ip=IP):
        self.enviado: list[dict] = []
        self.pidio_el_cuerpo = asyncio.Event()
        encabezados = [
            (b"origin", ORIGEN.encode()),
            (b"cf-connecting-ip", ip.encode()),
            (b"content-type", b"application/json"),
            (b"content-length", b"100"),
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": ruta,
            "raw_path": ruta.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": encabezados,
            "client": (ip, 40000),
            "server": ("reservas-api.ejemplo.test", 443),
        }
        self.tarea = asyncio.create_task(app(scope, self._recibir, self._enviar))

    async def _recibir(self):
        self.pidio_el_cuerpo.set()
        await asyncio.Event().wait()

    async def _enviar(self, mensaje):
        self.enviado.append(mensaje)


@pytest.mark.parametrize("ruta", ["/negocios/sol/sesion/reautenticar", "/negocios/sol/mis-datos/email"])
async def test_los_pedidos_con_el_cuerpo_a_medias_no_ocupan_el_lugar_de_la_ip(monkeypatch, ruta):
    # El plazo del cuerpo no vence durante la prueba: si ocuparan un lugar, no lo soltarían.
    monkeypatch.setattr(entrada, "PLAZO_CUERPO_SEG", 10 * CORTE_SI_SE_CUELGA_SEG)
    app, _, _, token = turno._con_enlace()
    detenidos = [CuerpoQueNoLlega(app, ruta) for _ in range(dependencias.MAX_PEDIDOS_SIMULTANEOS_IP)]
    try:
        await hasta_que(lambda: all(d.pidio_el_cuerpo.is_set() for d in detenidos))
        r = await asyncio.wait_for(turno._pedir(app, token, ip=IP), timeout=CORTE_SI_SE_CUELGA_SEG)
        assert r.status_code == 200, r.text
        assert app.state.pedidos_simultaneos.cantidad_claves() == 0
    finally:
        for detenido in detenidos:
            detenido.tarea.cancel()
        await asyncio.gather(*(d.tarea for d in detenidos), return_exceptions=True)


async def test_un_cuerpo_que_no_termina_de_llegar_se_corta_por_plazo(monkeypatch):
    assert entrada.PLAZO_CUERPO_SEG == 10
    monkeypatch.setattr(entrada, "PLAZO_CUERPO_SEG", 0.05)
    app, pool = app_de_prueba()
    detenido = CuerpoQueNoLlega(app, "/negocios/sol/sesion/reautenticar")

    await asyncio.wait_for(detenido.tarea, timeout=CORTE_SI_SE_CUELGA_SEG)

    inicio, cuerpo = detenido.enviado[0], b"".join(m.get("body", b"") for m in detenido.enviado[1:])
    assert inicio["status"] == 408
    assert json.loads(cuerpo)["detail"]["codigo"] == "pedido_incompleto"
    assert dict(inicio["headers"])[b"access-control-allow-origin"] == ORIGEN.encode()
    assert pool.adquisiciones == 0
