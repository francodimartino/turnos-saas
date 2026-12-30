"""Editar los propios datos contra Postgres real con el rol `web_reservas`.

Lo que el doble en memoria no puede probar: los grants por columna, la RLS, el trigger que cierra el
acceso al cambiar el email, la unicidad del email, el aislamiento entre negocios y dos confirmaciones a la vez.
"""

import asyncio

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend.app import crear_app  # noqa: E402
from web_backend.tests import test_integracion_acceso as _acceso  # noqa: E402
from web_backend.tests.soporte import config_prueba, http  # noqa: E402
from web_backend.tests.test_integracion import _PoolDeUnaConexion  # noqa: E402
from web_backend.tests.test_integracion_acceso import (  # noqa: E402
    EMAIL_NORMALIZADO,
    _abrir_sesion,
    _canjear,
    _cookie,
    _encabezados,
    _token,
)

# Los escenarios de la prueba de acceso (dos negocios activos y la app con el rol real) sirven tal cual.
escenario = _acceso.escenario
servicio = _acceso.servicio
NUEVO = "nueva.casilla@ejemplo.test"
OTRA = "otra.persona@ejemplo.test"


def _con_sesion(token, tenant) -> dict:
    return {**_encabezados(), **_cookie(token, tenant)}


async def _codigo_de_cambio(app, slug, tenant, token, email=NUEVO) -> str:
    r = await http(app).post(
        f"/negocios/{slug}/mis-datos/email/codigos",
        json={"email": email, "turnstile_token": "captcha"},
        headers=_con_sesion(token, tenant),
    )
    assert r.status_code == 202, r.text
    return app.state.cliente_email.ultimo_codigo()


async def _confirmar(app, slug, tenant, token, codigo, email=NUEVO):
    return await http(app).post(
        f"/negocios/{slug}/mis-datos/email",
        json={"email": email, "codigo": codigo},
        headers=_con_sesion(token, tenant),
    )


async def _ficha(db, tenant, email):
    return await db.fetchrow(
        "select id, name, phone, email from public.end_customers where tenant_id = $1 and lower(email) = $2",
        tenant,
        email,
    )


async def test_editar_nombre_y_telefono_con_los_grants_del_rol_sin_tocar_el_otro_negocio(
    servicio, escenario, db_superuser
):
    a, b = escenario["a"], escenario["b"]
    ajena = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, email, name, phone) "
        "values ($1, $2, 'Beto', '+5491155550999') returning id",
        a,
        OTRA,
    )
    await _abrir_sesion(servicio, escenario["slug_b"], b)
    token = await _abrir_sesion(servicio, escenario["slug_a"], a)
    r = await http(servicio).patch(
        f"/negocios/{escenario['slug_a']}/mis-datos",
        json={"nombre": "Ana Pérez", "telefono": "+5491155550999"},
        headers=_con_sesion(token, a),
    )
    assert r.status_code == 200, r.text
    assert "Beto" not in r.text and OTRA not in r.text
    propia = await _ficha(db_superuser, a, EMAIL_NORMALIZADO)
    assert (propia["name"], propia["phone"]) == ("Ana Pérez", "+5491155550999") and propia["id"] != ajena
    assert (await _ficha(db_superuser, a, OTRA))["name"] == "Beto"
    otra_tienda = await _ficha(db_superuser, b, EMAIL_NORMALIZADO)
    assert (otra_tienda["name"], otra_tienda["phone"]) == (None, None)
    fila = await db_superuser.fetchrow(
        "select actor_type, actor_id, tenant_id, metadata::text as metadata from public.audit_log "
        "where action = 'web_datos_editados'"
    )
    assert (fila["actor_type"], fila["actor_id"], fila["tenant_id"]) == ("web", propia["id"], a)
    assert "Ana" not in fila["metadata"] and "5555" not in fila["metadata"]


