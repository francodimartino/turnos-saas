"""`/mensajes` contra Postgres real: cada filtro de sus consultas y las rutas con el rol `dashboard_service`.

Las consultas se corren como superusuario de test (sin RLS), así cada condición tiene que alcanzar sola; las rutas, con
el rol del panel. El escenario (negocios A y B con su staff) es el de los tests de clientes. Datos ficticios.
"""

import asyncio
import json
import uuid
from datetime import datetime, time, timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_dominio.enlace_turno import buscar_enlace_vigente  # noqa: E402
from turnos_dominio.lista_espera import huella_de_clave_de_enlace  # noqa: E402
from turnos_negocio import ZONA_HORARIA  # noqa: E402

from dashboard_backend import mensajes  # noqa: E402
from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes  # noqa: E402
from dashboard_backend.tests.soporte_turnos import app_con_pool  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import (  # noqa: E402, F401
    _h,
    _PoolDeUnaConexion,
    dashboard,
    escenario,  # noqa: F811
)
from dashboard_backend.tests.test_consultas_del_panel_integracion import base  # noqa: E402, F401
from dashboard_backend.tests.test_turnos_integracion import _PoolDeVarias  # noqa: E402

TELEFONO = "+5491155500188"
NOTA = "No mandar nunca: alergia"


def _a(dia, hora, minuto=0):
    return datetime.combine(dia, time(hora, minuto), tzinfo=ZONA_HORARIA)


# --- cada condición de las consultas --------------------------------------------------------------------------------


async def _turno_crudo(db, tenant, ficha, servicio, profesional, inicio, codigo):
    identificador = uuid.uuid4()
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await db.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, codigo) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed', $8)",
            identificador,
            tenant,
            ficha,
            servicio,
            profesional,
            inicio,
            inicio + timedelta(minutes=30),
            codigo,
        )
    return identificador


async def test_el_negocio_y_el_turno_del_mensaje_son_los_de_la_sesion(db_superuser, escenario, base):  # noqa: F811
    a, b, dia, i = escenario["a"], escenario["b"], base.dia, base.id

    assert [f["name"] for f in await db_superuser.fetch(mensajes.SQL_NEGOCIO, a)] == ["A"]
    (turno,) = await db_superuser.fetch(mensajes.SQL_TURNO, a, i("confirmado"))
    assert (turno["end_customer_id"], turno["service_name"], turno["professional_name"], turno["inicio"]) == (
        i("f1"),
        "corto",
        "ana",
        _a(dia, 10),
    )
    assert await db_superuser.fetch(mensajes.SQL_TURNO, b, i("confirmado")) == []
    cruzados = (
        (b, i("corto"), i("ana")),  # turno de B sobre servicio y profesional de A
        (a, i("servicio_de_b"), i("ana")),
        (a, i("corto"), i("de_b")),
    )
    for n, (tenant, servicio, profesional) in enumerate(cruzados):
        cruzado = await _turno_crudo(
            db_superuser, tenant, i("f1"), servicio, profesional, _a(dia, 1 + n), f"ZZZ{n + 2}"
        )
        assert await db_superuser.fetch(mensajes.SQL_TURNO, a, cruzado) == [], n


async def test_las_fichas_del_mensaje_son_las_del_negocio(db_superuser, escenario, base):  # noqa: F811
    a, b, i = escenario["a"], escenario["b"], base.id

    assert [f["id"] for f in await db_superuser.fetch(mensajes.SQL_BLOQUEAR_FICHA, a, i("f1"))] == [i("f1")]
    assert await db_superuser.fetch(mensajes.SQL_BLOQUEAR_FICHA, b, i("f1")) == []
    filas = await db_superuser.fetch(mensajes.SQL_BLOQUEAR_FICHAS, a, [i("f2"), i("f1"), i("ficha_de_b")])
    assert [f["id"] for f in filas] == sorted([i("f1"), i("f2")])


