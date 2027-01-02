"""Anular el enlace de un turno y confirmar un teléfono contra Postgres real, con el rol `dashboard_service`.

El escenario (negocios A y B con su staff) es el de los tests de clientes. Datos ficticios.
"""

import asyncio
from datetime import datetime

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_dominio.enlace_turno import buscar_enlace_vigente  # noqa: E402
from turnos_negocio import ZONA_HORARIA  # noqa: E402

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes  # noqa: E402
from dashboard_backend.tests.soporte_turnos import app_con_pool  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import (  # noqa: E402, F401
    _alta,
    _con_turnos,
    _h,
    _PoolDeUnaConexion,
    dashboard,
    escenario,  # noqa: F811
)
from dashboard_backend.tests.test_turnos_integracion import _PoolDeVarias  # noqa: E402

TEL = "+5491155500177"


@pytest.fixture
def app(dashboard):  # noqa: F811
    return app_clientes(pool=_PoolDeUnaConexion(dashboard))[0]


async def _ficha_de_la_web(app, db, escenario, phone=TEL, name="Ana Prueba", quien="owner", tenant="a"):  # noqa: F811
    """Una ficha con un teléfono sin comprobar, como queda cuando el número se escribió en la web."""
    r = await _alta(app, escenario, quien, tenant, phone=phone, name=name)
    assert r.status_code == 201, r.text
    ficha = r.json()["id"]
    await db.execute("update public.end_customers set telefono_confiable = false where id = $1::uuid", ficha)
    return ficha


async def _confirmar(app, escenario, ficha, telefono=TEL, quien="owner", tenant="a"):  # noqa: F811
    return await http(app).post(
        f"/clientes/{ficha}/telefono/confirmar", json={"telefono": telefono}, headers=_h(escenario, quien, tenant)
    )


async def _marca(db, ficha):
    return await db.fetchval("select telefono_confiable from public.end_customers where id = $1::uuid", ficha)


async def _auditadas(db, ficha):
    return await db.fetchval(
        "select count(*) from public.audit_log where action = 'customer_phone_confirmed' and entity_id = $1::uuid",
        ficha,
    )


async def _comprobaciones(db, ficha):
    return await db.fetch(
        "select actor_id, metadata->>'resultado' as resultado, metadata::text as detalle from public.audit_log"
        " where action = 'customer_phone_checked' and entity = 'end_customers' and entity_id = $1::uuid"
        " order by created_at",
        ficha,
    )


async def test_cada_intento_queda_guardado_aunque_el_pedido_responda_error(app, db_superuser, escenario):  # noqa: F811
    ficha = await _ficha_de_la_web(app, db_superuser, escenario)
    otra = await _ficha_de_la_web(app, db_superuser, escenario, phone="+5491155500178", name="Ana P.")

    r = await _confirmar(app, escenario, ficha, telefono="+5491155500999", quien="completo")
    assert r.json()["detail"]["codigo"] == "telefono_cambiado", r.text
    [fila] = await _comprobaciones(db_superuser, ficha)
    assert fila["resultado"] == "no_coincide"
    assert "5500999" not in fila["detalle"] and "5500177" not in fila["detalle"]
    actor = fila["actor_id"]
    assert actor is not None

    await db_superuser.execute(
        "update public.end_customers set phone = $2, telefono_confiable = false where id = $1::uuid", otra, TEL
    )
    r = await _confirmar(app, escenario, ficha, quien="completo")
    assert r.json()["detail"]["codigo"] == "cliente_duplicado", r.text
    filas = await _comprobaciones(db_superuser, ficha)
    assert [(f["actor_id"], f["resultado"]) for f in filas] == [(actor, "no_coincide"), (actor, "en_otra_ficha")]
    assert await _marca(db_superuser, ficha) is False


async def test_confirmar_marca_el_numero_audita_una_vez_y_no_cruza_negocios(app, db_superuser, escenario):  # noqa: F811
    ficha = await _ficha_de_la_web(app, db_superuser, escenario)
    r = await http(app).get(f"/clientes/{ficha}", headers=_h(escenario, "owner", escribe=False))
    assert r.json()["telefono_sin_comprobar"] is True

    ajeno = await _confirmar(app, escenario, ficha, quien="b_owner", tenant="b")
    assert ajeno.status_code == 404, ajeno.text
    viejo = await _confirmar(app, escenario, ficha, telefono="+5491155500999")
    assert viejo.json()["detail"]["codigo"] == "telefono_cambiado"
    assert await _marca(db_superuser, ficha) is False

    for _ in range(2):
        r = await _confirmar(app, escenario, ficha, quien="completo")
        assert (r.status_code, r.json()["telefono_sin_comprobar"]) == (200, False), r.text
    assert await _marca(db_superuser, ficha) is True
    assert await _auditadas(db_superuser, ficha) == 1
    # El ajeno no deja nada en esta ficha; el número viejo y la repetición sí, cada uno con su resultado.
    resultados = [f["resultado"] for f in await _comprobaciones(db_superuser, ficha)]
    assert resultados == ["no_coincide", "ya_comprobado"]


