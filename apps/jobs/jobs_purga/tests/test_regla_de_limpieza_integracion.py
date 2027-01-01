"""`calendar_scrub_debe_limpiarse` contra Postgres real: decide con el turno como está hoy, y coincide caso por caso
con el modelo en Python que usa la prueba de traspasos encadenados."""

import asyncio
import itertools
import json
import uuid

import pytest
from turnos_negocio.calendario import id_evento_de_turno

from jobs_purga.tests.modelo_limpieza import accion

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

GUARDADO, DE_TRASPASO, OTRO = "a" * 32, "b" * 32, "c" * 32
_SQL_ACCION = "select public.calendar_scrub_debe_limpiarse($1, $2, $3)"


async def _anotar(db, datos, evento, accion_, motivo, conexion=None):
    metadata = {
        "event_id": evento,
        "booking_id": str(datos["turno"]),
        "professional_id": str(datos["a"]),
        "motivo": motivo,
    }
    if conexion is not None:
        metadata["integration_id"] = str(conexion)
    await db.execute(
        "select public.audit_log_append($1, 'system', null, $2, 'bookings', $3, $4::jsonb)",
        datos["tenant"],
        accion_,
        datos["turno"],
        json.dumps(metadata),
    )


async def _poner(db, datos, *, estado, guardado, traspaso, anonimizada=False):
    """Deja el turno, de la persona `a`, como se pide, sin disparadores de por medio."""
    async with db.transaction():
        await db.execute("set local session_replication_role = replica")
        await db.execute(
            "update public.bookings set status = $2, google_calendar_event_id = $3, calendar_id_traspaso = $4, "
            "pending_expires_at = case when $2 = 'pending' then now() + interval '1 day' end where id = $1",
            datos["turno"],
            estado,
            guardado,
            traspaso,
        )
        await db.execute(
            "update public.end_customers set deleted_at = case when $2 then now() end where id = $1",
            datos["cliente"],
            anonimizada,
        )


@pytest.fixture
async def datos(db_superuser):
    sufijo = uuid.uuid4().hex[:8]
    d = {nombre: uuid.uuid4() for nombre in ("tenant", "a", "b", "servicio", "cliente", "turno", "con_a", "con_b")}
    t = d["tenant"]
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'T', $2)", t, f"it-regla-{sufijo}"
    )
    for persona, conexion in (("a", "con_a"), ("b", "con_b")):
        await db_superuser.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, $3)", d[persona], t, persona
        )
        await db_superuser.execute(
            "insert into public.tenant_integrations (id, tenant_id, integration_type, professional_id) "
            "values ($1, $2, 'google_calendar', $3)",
            d[conexion],
            t,
            d[persona],
        )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        d["servicio"],
        t,
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id, name) values ($1, $2, 'Cliente')", d["cliente"], t
    )
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange(now() + interval '1 day', now() + interval '1 day 30 minutes'), "
        "'confirmed')",
        d["turno"],
        t,
        d["cliente"],
        d["servicio"],
        d["a"],
    )
    try:
        yield d
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", t)
            await db_superuser.execute("delete from public.notification_outbox where tenant_id = $1", t)
            await db_superuser.execute("delete from public.bookings where tenant_id = $1", t)
            await db_superuser.execute("delete from public.end_customers where tenant_id = $1", t)
            await db_superuser.execute("delete from public.services where tenant_id = $1", t)
            await db_superuser.execute("delete from public.calendar_conexiones where tenant_id = $1", t)
            await db_superuser.execute("delete from public.tenant_integrations where tenant_id = $1", t)
            await db_superuser.execute("delete from public.professionals where tenant_id = $1", t)
            await db_superuser.execute("delete from public.tenants where id = $1", t)


async def test_anotado_de_nuevo_con_otro_motivo_y_de_vuelta_a_la_misma_persona_se_borra(
    db_superuser, conectar_como, datos
):
    """A pasa el turno a B y vuelve a A: el evento del primer tramo sobra aunque la anotación más nueva no sea la del
    traspaso."""
    purga = await conectar_como("purge_job")
    viejo = datos["turno"].hex
    await _anotar(db_superuser, datos, viejo, "calendar_scrub_pending", "traspaso", datos["con_a"])
    await _anotar(db_superuser, datos, viejo, "calendar_scrub_failed", "reclamo_perdido", datos["con_a"])

    for guardado in (None, DE_TRASPASO):  # antes y después de que se cree el evento del último tramo
        await _poner(db_superuser, datos, estado="confirmed", guardado=guardado, traspaso=DE_TRASPASO)
        assert await purga.fetchval(_SQL_ACCION, datos["tenant"], viejo, datos["con_a"]) == "borrar"


async def test_la_regla_de_la_base_coincide_con_el_modelo_en_todos_los_casos(db_superuser, conectar_como, datos):
    purga = await conectar_como("purge_job")
    turno = datos["turno"]
    eventos = (GUARDADO, id_evento_de_turno(turno, GUARDADO), DE_TRASPASO, turno.hex, OTRO)
    for evento in eventos:
        await _anotar(db_superuser, datos, evento, "calendar_scrub_failed", "reclamo_perdido")
    # la propia, la de otra persona, una que ya no existe y ninguna
    conexiones = (datos["con_a"], datos["con_b"], uuid.uuid4(), None)
    distintos = []

    for estado, guardado, traspaso, anonimizada, evento, conexion in itertools.product(
        ("confirmed", "completed", "cancelled", "pending"),
        (None, GUARDADO),
        (None, DE_TRASPASO),
        (False, True),
        eventos,
        conexiones,
    ):
        await _poner(db_superuser, datos, estado=estado, guardado=guardado, traspaso=traspaso, anonimizada=anonimizada)
        esperado = accion(
            turno_id=turno,
            estado=estado,
            guardado=guardado,
            traspaso=traspaso,
            evento=evento,
            conexion=conexion if conexion in (datos["con_a"], datos["con_b"]) else None,
            conexion_actual=datos["con_a"],
            anonimizada=anonimizada,
        )
        real = await purga.fetchval(_SQL_ACCION, datos["tenant"], evento, conexion)
        if real != esperado:
            distintos.append((estado, guardado, traspaso, anonimizada, evento, conexion, real, esperado))

    assert distintos == [], f"{len(distintos)} casos distintos, por ejemplo {distintos[:3]}"


async def test_si_espero_a_una_union_de_fichas_decide_con_el_turno_y_la_ficha_nuevos(
    db_superuser, conectar_como, datos
):
    """La unión cambia el cliente del turno: el evento sigue vigente y no se le quita el nombre."""
    purga = await conectar_como("purge_job")
    evento, ficha = datos["turno"].hex, uuid.uuid4()
    await _anotar(db_superuser, datos, evento, "calendar_scrub_failed", "reclamo_perdido", datos["con_a"])
    pid = await purga.fetchval("select pg_backend_pid()")

    union = db_superuser.transaction()
    await union.start()
    try:
        await db_superuser.execute("set local session_replication_role = replica")
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, 'Unida')", ficha, datos["tenant"]
        )
        await db_superuser.execute(
            "update public.bookings set end_customer_id = $2 where id = $1", datos["turno"], ficha
        )
        decision = asyncio.create_task(purga.fetchval(_SQL_ACCION, datos["tenant"], evento, datos["con_a"]))
        for _ in range(200):
            if await db_superuser.fetchval("select cardinality(pg_blocking_pids($1)) > 0", pid):
                break
            await asyncio.sleep(0.05)
        else:
            pytest.fail("la limpieza no esperó a la unión")
    except BaseException:
        await union.rollback()
        raise
    await union.commit()

    assert await decision == "vigente"