async def test_el_servicio_de_cada_pedido_es_del_negocio(db_superuser, escenario, base):  # noqa: F811
    a, i = escenario["a"], base.id
    pedidos = [i(n) for n in ("vale", "vale_largo", "servicio_ajeno", "de_otro_negocio")]

    filas = await db_superuser.fetch(mensajes.SQL_SERVICIOS_DE_PEDIDOS, a, pedidos)

    assert sorted((f["id"], f["service_name"]) for f in filas) == sorted(
        [(i("vale"), "corto"), (i("vale_largo"), "largo")]
    )


async def test_la_ficha_de_un_aviso_es_del_negocio(db_superuser, escenario, base):  # noqa: F811
    a, b, i = escenario["a"], escenario["b"], base.id
    avisos = {
        "propio": (a, "vale"),
        "otro_propio": (a, "vale_largo"),
        "con_pedido_ajeno": (a, "de_otro_negocio"),
        "ajeno_con_pedido_propio": (b, "vale"),
    }
    ids = {n: uuid.uuid4() for n in avisos}
    async with db_superuser.transaction():
        await db_superuser.execute("set local session_replication_role = replica")
        for n, (nombre, (tenant, pedido)) in enumerate(avisos.items()):
            await db_superuser.execute(
                "insert into public.avisos_hueco (id, tenant_id, lista_espera_id, professional_id, time_range, "
                "token_hash, vence_at) values ($1, $2, $3, $4, tstzrange($5, $6), $7, $5)",
                ids[nombre],
                tenant,
                i(pedido),
                i("ana"),
                _a(base.dia, 9 + n),
                _a(base.dia, 9 + n, 30),
                huella_de_clave_de_enlace(str(ids[nombre])),
            )

    filas = await db_superuser.fetch(mensajes.SQL_FICHA_DEL_AVISO, a, ids["propio"])
    assert [f["end_customer_id"] for f in filas] == [i("f1")]
    for nombre in ("con_pedido_ajeno", "ajeno_con_pedido_propio"):
        assert await db_superuser.fetch(mensajes.SQL_FICHA_DEL_AVISO, a, ids[nombre]) == [], nombre


# --- las rutas con el rol del panel ---------------------------------------------------------------------------------


