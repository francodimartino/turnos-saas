"""Lista de espera y enlace de un aviso de hueco contra Postgres real con el rol `web_reservas`: los grants y triggers,
los topes, que leer no cambie nada, la concurrencia al tomar un hueco y el orden de bloqueo con anonimizar y unir."""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from turnos_dominio.lista_espera import generar_clave_de_enlace, huella_de_clave_de_enlace  # noqa: E402

from web_backend.politica import VERSION_POLITICA  # noqa: E402
from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _hora  # noqa: E402
from web_backend.tests.test_integracion_acceso import _cookie, _encabezados  # noqa: E402
from web_backend.tests.test_integracion_carreras import _ip, _juntos, _sesiones  # noqa: E402
from web_backend.tests.test_integracion_reservas import (  # noqa: E402
    EMAIL_ANA,
    NOMBRE,
    TELEFONO,
    _apps_concurrentes,
    _contar,
    _ficha,
    _proximo_lunes,
    _sesion,
)
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA  # noqa: E402

servicio = _res.servicio
CLAVE_CANAL = "channel_user_hmac_key"
# Cuántas personas toman a la vez el mismo hueco.
PERSONAS = 6


@pytest.fixture
async def escenario(db_superuser):
    """El de las reservas; antes de su limpieza borra lo propio de este módulo."""
    generador = _res.escenario.__wrapped__(db_superuser)
    datos = await anext(generador)
    try:
        yield datos
    finally:
        negocios = [datos["a"], datos["b"]]
        for tabla in ("avisos_hueco", "lista_espera", "fallos_codigo_web"):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", negocios)  # noqa: S608
        await anext(generador, None)


def _pedido(escenario, **cambios) -> dict:
    base = {
        "servicio_id": str(escenario["servicio_a"]),
        "profesional_id": str(escenario["profesional_a"]),
        "dia": _proximo_lunes(),
        "franja": "manana",
        "nombre": NOMBRE,
        "telefono": TELEFONO,
        "acepta_politica": True,
        "version_politica": VERSION_POLITICA,
    }
    return {**base, **cambios}


async def _anotar(app, escenario, token, **cambios):
    return await http(app).post(
        f"/negocios/{escenario['slug_a']}/lista-espera",
        json=_pedido(escenario, **cambios),
        headers={**_encabezados(), **_cookie(token, escenario["a"])},
    )


async def _aviso(db, escenario, pedido_id, hhmm="10:00") -> str:
    """Un aviso vigente para el pedido, como lo crearía el panel; devuelve el token del enlace."""
    token = generar_clave_de_enlace()
    inicio = _hora(_proximo_lunes(), hhmm)
    await db.execute(
        "insert into public.avisos_hueco (tenant_id, lista_espera_id, professional_id, time_range, token_hash, "
        "vence_at) values ($1, $2, $3, tstzrange($4::timestamptz, $4::timestamptz + interval '30 minutes'), $5, $4)",
        escenario["a"],
        uuid.UUID(str(pedido_id)),
        escenario["profesional_a"],
        inicio,
        huella_de_clave_de_enlace(token),
    )
    return token


async def _leer(app, escenario, token, *, slug=None, ip="203.0.113.10"):
    return await http(app).post(
        f"/negocios/{slug or escenario['slug_a']}/aviso-hueco", json={"token": token}, headers=_encabezados(ip)
    )


async def _tomar(app, escenario, sesion, token, *, ip="203.0.113.10"):
    return await http(app).post(
        f"/negocios/{escenario['slug_a']}/aviso-hueco/confirmar",
        json={"token": token},
        headers={**_encabezados(ip), **_cookie(sesion, escenario["a"])},
    )


async def _foto(db, escenario) -> dict:
    """Todo lo que leer un enlace podría tocar."""
    tablas = (
        "avisos_hueco",
        "lista_espera",
        "bookings",
        "end_customers",
        "audit_log",
        "notification_outbox",
        "reservas_web_ip",
        "fallos_codigo_web",
    )
    return {
        t: sorted(
            r["fila"]
            for r in await db.fetch(
                f"select to_jsonb(x)::text as fila from public.{t} x where tenant_id = $1",  # noqa: S608
                escenario["a"],
            )
        )
        for t in tablas
    }


