"""El enlace privado de un turno contra Postgres real: lo emite `dashboard_service` y lo usa la web con el rol
`web_reservas`. Grants y disparadores reales, respuestas iguales ante un enlace que no sirve, confirmar, cancelar y
mover a la vez, y el orden de bloqueo (ficha, turno, enlace) contra anonimizar y unir."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from turnos_dominio.enlace_turno import emitir_enlace, revocar_enlaces  # noqa: E402
from web_backend import enlace_turno  # noqa: E402
from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import CLAVE_HMAC, http  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _hora  # noqa: E402
from web_backend.tests.test_integracion_acceso import _encabezados  # noqa: E402
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA  # noqa: E402

UTC = timezone.utc  # noqa: UP017
IP = "203.0.113.10"
TELEFONO = "+5491155550123"
EMAIL = "ana.perez@ejemplo.test"
ACCIONES = ("confirmar", "cancelar", "mover")


def _ip(n: int) -> str:
    return f"198.51.100.{n + 1}"


@pytest.fixture
async def escenario(db_superuser):
    """El de las reservas, con una ficha y un turno suyo para el próximo lunes; antes de su limpieza borra lo propio."""
    generador = _res.escenario.__wrapped__(db_superuser)
    datos = await anext(generador)
    try:
        for nombre in ("ficha", "otra_ficha"):
            datos[nombre] = await db_superuser.fetchval(
                "insert into public.end_customers (tenant_id, name, phone, email) values ($1, $2, $3, $4) returning id",
                datos["a"],
                "Ana Pérez",
                TELEFONO if nombre == "ficha" else None,
                EMAIL if nombre == "ficha" else None,
            )
        datos["inicio"] = _hora(_res._proximo_lunes(), "10:00")
        datos["turno"] = await db_superuser.fetchval(
            "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
            "values ($1, $2, $3, $4, tstzrange($5::timestamptz, $5::timestamptz + interval '30 minutes'), "
            "'confirmed') returning id",
            datos["a"],
            datos["ficha"],
            datos["servicio_a"],
            datos["profesional_a"],
            datos["inicio"],
        )
        yield datos
    finally:
        negocios = [datos["a"], datos["b"]]
        for tabla in ("confirmaciones_turno", "enlaces_turno", "fallos_codigo_web"):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", negocios)  # noqa: S608
        await anext(generador, None)


@asynccontextmanager
async def _en_negocio(conn, tenant):
    async with conn.transaction():
        await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
        await conn.execute("select set_config('app.current_actor_id', $1, true)", str(uuid.uuid4()))
        yield conn


@pytest.fixture
async def panel(conectar_como):
    return await conectar_como("dashboard_service")


async def _emitir(panel, escenario) -> str:
    async with _en_negocio(panel, escenario["a"]):
        return await emitir_enlace(panel, tenant_id=escenario["a"], booking_id=escenario["turno"])


@pytest.fixture
async def servicio(conectar_como, escenario):
    return await _res._app(conectar_como)


async def _pedir(app, escenario, token, accion="", *, slug=None, ip=IP, hhmm="11:00"):
    cuerpo = {"token": token}
    if accion == "mover":
        cuerpo["inicio"] = _hora(_res._proximo_lunes(), hhmm).isoformat()
    if accion == "horarios":
        cuerpo |= {"desde": _res._proximo_lunes(), "hasta": _res._proximo_lunes()}
    ruta = f"/negocios/{slug or escenario['slug_a']}/enlace-turno" + (f"/{accion}" if accion else "")
    return await http(app).post(ruta, json=cuerpo, headers=_encabezados(ip))


async def _foto(db, escenario) -> dict:
    """Todo lo que usar un enlace podría tocar."""
    tablas = (
        "enlaces_turno",
        "confirmaciones_turno",
        "bookings",
        "end_customers",
        "audit_log",
        "notification_outbox",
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


async def _auditadas(db, escenario) -> list[tuple[str, str]]:
    filas = await db.fetch(
        "select action, actor_type, actor_id, metadata->>'canal' as canal from public.audit_log "
        "where tenant_id = $1 and (metadata->>'canal') = 'enlace' order by chain_seq",
        escenario["a"],
    )
    assert all((f["actor_type"], f["actor_id"]) == ("web", escenario["ficha"]) for f in filas)
    return [f["action"] for f in filas]


async def _contar(db, tabla, escenario) -> int:
    return await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", escenario["a"])  # noqa: S608


async def test_ver_confirmar_mover_y_cancelar_con_los_roles_reales(servicio, escenario, panel, db_superuser):
    await db_superuser.execute(
        'update public.tenants set settings = settings || \'{"local_contacto": "WhatsApp 5555"}\'::jsonb where id = $1',
        escenario["a"],
    )
    token = await _emitir(panel, escenario)
    codigo = await db_superuser.fetchval("select codigo from public.bookings where id = $1", escenario["turno"])

    antes = await _foto(db_superuser, escenario)
    visto = await _pedir(servicio, escenario, token)
    assert visto.status_code == 200, visto.text
    assert (visto.json()["codigo"], visto.json()["confirmado"], visto.json()["contacto"]) == (codigo, False, None)
    assert TELEFONO not in visto.text and EMAIL not in visto.text and "Ana Pérez" not in visto.text
    horarios = await _pedir(servicio, escenario, token, "horarios")
    assert horarios.status_code == 200 and horarios.json()["huecos"], horarios.text
    assert await _foto(db_superuser, escenario) == antes

    for _ in range(2):
        r = await _pedir(servicio, escenario, token, "confirmar")
        assert r.status_code == 200 and r.json()["confirmado"] is True, r.text
    assert await _contar(db_superuser, "confirmaciones_turno", escenario) == 1
    assert await _auditadas(db_superuser, escenario) == ["web_turno_confirmado_por_enlace"]

    movido = await _pedir(servicio, escenario, token, "mover")
    assert movido.status_code == 200, movido.text
    assert (movido.json()["id"], movido.json()["codigo"]) == (str(escenario["turno"]), codigo)
    assert await _contar(db_superuser, "bookings", escenario) == 1
    # la base borra la confirmación al mover y el enlace sigue al turno
    assert await _contar(db_superuser, "confirmaciones_turno", escenario) == 0
    vence = await db_superuser.fetchval(
        "select vence_at from public.enlaces_turno where booking_id = $1", escenario["turno"]
    )
    assert vence == _hora(_res._proximo_lunes(), "11:00")

    cancelado = await _pedir(servicio, escenario, token, "cancelar")
    assert cancelado.status_code == 200, cancelado.text
    assert (cancelado.json()["estado"], cancelado.json()["codigo"]) == ("cancelled", codigo)
    assert (await _pedir(servicio, escenario, token)).status_code == 404
    assert await _auditadas(db_superuser, escenario) == [
        "web_turno_confirmado_por_enlace",
        "booking_moved_by_customer",
        "booking_cancelled_by_customer",
    ]


async def test_fuera_de_plazo_responde_las_horas_y_el_contacto(servicio, escenario, panel, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = settings || "
        '\'{"cancelacion_plazo_horas": 720, "local_contacto": "WhatsApp 5555"}\'::jsonb where id = $1',
        escenario["a"],
    )
    token = await _emitir(panel, escenario)
    for accion in ("cancelar", "mover", "horarios"):
        r = await _pedir(servicio, escenario, token, accion)
        assert r.status_code == 409, f"{accion}: {r.text}"
        detalle = r.json()["detail"]
        assert (detalle["codigo"], detalle["horas_plazo"], detalle["contacto"]) == (
            "fuera_de_plazo",
            720,
            "WhatsApp 5555",
        )
    assert await db_superuser.fetchval("select status from public.bookings where id = $1", escenario["turno"]) == (
        "confirmed"
    )


async def test_inexistente_revocado_y_de_otro_negocio_responden_igual_con_tope(
    servicio, escenario, panel, db_superuser
):
    token = await _emitir(panel, escenario)
    inexistente = await _pedir(servicio, escenario, "A" * 43)
    ajeno = await _pedir(servicio, escenario, token, slug=escenario["slug_b"])
    async with _en_negocio(panel, escenario["a"]):
        assert await revocar_enlaces(panel, tenant_id=escenario["a"], booking_id=escenario["turno"]) == 1
    revocado = await _pedir(servicio, escenario, token)
    assert [r.status_code for r in (inexistente, ajeno, revocado)] == [404, 404, 404]
    assert inexistente.json() == ajeno.json() == revocado.json()

    nuevo = await _emitir(panel, escenario)
    for n in range(MAX_FALLOS_ENLACE_IP_HORA):
        assert (await _pedir(servicio, escenario, "B" * 43, ACCIONES[n % 3], ip=_ip(1))).status_code == 404
    # El tope es de los fallos: desde esa IP el enlace que sirve sigue andando y el siguiente inventado ya no.
    assert (await _pedir(servicio, escenario, nuevo, ip=_ip(1))).status_code == 200
    assert (await _pedir(servicio, escenario, "B" * 43, ip=_ip(1))).status_code == 429
    assert (await _pedir(servicio, escenario, nuevo, ip=_ip(2))).status_code == 200


async def test_confirmar_muchas_veces_a_la_vez_registra_una_sola(conectar_como, escenario, panel, db_superuser):
    token = await _emitir(panel, escenario)
    apps = await _res._apps_concurrentes(conectar_como, 8)
    respuestas = await asyncio.wait_for(
        asyncio.gather(*[_pedir(app, escenario, token, "confirmar", ip=_ip(n)) for n, app in enumerate(apps)]), 60
    )
    assert [r.status_code for r in respuestas] == [200] * 8, [r.text for r in respuestas]
    assert await _contar(db_superuser, "confirmaciones_turno", escenario) == 1
    assert await _auditadas(db_superuser, escenario) == ["web_turno_confirmado_por_enlace"]


@pytest.mark.parametrize("ronda", range(3))
async def test_confirmar_mover_y_cancelar_a_la_vez_no_fallan_y_queda_un_solo_turno(
    conectar_como, escenario, panel, db_superuser, ronda
):
    token = await _emitir(panel, escenario)
    apps = await _res._apps_concurrentes(conectar_como, 6)
    respuestas = await asyncio.wait_for(
        asyncio.gather(
            *[_pedir(app, escenario, token, ACCIONES[(n + ronda) % 3], ip=_ip(n)) for n, app in enumerate(apps)]
        ),
        60,
    )
    # 422: el segundo en pedir el mismo horario ya lo tiene
    assert {r.status_code for r in respuestas} <= {200, 404, 409, 422}, [r.text for r in respuestas]
    assert await _contar(db_superuser, "bookings", escenario) == 1
    assert await db_superuser.fetchval("select status from public.bookings where id = $1", escenario["turno"]) == (
        "cancelled"
    )
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.enlaces_turno where booking_id = $1 and revocado_at is null",
            escenario["turno"],
        )
        == 0
    )


async def _esperar_bloqueo(db, pid):
    for _ in range(100):
        if await db.fetchval("select wait_event_type from pg_stat_activity where pid = $1", pid) == "Lock":
            return
        await asyncio.sleep(0.1)
    pytest.fail("la segunda operación no llegó a esperar")


def _del_panel(cual, escenario) -> tuple[str, tuple]:
    if cual == "anonimizar":
        return "select public.anonymize_end_customer($1)", (escenario["ficha"],)
    return "select public.unir_end_customers($1, $2)", (escenario["otra_ficha"], escenario["ficha"])


@pytest.mark.parametrize("del_panel", ["anonimizar", "unir"])
@pytest.mark.parametrize("accion", ACCIONES)
async def test_usar_el_enlace_mientras_se_anonimiza_o_une_espera_y_ya_no_sirve(
    conectar_como, escenario, panel, db_superuser, accion, del_panel
):
    token = await _emitir(panel, escenario)
    web = await conectar_como("web_reservas")
    pid = await web.fetchval("select pg_backend_pid()")
    app = _res.crear_app(
        _res.config_prueba(),
        pool=_res._PoolDeUnaConexion(web),
        configurar_observabilidad=False,
        turnstile=_res.TurnstileFalso([]),
        cliente_email=_res.EmailFalso([]),
    )
    sql, args = _del_panel(del_panel, escenario)
    async with _en_negocio(panel, escenario["a"]):
        await panel.execute(sql, *args)
        pedido = asyncio.create_task(_pedir(app, escenario, token, accion))
        await _esperar_bloqueo(db_superuser, pid)
    r = await asyncio.wait_for(pedido, 30)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "enlace_no_disponible"), r.text
    assert await _contar(db_superuser, "confirmaciones_turno", escenario) == 0
    assert await _auditadas(db_superuser, escenario) == []


@pytest.mark.parametrize("del_panel", ["anonimizar", "unir"])
@pytest.mark.parametrize("accion", ACCIONES)
async def test_anonimizar_o_unir_mientras_se_usa_el_enlace_espera_sin_interbloqueo(
    conectar_como, escenario, panel, db_superuser, accion, del_panel
):
    token = await _emitir(panel, escenario)
    web = await conectar_como("web_reservas")
    pid = await panel.fetchval("select pg_backend_pid()")
    ahora = datetime.now(UTC)
    sql, args = _del_panel(del_panel, escenario)

    async def del_otro_lado():
        async with _en_negocio(panel, escenario["a"]):
            await panel.execute(sql, *args)

    async with web.transaction():
        await web.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
        enlace = await enlace_turno.tomar(
            web, tenant_id=escenario["a"], token=token, ip=IP, clave=CLAVE_HMAC, ahora=ahora
        )
        assert enlace is not None
        comunes = {"tenant_id": escenario["a"], "enlace": enlace, "ahora": ahora}
        if accion == "mover":
            await enlace_turno.mover(web, nuevo_inicio=_hora(_res._proximo_lunes(), "11:00"), **comunes)
        else:
            await getattr(enlace_turno, accion)(web, **comunes)
        otra = asyncio.create_task(del_otro_lado())
        await _esperar_bloqueo(db_superuser, pid)
    await asyncio.wait_for(otra, 30)  # un interbloqueo (40P01) saldría acá
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.enlaces_turno where booking_id = $1 and revocado_at is null",
            escenario["turno"],
        )
        == 0
    )


async def test_el_enlace_que_mando_alguien_dado_de_baja_del_equipo_sigue_sirviendo_y_se_anula_como_los_demas(
    servicio, escenario, panel, db_superuser
):
    """El enlace es del cliente y del turno: la baja de quien lo mandó no lo toca (ARCHITECTURE.md §2.12)."""
    cuenta = uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", cuenta, f"{cuenta.hex[:12]}@prueba.invalid"
    )
    try:
        persona = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, false, now()) returning id",
            escenario["a"],
            cuenta,
        )
        async with _en_negocio(panel, escenario["a"]):
            await panel.execute("select set_config('app.current_actor_id', $1, true)", str(cuenta))
            token = await emitir_enlace(panel, tenant_id=escenario["a"], booking_id=escenario["turno"])
        await db_superuser.execute("update public.tenant_users set is_active = false where id = $1", persona)

        assert (await _pedir(servicio, escenario, token)).status_code == 200

        async with _en_negocio(panel, escenario["a"]):
            assert await revocar_enlaces(panel, tenant_id=escenario["a"], booking_id=escenario["turno"]) == 1
        assert (await _pedir(servicio, escenario, token)).status_code == 404
    finally:
        await _borrar(db_superuser, "delete from public.tenant_users where auth_user_id = $1", cuenta)
        await _borrar(db_superuser, "delete from auth.users where id = $1", cuenta)