@pytest.fixture
async def negocio(db_superuser, escenario):  # noqa: F811
    """En A: un profesional de 9 a 18, un turno confirmado a las 15 y una persona en lista de espera a la mañana."""
    dia = datetime.now(ZONA_HORARIA).date() + timedelta(days=10)
    tenant = escenario["a"]
    ids = {n: uuid.uuid4() for n in ("profesional", "servicio", "ficha", "turno", "pedido")}
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Ana')", ids["profesional"], tenant
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        ids["servicio"],
        tenant,
    )
    await db_superuser.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id) values ($1, $2, $3)",
        tenant,
        ids["profesional"],
        ids["servicio"],
    )
    await db_superuser.execute(
        "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
        "values ($1, $2, $3, '09:00', '18:00')",
        tenant,
        ids["profesional"],
        (dia.weekday() + 1) % 7,
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id, name, phone, notas) values ($1, $2, 'Persona Uno', $3, $4)",
        ids["ficha"],
        tenant,
        TELEFONO,
        NOTA,
    )
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed')",
        ids["turno"],
        tenant,
        ids["ficha"],
        ids["servicio"],
        ids["profesional"],
        _a(dia, 15),
        _a(dia, 15, 30),
    )
    await db_superuser.execute(
        "insert into public.lista_espera (id, end_customer_id, service_id, dia, franja) "
        "values ($1, $2, $3, $4, 'manana')",
        ids["pedido"],
        ids["ficha"],
        ids["servicio"],
        dia,
    )
    try:
        yield {**ids, "dia": dia, "tenant": tenant}
    finally:
        for tabla in (
            "envios_manuales",
            "claves_idempotencia_panel",
            "enlaces_turno",
            "lista_espera",
            "availability_rules",
            "professional_services",
        ):
            await db_superuser.execute(f"delete from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


@pytest.fixture
def app(dashboard):  # noqa: F811
    return app_clientes(pool=_PoolDeUnaConexion(dashboard))[0]


def _hueco(negocio):
    return {
        "professional_id": str(negocio["profesional"]),
        "start_at": _a(negocio["dia"], 9).isoformat(),
        "end_at": _a(negocio["dia"], 12).isoformat(),
    }


async def _post(app, escenario, ruta, cuerpo, quien="owner", tenant="a", clave=None):  # noqa: F811
    headers = _h(escenario, quien, tenant)
    if clave is not None:
        headers["Idempotency-Key"] = clave
    return await http(app).post(ruta, json=cuerpo, headers=headers)


async def _contar(db, tabla, tenant):
    return await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


async def test_los_borradores_de_un_turno_emiten_enlaces_que_sirven_y_no_marcan_envio(
    app,
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    cuerpo = {"booking_id": str(negocio["turno"])}
    respuestas = [
        await _post(app, escenario, f"/mensajes/borradores/{tipo}", cuerpo, quien="viejo")
        for tipo in ("recordatorio", "cambio")
    ]

    for r in respuestas:
        assert r.status_code == 200, r.text
        assert r.json()["customer_phone"] == TELEFONO and NOTA not in r.text
        token = r.json()["enlace"].split("#")[1]
        # los dos siguen sirviendo: el segundo no revocó al primero
        vigente = await buscar_enlace_vigente(
            db_superuser, tenant_id=negocio["tenant"], token=token, ahora=datetime.now(ZONA_HORARIA)
        )
        assert vigente.booking_id == negocio["turno"]
    assert await _contar(db_superuser, "enlaces_turno", negocio["tenant"]) == 2
    assert await _contar(db_superuser, "envios_manuales", negocio["tenant"]) == 0
    metadatos = await db_superuser.fetch(
        "select metadata from public.audit_log where tenant_id = $1 and action = 'manual_message_drafted'",
        negocio["tenant"],
    )
    assert [json.loads(f["metadata"])["tipo"] for f in metadatos].count("recordatorio") == 1
    assert len(metadatos) == 2 and not any(TELEFONO in f["metadata"] or "Persona" in f["metadata"] for f in metadatos)


async def test_ofrecer_un_hueco_crea_el_aviso_y_uno_ocupado_es_409(app, db_superuser, escenario, negocio):  # noqa: F811
    r = await _post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio))

    assert r.status_code == 200, r.text
    (borrador,) = r.json()["borradores"]
    aviso = await db_superuser.fetchrow(
        "select id, lista_espera_id, professional_id, lower(time_range) as inicio, upper(time_range) as fin, "
        "token_hash, vence_at, revocado_at, usado_at from public.avisos_hueco where tenant_id = $1",
        negocio["tenant"],
    )
    assert str(aviso["id"]) == borrador["aviso_hueco_id"]
    assert (aviso["lista_espera_id"], aviso["professional_id"]) == (negocio["pedido"], negocio["profesional"])
    dia = negocio["dia"]
    assert (aviso["inicio"], aviso["fin"], aviso["vence_at"]) == (_a(dia, 9), _a(dia, 9, 30), _a(dia, 9))
    assert aviso["token_hash"] == huella_de_clave_de_enlace(borrador["enlace"].split("#")[1])
    assert (aviso["revocado_at"], aviso["usado_at"]) == (None, None)
    assert await _contar(db_superuser, "envios_manuales", negocio["tenant"]) == 0

    await db_superuser.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, $2, tstzrange($3, $4))",
        negocio["tenant"],
        negocio["profesional"],
        _a(dia, 11),
        _a(dia, 12),
    )
    try:
        ocupado = await _post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio))
    finally:
        await db_superuser.execute("delete from public.availability_blocks where tenant_id = $1", negocio["tenant"])
    assert (ocupado.status_code, ocupado.json()["detail"]["codigo"]) == (409, "hueco_ocupado")
    assert await _contar(db_superuser, "avisos_hueco", negocio["tenant"]) == 1