async def test_anotarse_repetir_ver_en_mis_datos_y_borrar(servicio, escenario, db_superuser):
    sesion = await _sesion(servicio, escenario)
    r = await _anotar(servicio, escenario, sesion)
    assert r.status_code == 201, r.text
    pedido = r.json()
    repetido = await _anotar(servicio, escenario, sesion)
    assert (repetido.status_code, repetido.json()["id"]) == (200, pedido["id"])
    cualquiera = await _anotar(servicio, escenario, sesion, profesional_id=None, franja="tarde")
    assert cualquiera.status_code == 201 and cualquiera.json()["profesional"] is None
    assert await _contar(db_superuser, "lista_espera", escenario["a"]) == 2
    cookie = _cookie(sesion, escenario["a"])
    datos = await http(servicio).get(f"/negocios/{escenario['slug_a']}/mis-datos", headers=cookie)
    assert datos.status_code == 200, datos.text
    assert {p["id"] for p in datos.json()["lista_espera"]} == {pedido["id"], cualquiera.json()["id"]}
    borrado = await http(servicio).delete(
        f"/negocios/{escenario['slug_a']}/lista-espera/{pedido['id']}", headers={**_encabezados(), **cookie}
    )
    assert borrado.status_code == 204, borrado.text
    lista = await http(servicio).get(f"/negocios/{escenario['slug_a']}/lista-espera", headers=cookie)
    assert [p["id"] for p in lista.json()["pedidos"]] == [cualquiera.json()["id"]]
    filas = await db_superuser.fetch(
        "select action, actor_type, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action like 'web_lista_espera%' order by chain_seq",
        escenario["a"],
    )
    assert [f["action"] for f in filas] == [
        "web_lista_espera_anotada",
        "web_lista_espera_anotada",
        "web_lista_espera_borrada",
    ]
    assert {f["actor_type"] for f in filas} == {"web"}
    for f in filas:
        assert NOMBRE not in f["metadata"] and EMAIL_ANA not in f["metadata"]


async def test_leer_el_enlace_no_cambia_nada_y_de_otro_negocio_responde_como_uno_inexistente(
    servicio, escenario, db_superuser
):
    sesion = await _sesion(servicio, escenario)
    pedido = (await _anotar(servicio, escenario, sesion)).json()
    token = await _aviso(db_superuser, escenario, pedido["id"])
    antes = await _foto(db_superuser, escenario)
    r = await _leer(servicio, escenario, token)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"negocio", "servicio", "profesional", "inicio", "fin"}
    assert await _foto(db_superuser, escenario) == antes
    ajeno = await _leer(servicio, escenario, token, slug=escenario["slug_b"])
    inexistente = await _leer(servicio, escenario, "A" * 43, slug=escenario["slug_b"])
    assert ajeno.status_code == inexistente.status_code == 404 and ajeno.json() == inexistente.json()


async def test_los_intentos_que_no_sirven_tienen_tope_por_ip(servicio, escenario, db_superuser):
    for _ in range(MAX_FALLOS_ENLACE_IP_HORA):
        assert (await _leer(servicio, escenario, "A" * 43)).status_code == 404
    r = await _leer(servicio, escenario, "A" * 43)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert await _contar(db_superuser, "fallos_codigo_web", escenario["a"]) == MAX_FALLOS_ENLACE_IP_HORA


async def test_tomar_el_hueco_crea_el_turno_usa_el_aviso_y_cumple_el_pedido(servicio, escenario, db_superuser):
    sesion = await _sesion(servicio, escenario)
    pedido = (await _anotar(servicio, escenario, sesion)).json()
    token = await _aviso(db_superuser, escenario, pedido["id"])
    r = await _tomar(servicio, escenario, sesion, token)
    assert r.status_code == 201, r.text
    ficha = await _ficha(db_superuser, escenario["a"])
    turno = await db_superuser.fetchrow(
        "select id, end_customer_id, lower(time_range) as inicio from public.bookings where tenant_id = $1",
        escenario["a"],
    )
    assert (str(turno["id"]), turno["end_customer_id"]) == (r.json()["id"], ficha["id"])
    assert turno["inicio"] == _hora(_proximo_lunes(), "10:00")
    estado = await db_superuser.fetchval("select estado from public.lista_espera where tenant_id = $1", escenario["a"])
    assert estado == "cumplido"
    assert await db_superuser.fetchval(
        "select usado_at is not null from public.avisos_hueco where tenant_id = $1", escenario["a"]
    )
    assert (await _leer(servicio, escenario, token)).status_code == 404


async def _rivales(conectar_como, db, escenario, *, mismo_aviso: bool):
    """`PERSONAS` avisos sobre el mismo horario, cada uno con su pedido, sesión y conexión."""
    apps = await _apps_concurrentes(conectar_como, PERSONAS)
    sesiones = await _sesiones(apps, escenario, "hueco")
    tokens = []
    for n, (app, sesion) in enumerate(zip(apps, sesiones, strict=True)):
        r = await _anotar(app, escenario, sesion, telefono=f"11 5555-02{n:02d}")
        assert r.status_code == 201, r.text
        if not mismo_aviso or n == 0:
            tokens.append(await _aviso(db, escenario, r.json()["id"]))
    return apps, sesiones, tokens