async def test_el_mismo_numero_en_otra_ficha_no_marca_ni_une_y_tras_unir_se_puede(app, db_superuser, escenario):  # noqa: F811
    ficha = await _ficha_de_la_web(app, db_superuser, escenario)
    otra = await _ficha_de_la_web(app, db_superuser, escenario, phone="+5491155500178", name="Ana P.")
    # Como las deja la web: el mismo número en dos fichas (el panel no permite crearlas así).
    await db_superuser.execute(
        "update public.end_customers set phone = $2, telefono_confiable = false where id = $1::uuid", otra, TEL
    )

    r = await _confirmar(app, escenario, ficha)
    assert r.status_code == 409, r.text
    assert (r.json()["detail"]["cliente_id"], r.json()["detail"]["cliente_nombre"]) == (otra, "Ana P.")
    assert await _marca(db_superuser, ficha) is False
    assert await db_superuser.fetchval("select deleted_at from public.end_customers where id = $1::uuid", otra) is None

    cuerpo = {"absorber_id": otra, "email_mostrado": None}
    unir = await http(app).post(f"/clientes/{ficha}/unir", json=cuerpo, headers=_h(escenario, "owner"))
    assert unir.status_code == 200, unir.text
    assert unir.json()["cliente"]["telefono_sin_comprobar"] is True
    assert (await _confirmar(app, escenario, ficha)).status_code == 200


async def test_dos_personas_confirmando_a_la_vez_dejan_una_sola_constancia(app, db_superuser, escenario, conectar_como):  # noqa: F811
    ficha = await _ficha_de_la_web(app, db_superuser, escenario)
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    dos, _, _ = app_con_pool(pool)

    respuestas = await asyncio.gather(*(_confirmar(dos, escenario, ficha) for _ in range(2)))

    assert [r.status_code for r in respuestas] == [200, 200], [r.text for r in respuestas]
    assert await _auditadas(db_superuser, ficha) == 1


async def test_el_enlace_anulado_deja_de_servir_y_el_proximo_mensaje_lleva_otro(app, db_superuser, escenario):  # noqa: F811
    tenant = escenario["a"]
    ficha = (await _alta(app, escenario, phone=TEL)).json()["id"]
    turno = (await _con_turnos(db_superuser, tenant, ficha))["confirmado"]

    async def borrador():
        r = await http(app).post(
            "/mensajes/borradores/cambio", json={"booking_id": str(turno)}, headers=_h(escenario, "owner")
        )
        assert r.status_code == 200, r.text
        return r.json()["enlace"].rsplit("#", 1)[1]

    async def en_uso():
        r = await http(app).get(f"/turnos/{turno}", headers=_h(escenario, "owner", escribe=False))
        assert r.status_code == 200, r.text
        return r.json()["enlace_en_uso"]

    async def sirve(token):
        ahora = datetime.now(ZONA_HORARIA)
        return await buscar_enlace_vigente(db_superuser, tenant_id=tenant, token=token, ahora=ahora) is not None

    assert await en_uso() is False
    viejo = await borrador()
    assert (await en_uso(), await sirve(viejo)) == (True, True)

    ruta = f"/turnos/{turno}/enlace/anular"
    assert (await http(app).post(ruta, headers=_h(escenario, "b_owner", "b"))).status_code == 404
    assert await sirve(viejo)
    for _ in range(2):
        r = await http(app).post(ruta, headers=_h(escenario, "owner"))
        assert (r.status_code, r.json()) == (200, {"enlace_en_uso": False}), r.text
    assert (await en_uso(), await sirve(viejo)) == (False, False)
    nuevo = await borrador()
    assert nuevo != viejo and await sirve(nuevo) and not await sirve(viejo)
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where action = 'booking_link_revoked' and entity_id = $1", turno
        )
        == 1
    )