async def test_confirmar_cada_tipo_registra_un_envio_una_sola_vez(app, db_superuser, escenario, negocio):  # noqa: F811
    hueco = await _post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio))
    aviso = hueco.json()["borradores"][0]["aviso_hueco_id"]
    cuerpos = [
        {"tipo": "recordatorio", "booking_id": str(negocio["turno"])},
        {"tipo": "cambio", "booking_id": str(negocio["turno"])},
        {"tipo": "aviso_hueco", "aviso_hueco_id": aviso},
        {"tipo": "recuperacion", "end_customer_id": str(negocio["ficha"])},
    ]

    for cuerpo in cuerpos:
        clave = str(uuid.uuid4())
        primero = await _post(app, escenario, "/mensajes/envios", cuerpo, quien="viejo", clave=clave)
        repetido = await _post(app, escenario, "/mensajes/envios", cuerpo, quien="viejo", clave=clave)
        assert (primero.status_code, repetido.status_code) == (201, 201), primero.text
        assert repetido.json() == primero.json() and repetido.headers["Idempotent-Replayed"] == "true"
        assert primero.json()["end_customer_id"] == str(negocio["ficha"])

    filas = await db_superuser.fetch(
        "select e.tipo, e.end_customer_id, tu.auth_user_id from public.envios_manuales e "
        "join public.tenant_users tu on tu.id = e.confirmado_por where e.tenant_id = $1",
        negocio["tenant"],
    )
    assert sorted(f["tipo"] for f in filas) == ["aviso_hueco", "cambio", "recordatorio", "recuperacion"]
    assert {(f["end_customer_id"], f["auth_user_id"]) for f in filas} == {(negocio["ficha"], escenario["viejo"])}
    turno = await http(app).get(f"/turnos/{negocio['turno']}", headers=_h(escenario, "lectura", escribe=False))
    assert turno.json()["recordatorio_enviado"] is True


async def test_otro_negocio_no_alcanza_nada_y_sin_permiso_es_403(app, db_superuser, escenario, negocio):  # noqa: F811
    hueco = await _post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio))
    aviso = hueco.json()["borradores"][0]["aviso_hueco_id"]
    turno, ficha = {"booking_id": str(negocio["turno"])}, {"end_customer_id": str(negocio["ficha"])}
    pedidos = [
        ("/mensajes/borradores/recordatorio", turno),
        ("/mensajes/borradores/cambio", turno),
        ("/mensajes/borradores/recuperacion", ficha),
        ("/mensajes/borradores/hueco", _hueco(negocio)),
        ("/mensajes/envios", {"tipo": "recordatorio", **turno}),
        ("/mensajes/envios", {"tipo": "aviso_hueco", "aviso_hueco_id": aviso}),
        ("/mensajes/envios", {"tipo": "recuperacion", **ficha}),
    ]

    for ruta, cuerpo in pedidos:
        ajeno = await _post(app, escenario, ruta, cuerpo, quien="b_owner", tenant="b", clave=str(uuid.uuid4()))
        assert ajeno.status_code == 404, (ruta, ajeno.text)
        assert TELEFONO not in ajeno.text and "Persona" not in ajeno.text
        sin_permiso = await _post(app, escenario, ruta, cuerpo, quien="lectura", clave=str(uuid.uuid4()))
        assert sin_permiso.status_code == 403, ruta

    assert await _contar(db_superuser, "envios_manuales", negocio["tenant"]) == 0
    assert await _contar(db_superuser, "envios_manuales", escenario["b"]) == 0
    assert await _contar(db_superuser, "enlaces_turno", negocio["tenant"]) == 0
    assert await _contar(db_superuser, "avisos_hueco", negocio["tenant"]) == 1


async def test_dos_confirmaciones_simultaneas_con_la_misma_clave_dejan_un_envio(
    conectar_como,
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)
    cuerpo = {"tipo": "recordatorio", "booking_id": str(negocio["turno"])}

    for ronda in range(5):
        clave = str(uuid.uuid4())
        respuestas = await asyncio.gather(
            *(_post(app, escenario, "/mensajes/envios", cuerpo, clave=clave) for _ in range(2))
        )
        estados = sorted(r.status_code for r in respuestas)
        assert estados in ([201, 201], [201, 409]), (ronda, [r.text for r in respuestas])
        if estados == [201, 201]:
            assert respuestas[0].json() == respuestas[1].json()
        assert await _contar(db_superuser, "envios_manuales", negocio["tenant"]) == ronda + 1


