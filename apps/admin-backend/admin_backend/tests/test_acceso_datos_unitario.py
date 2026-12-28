"""Motivo obligatorio en la impersonación: sin motivo no se abre ni se audita; con motivo queda en `audit_log`."""

import asyncio
import uuid

import pytest
import turnos_queries as tq
from platform_admin import MotivoInvalido

from admin_backend import rutas_impersonacion
from admin_backend.acceso_datos import MOTIVO_MAXIMO, validar_motivo_de_acceso
from admin_backend.tests.soporte import PoolFalso, app_de_prueba, bearer, fila_servicio, http

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
VISTAS = ["servicios", "profesionales", "clientes", "packs", f"bookings/{uuid.uuid4()}"]
DESDE = "2026-03-01T00:00:00Z"
HASTA = "2026-03-08T00:00:00Z"


@pytest.fixture
def escenario(monkeypatch):
    eventos: list[tuple] = []

    async def registrar(conn, action, entity=None, entity_id=None, metadata=None, *, tenant_id=None):
        eventos.append(("audit", action, metadata, tenant_id))

    monkeypatch.setattr(rutas_impersonacion, "registrar", registrar)
    for nombre, valor in (
        ("listar_servicios", [fila_servicio()]),
        ("listar_profesionales", []),
        ("listar_clientes", []),
        ("listar_packs", []),
        ("listar_bookings", []),
        ("detalle_booking", None),
    ):

        def hacer(nombre=nombre, valor=valor):
            async def _f(conn, **kw):
                eventos.append(("lectura", nombre))
                return valor

            monkeypatch.setattr(tq, nombre, _f)

        hacer()
    app, _, _ = app_de_prueba(pool=PoolFalso(), pool_readonly=PoolFalso())
    return app, eventos


def _url(vista):
    base = f"/tenants/{TENANT}/impersonar/{vista}"
    if vista == "bookings":
        base += f"?desde={DESDE}&hasta={HASTA}"
    return base


# --- La regla, sin HTTP ------------------------------------------------------------------------------------------


def test_el_motivo_se_recorta_y_acepta_hasta_el_maximo():
    assert validar_motivo_de_acceso("  consulta del owner  ") == "consulta del owner"
    assert len(validar_motivo_de_acceso("a" * MOTIVO_MAXIMO)) == MOTIVO_MAXIMO


@pytest.mark.parametrize("motivo", [None, "", "   ", "\n\t", 5, ["x"], {"a": 1}, "a" * (MOTIVO_MAXIMO + 1)])
def test_motivo_ausente_vacio_de_otro_tipo_o_demasiado_largo_es_error_de_dominio(motivo):
    with pytest.raises(MotivoInvalido):
        validar_motivo_de_acceso(motivo)


def test_el_error_no_repite_el_valor_recibido():
    secreto = "dato-" + uuid.uuid4().hex
    with pytest.raises(MotivoInvalido) as e:
        validar_motivo_de_acceso(secreto + "x" * MOTIVO_MAXIMO)
    assert secreto not in str(e.value)


# --- Por HTTP ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("vista", VISTAS)
@pytest.mark.parametrize("params", [{}, {"motivo": ""}, {"motivo": "   "}, {"motivo": "a" * (MOTIVO_MAXIMO + 1)}])
async def test_sin_motivo_valido_422_de_dominio_sin_auditar_ni_leer(escenario, vista, params):
    app, eventos = escenario
    async with http(app) as c:
        r = await c.post(_url(vista), params=params, headers=bearer())
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "motivo_invalido"
    assert eventos == []


async def test_el_error_de_motivo_no_devuelve_lo_que_se_mando(escenario):
    app, eventos = escenario
    largo = "ñ" * (MOTIVO_MAXIMO + 1)
    async with http(app) as c:
        r = await c.post(_url("servicios"), params={"motivo": largo}, headers=bearer())
    assert r.status_code == 422 and largo not in r.text


@pytest.mark.parametrize("vista", VISTAS)
async def test_con_motivo_queda_en_el_audit_antes_de_leer_recortado(escenario, vista):
    app, eventos = escenario
    async with http(app) as c:
        r = await c.post(_url(vista), params={"motivo": "  ticket de soporte  "}, headers=bearer())
    assert r.status_code in (200, 404), r.text
    assert eventos[0][0] == "audit" and eventos[0][1] == "impersonate_view"
    assert eventos[0][2]["motivo"] == "ticket de soporte"
    assert eventos[0][3] == TENANT


async def test_motivo_en_el_largo_maximo_pasa(escenario):
    app, eventos = escenario
    async with http(app) as c:
        r = await c.post(_url("servicios"), params={"motivo": "a" * MOTIVO_MAXIMO}, headers=bearer())
    assert r.status_code == 200
    assert eventos[0][2]["motivo"] == "a" * MOTIVO_MAXIMO


async def test_motivo_repetido_usa_uno_solo_y_audita_una_vez(escenario):
    app, eventos = escenario
    async with http(app) as c:
        r = await c.post(f"{_url('servicios')}?motivo=primero&motivo=segundo", headers=bearer())
    assert r.status_code == 200
    audits = [e for e in eventos if e[0] == "audit"]
    assert len(audits) == 1 and audits[0][2]["motivo"] in ("primero", "segundo")


async def test_con_otro_negocio_inexistente_responde_404_de_dominio_sin_audit(escenario):
    app, eventos = escenario
    app.state.obtener_pool().conn.fetchval = _sin_tenant
    async with http(app) as c:
        r = await c.post(_url("servicios"), params={"motivo": "soporte"}, headers=bearer())
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "tenant_no_encontrado"
    assert eventos == []


async def _sin_tenant(sql, *args):
    return None


async def test_sin_aal2_no_se_llega_al_motivo_ni_al_audit(escenario):
    app, eventos = escenario
    async with http(app) as c:
        r = await c.post(_url("servicios"), params={"motivo": "soporte"}, headers=bearer(aal="aal1"))
    assert r.status_code == 403
    assert eventos == []


async def test_pedidos_simultaneos_con_y_sin_motivo_auditan_solo_los_que_traen_motivo(escenario):
    app, eventos = escenario

    async def pedir(i):
        params = {"motivo": f"consulta {i}"} if i % 2 == 0 else {}
        async with http(app) as c:
            return await c.post(_url("servicios"), params=params, headers=bearer())

    respuestas = await asyncio.gather(*(pedir(i) for i in range(20)))
    assert [r.status_code for r in respuestas] == [200 if i % 2 == 0 else 422 for i in range(20)]
    audits = [e for e in eventos if e[0] == "audit"]
    assert sorted(a[2]["motivo"] for a in audits) == sorted(f"consulta {i}" for i in range(0, 20, 2))


async def test_si_falla_la_base_al_auditar_no_se_lee_y_la_respuesta_no_es_un_500(escenario, monkeypatch):
    app, eventos = escenario

    async def registrar_que_falla(*args, **kwargs):
        raise ConnectionError("detalle interno de la base: no debe filtrarse")

    monkeypatch.setattr(rutas_impersonacion, "registrar", registrar_que_falla)
    async with http(app) as c:
        r = await c.post(_url("servicios"), params={"motivo": "soporte"}, headers=bearer())
    assert r.status_code == 503 and "detalle interno" not in r.text
    assert eventos == []