async def test_pedidos_distintos_sobre_el_mismo_horario_a_la_vez_gana_exactamente_uno(
    conectar_como, escenario, db_superuser
):
    apps, sesiones, tokens = await _rivales(conectar_como, db_superuser, escenario, mismo_aviso=False)
    respuestas = await _juntos(
        *[
            _tomar(app, escenario, s, t, ip=_ip(n))
            for n, (app, s, t) in enumerate(zip(apps, sesiones, tokens, strict=True))
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [201] + [409] * (PERSONAS - 1), [r.text for r in respuestas]
    for r in respuestas:
        if r.status_code == 409:
            assert r.json()["detail"]["codigo"] == "horario_ocupado" and r.json()["detail"]["alternativas"]
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.lista_espera where tenant_id = $1 and estado = 'cumplido'", escenario["a"]
        )
        == 1
    )
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.avisos_hueco where tenant_id = $1 and usado_at is not null", escenario["a"]
        )
        == 1
    )


async def test_el_mismo_enlace_tomado_a_la_vez_crea_un_solo_turno(conectar_como, escenario, db_superuser):
    apps = await _apps_concurrentes(conectar_como, PERSONAS)
    sesion = await _sesion(apps[0], escenario)
    pedido = (await _anotar(apps[0], escenario, sesion)).json()
    token = await _aviso(db_superuser, escenario, pedido["id"])
    respuestas = await _juntos(*[_tomar(app, escenario, sesion, token, ip=_ip(n)) for n, app in enumerate(apps)])
    assert sorted(r.status_code for r in respuestas) == [201] + [409] * (PERSONAS - 1), [r.text for r in respuestas]
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


@pytest.fixture
async def clave_de_canal(db_superuser):
    """La clave de Vault que necesita anonimizar; la crea si falta y la saca al terminar."""
    creada = None
    if await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_CANAL) is None:
        creada = await db_superuser.fetchval("select vault.create_secret($1, $2)", "clave-de-prueba", CLAVE_CANAL)
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


async def _esperar_bloqueo(db, pid):
    for _ in range(200):
        if await db.fetchval("select wait_event_type from pg_stat_activity where pid = $1", pid) == "Lock":
            return
        await asyncio.sleep(0.05)
    pytest.fail("tomar el hueco no llegó a esperar por la ficha")


@pytest.mark.parametrize("operacion", ["anonimizar", "unir_como_principal", "unir_como_absorbida"])
async def test_tomar_un_hueco_mientras_el_panel_anonimiza_o_une_la_ficha_no_se_traba(
    conectar_como, escenario, db_superuser, clave_de_canal, operacion
):
    """El panel ya tiene bloqueadas las fichas (su primer paso) cuando llega la confirmación. Si esta tomara el aviso
    antes que la ficha, al crear el turno las dos se esperarían entre sí (40P01)."""
    conn_web = await conectar_como("web_reservas")
    app = _res.crear_app(
        _res.config_prueba(),
        pool=_res._PoolDeUnaConexion(conn_web),
        configurar_observabilidad=False,
        turnstile=_res.TurnstileFalso([]),
        cliente_email=_res.EmailFalso([]),
    )
    sesion = await _sesion(app, escenario)
    pedido = (await _anotar(app, escenario, sesion)).json()
    token = await _aviso(db_superuser, escenario, pedido["id"])
    ficha = (await _ficha(db_superuser, escenario["a"]))["id"]
    otra = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, name) values ($1, 'Otra') returning id", escenario["a"]
    )
    sql, args = {
        "anonimizar": ("select public.anonymize_end_customer($1)", (ficha,)),
        "unir_como_principal": ("select public.unir_end_customers($1, $2)", (ficha, otra)),
        "unir_como_absorbida": ("select public.unir_end_customers($1, $2)", (otra, ficha)),
    }[operacion]

    panel = await conectar_como("dashboard_service")
    tx = panel.transaction()
    await tx.start()
    await panel.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
    await panel.execute("select set_config('app.current_actor_id', $1, true)", str(uuid.uuid4()))
    await panel.execute(
        "select id from public.end_customers where tenant_id = $1 and id = any($2::uuid[]) order by id for update",
        escenario["a"],
        [ficha, otra],
    )
    toma = asyncio.create_task(_tomar(app, escenario, sesion, token))
    try:
        await _esperar_bloqueo(db_superuser, conn_web.get_server_pid())
        await asyncio.wait_for(panel.execute(sql, *args), timeout=30)
        await tx.commit()
        r = await asyncio.wait_for(toma, timeout=30)
    finally:
        if not toma.done():
            toma.cancel()
    if operacion == "unir_como_principal":
        assert r.status_code == 201, r.text
    else:  # la sesión era de la ficha anonimizada
        assert r.status_code == 401, r.text
        assert await _contar(db_superuser, "bookings", escenario["a"]) == 0