async def test_un_borrador_espera_a_la_anonimizacion_en_curso_y_no_entrega_el_telefono(
    app,
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    transaccion = db_superuser.transaction()
    await transaccion.start()
    await db_superuser.execute("update public.end_customers set deleted_at = now() where id = $1", negocio["ficha"])
    pedido = asyncio.create_task(
        _post(app, escenario, "/mensajes/borradores/recuperacion", {"end_customer_id": str(negocio["ficha"])})
    )

    async def esperando_o_terminado():
        # `pg_locks` es en vivo aunque esta conexión tenga una transacción abierta.
        consulta = (
            "select exists(select 1 from pg_locks where not granted and pg_backend_pid() = any(pg_blocking_pids(pid)))"
        )
        while not pedido.done() and not await db_superuser.fetchval(consulta):  # noqa: ASYNC110 - avisa la base
            await asyncio.sleep(0.02)

    await asyncio.wait_for(esperando_o_terminado(), 60)  # el corte largo solo evita que quede colgada
    esperando = not pedido.done()
    await transaccion.commit()
    r = await pedido

    assert esperando
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "ficha_anonimizada")
    assert TELEFONO not in r.text


async def _otra_persona_en_espera(db, negocio):
    ficha = uuid.uuid4()
    await db.execute(
        "insert into public.end_customers (id, tenant_id, name, phone) values ($1, $2, 'Persona Dos', $3)",
        ficha,
        negocio["tenant"],
        "+5491155500199",
    )
    await db.execute(
        "insert into public.lista_espera (id, end_customer_id, service_id, dia, franja) "
        "values ($1, $2, $3, $4, 'manana')",
        uuid.uuid4(),
        ficha,
        negocio["servicio"],
        negocio["dia"],
    )


async def test_un_hueco_que_no_entra_en_el_cupo_no_emite_enlaces_ni_lo_consume(
    app,
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    await _otra_persona_en_espera(db_superuser, negocio)
    app.state.tope_mensajes = mensajes.TopeMensajes(borradores=1)

    r = await _post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio))

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_mensajes"), r.text
    assert await _contar(db_superuser, "avisos_hueco", negocio["tenant"]) == 0
    # El cupo sigue entero: si el pedido rechazado lo hubiera gastado, este también sería 429.
    cuerpo = {"end_customer_id": str(negocio["ficha"])}
    otro = await _post(app, escenario, "/mensajes/borradores/recuperacion", cuerpo)
    assert otro.status_code == 200, otro.text


async def test_dos_huecos_simultaneos_no_se_reparten_el_cupo(
    conectar_como,
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    await _otra_persona_en_espera(db_superuser, negocio)
    pool = _PoolDeVarias([await conectar_como("dashboard_service"), await conectar_como("dashboard_service")])
    app, _, _ = app_con_pool(pool)

    for ronda in range(5):
        # Alcanza para un hueco de dos personas y sobra uno: entra uno entero y el otro no toma nada.
        app.state.tope_mensajes = mensajes.TopeMensajes(borradores=3)
        respuestas = await asyncio.gather(
            *(_post(app, escenario, "/mensajes/borradores/hueco", _hueco(negocio)) for _ in range(2))
        )

        assert sorted(r.status_code for r in respuestas) == [200, 429], (ronda, [r.text for r in respuestas])
        assert await _contar(db_superuser, "avisos_hueco", negocio["tenant"]) == 2 * (ronda + 1)
        cuerpo = {"end_customer_id": str(negocio["ficha"])}
        sobrante = await _post(app, escenario, "/mensajes/borradores/recuperacion", cuerpo)
        assert sobrante.status_code == 200, (ronda, sobrante.text)