async def test_cambiar_el_email_cierra_las_demas_sesiones_y_solo_afecta_a_ese_negocio(
    servicio, escenario, db_superuser
):
    a, b, slug = escenario["a"], escenario["b"], escenario["slug_a"]
    token_b = await _abrir_sesion(servicio, escenario["slug_b"], b)
    vieja = await _abrir_sesion(servicio, slug, a)
    token = await _abrir_sesion(servicio, slug, a)
    ficha = (await _ficha(db_superuser, a, EMAIL_NORMALIZADO))["id"]
    codigo = await _codigo_de_cambio(servicio, slug, a, token)
    # Hasta confirmarlo sigue el anterior, y el código de cambio no abre una sesión.
    assert (await _ficha(db_superuser, a, EMAIL_NORMALIZADO))["id"] == ficha
    assert (await _canjear(servicio, slug, codigo, email=NUEVO)).status_code == 401
    r = await _confirmar(servicio, slug, a, token, codigo)
    assert r.status_code == 200, r.text
    nuevo_token = _token(r, a)
    assert (await _ficha(db_superuser, a, NUEVO))["id"] == ficha
    cliente = http(servicio)
    for t, estado in ((vieja, 401), (token, 401), (nuevo_token, 200)):
        assert (await cliente.get(f"/negocios/{slug}/sesion", headers=_cookie(t, a))).status_code == estado
    canales = await db_superuser.fetch(
        "select identificador, verificado_at from public.canales_cliente where tenant_id = $1", a
    )
    assert [c["identificador"] for c in canales] == [NUEVO] and canales[0]["verificado_at"] is not None
    aviso = servicio.state.cliente_email.enviados[-1]
    assert aviso["destino"] == EMAIL_NORMALIZADO
    # El otro negocio, con el mismo email, no se entera.
    assert (await _ficha(db_superuser, b, EMAIL_NORMALIZADO)) is not None
    assert await _ficha(db_superuser, b, NUEVO) is None
    r = await cliente.get(f"/negocios/{escenario['slug_b']}/sesion", headers=_cookie(token_b, b))
    assert r.status_code == 200
    metadata = await db_superuser.fetchval(
        "select metadata::text from public.audit_log where action = 'web_email_cambiado'"
    )
    assert "ejemplo" not in metadata


async def test_el_email_de_otra_ficha_no_une_ni_pisa(servicio, escenario, db_superuser):
    a, slug = escenario["a"], escenario["slug_a"]
    ajena = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, email, name) values ($1, $2, 'Beto') returning id", a, OTRA
    )
    token = await _abrir_sesion(servicio, slug, a)
    codigo = await _codigo_de_cambio(servicio, slug, a, token, OTRA)
    r = await _confirmar(servicio, slug, a, token, codigo, OTRA)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "email_no_disponible"
    assert (await _ficha(db_superuser, a, OTRA))["id"] == ajena
    assert await _ficha(db_superuser, a, EMAIL_NORMALIZADO) is not None
    assert await db_superuser.fetchval("select usado_at is not null from public.codigos_web order by created_at desc")
    assert (await http(servicio).get(f"/negocios/{slug}/sesion", headers=_cookie(token, a))).status_code == 200


async def test_dos_confirmaciones_a_la_vez_del_mismo_codigo_cambian_una_sola_vez(
    servicio, escenario, db_superuser, conectar_como
):
    a, slug = escenario["a"], escenario["slug_a"]
    token = await _abrir_sesion(servicio, slug, a)
    codigo = await _codigo_de_cambio(servicio, slug, a, token)
    segundo = crear_app(
        config_prueba(),
        pool=_PoolDeUnaConexion(await conectar_como("web_reservas")),
        configurar_observabilidad=False,
        turnstile=servicio.state.turnstile,
        cliente_email=servicio.state.cliente_email,
    )
    respuestas = await asyncio.gather(
        _confirmar(servicio, slug, a, token, codigo), _confirmar(segundo, slug, a, token, codigo)
    )
    assert sorted(r.status_code for r in respuestas) == [200, 401]
    assert await db_superuser.fetchval("select count(*) from public.audit_log where action = 'web_email_cambiado'") == 1
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.sesiones_web where tenant_id = $1 and revocada_at is null", a
        )
        == 1
    )
