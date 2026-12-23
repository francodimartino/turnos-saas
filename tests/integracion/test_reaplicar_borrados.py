"""Reaplicar borrados tras restaurar un backup, con la base real y los roles de login reales.

Se simula la copia restaurada: las personas siguen con sus datos y la auditoría (que en una restauración real sale de
la base anterior o de la lista exportada) dice que se pidió borrarlas después de la fecha de la copia. El script las
anonimiza con `anonymize_end_customer` (rol `dashboard_service`, con el negocio en contexto) y purga el negocio con
`purge_tenant_data` (rol `purge_job`); la auditoría la lee `platform_admin`.

Los bloqueos tienen tope (`lock_timeout`) y cada espera va con `wait_for`: una carrera mal resuelta falla, no cuelga.
"""

import asyncio
import dataclasses
import importlib.util
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

RUTA = Path(__file__).resolve().parents[2] / "scripts" / "reaplicar_borrados.py"
CLAVE_HMAC = "channel_user_hmac_key"
TOPE = 60


@pytest.fixture(scope="module")
def rb():
    spec = importlib.util.spec_from_file_location("reaplicar_borrados", RUTA)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo  # los dataclasses del script resuelven sus anotaciones por el módulo
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
async def clave_hmac(db_superuser):
    existente = await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_HMAC)
    creada = None
    if existente is None:
        creada = await db_superuser.fetchval(
            "select vault.create_secret($1, $2)", "clave-de-prueba-integracion", CLAVE_HMAC
        )
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


@pytest.fixture
async def copia_restaurada(db_superuser, clave_hmac):
    """Tres negocios con datos personales vivos. A y B activos; C inactivo con la gracia vencida.

    `desde` es el instante de la copia: todo lo que la auditoría registre después hay que reaplicarlo.
    """
    sufijo = uuid.uuid4().hex[:8]
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'A', $2), ($3, 'B', $4)",
        a,
        f"it-re-a-{sufijo}",
        b,
        f"it-re-b-{sufijo}",
    )
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug, status, deactivated_at) "
        "values ($1, 'C', $2, 'inactive', now() - interval '100 days')",
        c,
        f"it-re-c-{sufijo}",
    )
    personas = {}
    for clave, tenant in (("a_borrada", a), ("a_vecina", a), ("b", b), ("c", c)):
        personas[clave] = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, phone, name, extra_data) "
            "values ($1, $2, '+5491100000000', 'Nombre', '{\"k\": 1}')",
            personas[clave],
            tenant,
        )
        await db_superuser.execute(
            "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
            "values ($1, $2, 'telegram', $3, now())",
            tenant,
            personas[clave],
            f"tg-{clave}-{sufijo}",
        )
    desde = await db_superuser.fetchval("select now()")
    tenants = [a, b, c]
    try:
        yield {"a": a, "b": b, "c": c, "personas": personas, "desde": desde}
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in (
                "codigos_web",
                "sesiones_web",
                "canales_cliente",
                "notifications_log",
                "bot_sessions",
                "end_customers",
                "tenant_integrations",
            ):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)


async def _registrar_en_auditoria(db, tenant, accion, entidad, entidad_id, metadata):
    """Lo que la base anterior a la restauración tiene registrado y la copia restaurada no trae."""
    await db.execute(
        "insert into public.audit_log (tenant_id, actor_type, action, entity, entity_id, metadata) "
        "values ($1, 'staff', $2, $3, $4, $5::jsonb)",
        tenant,
        accion,
        entidad,
        entidad_id,
        metadata,
    )


async def _borrados_registrados(db, copia):
    p = copia["personas"]
    await _registrar_en_auditoria(
        db, copia["a"], "anonymize_end_customer", "end_customers", p["a_borrada"], '{"fields_anonymized": []}'
    )
    # duplicado a propósito: dos pedidos de borrar a la misma persona
    await _registrar_en_auditoria(
        db, copia["a"], "anonymize_end_customer", "end_customers", p["a_borrada"], '{"fields_anonymized": []}'
    )
    await _registrar_en_auditoria(
        db, copia["c"], "tenant_purge_step", "tenants", copia["c"], '{"step": "mark_tenant_purged"}'
    )


def _de_estos_negocios(plan, copia):
    """El plan de la prueba solo con los negocios de la prueba (la base de CI puede tener más filas de auditoría)."""
    propios = {copia["a"], copia["b"], copia["c"]}
    return dataclasses.replace(
        plan,
        anonimizaciones=[x for x in plan.anonimizaciones if x.tenant_id in propios],
        purgas=[x for x in plan.purgas if x.tenant_id in propios],
    )


async def _persona(db, persona):
    return await db.fetchrow(
        "select phone, name, extra_data::text as extra, deleted_at, channel_user_hash "
        "from public.end_customers where id = $1",
        persona,
    )


async def _plan(rb, conectar_como, copia):
    auditoria = await conectar_como("platform_admin")
    plan = await asyncio.wait_for(rb.leer_plan(auditoria, copia["desde"]), TOPE)
    return _de_estos_negocios(plan, copia)


async def test_reaplicar_anonimiza_a_los_borrados_y_no_toca_a_los_demas(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)

    plan = await _plan(rb, conectar_como, copia)
    assert [x.end_customer_id for x in plan.anonimizaciones] == [p["a_borrada"]]  # el duplicado se une
    assert [x.tenant_id for x in plan.purgas] == [copia["c"]]

    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")
    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert res.fallidas == 0
    assert sorted(i.estado for i in res.items) == ["aplicada", "aplicada"]

    borrada = await _persona(db_superuser, p["a_borrada"])
    assert borrada["phone"] is None and borrada["name"] is None
    assert borrada["extra"] == "{}" and borrada["deleted_at"] is not None
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.canales_cliente where end_customer_id = $1", p["a_borrada"]
        )
        == 0
    )

    for clave in ("a_vecina", "b"):  # otra persona del mismo negocio y una de otro negocio: intactas
        intacta = await _persona(db_superuser, p[clave])
        assert intacta["phone"] == "+5491100000000" and intacta["name"] == "Nombre"
        assert intacta["deleted_at"] is None
        assert (
            await db_superuser.fetchval(
                "select count(*) from public.canales_cliente where end_customer_id = $1", p[clave]
            )
            == 1
        )

    # el negocio purgado: sin datos personales y a la espera de que el job diario termine (cuentas, logo, estado)
    assert (await _persona(db_superuser, p["c"]))["phone"] is None
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", copia["c"]) == "purging"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", copia["a"]) == "active"


async def test_reaplicar_dos_veces_deja_el_mismo_resultado(rb, conectar_como, db_superuser, copia_restaurada):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    primera = await _persona(db_superuser, p["a_borrada"])
    segunda_corrida = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    segunda = await _persona(db_superuser, p["a_borrada"])

    assert segunda_corrida.fallidas == 0
    assert segunda["channel_user_hash"] == primera["channel_user_hash"]
    assert segunda["deleted_at"] == primera["deleted_at"]
    assert (await _persona(db_superuser, p["a_vecina"]))["name"] == "Nombre"


async def test_la_simulacion_no_cambia_nada_en_la_base(rb, conectar_como, db_superuser, copia_restaurada):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=False), TOPE)

    assert [i.estado for i in res.items] == ["pendiente", "pendiente"]
    assert (await _persona(db_superuser, p["a_borrada"]))["phone"] == "+5491100000000"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", copia["c"]) == "inactive"


async def test_un_registro_con_el_negocio_equivocado_no_toca_a_la_persona_de_otro_negocio(
    rb, conectar_como, db_superuser, copia_restaurada
):
    """La auditoría dice (negocio B, persona de A): con B en contexto la persona de A no existe, se omite."""
    copia = copia_restaurada
    p = copia["personas"]
    await _registrar_en_auditoria(
        db_superuser, copia["b"], "anonymize_end_customer", "end_customers", p["a_vecina"], "{}"
    )
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)

    assert [(i.estado, i.motivo) for i in res.items] == [("omitida", "no_existe")]
    assert (await _persona(db_superuser, p["a_vecina"]))["name"] == "Nombre"


async def test_el_rol_de_anonimizacion_no_ve_a_las_personas_de_otro_negocio(conectar_como, copia_restaurada):
    copia = copia_restaurada
    anon = await conectar_como("dashboard_service")
    async with anon.transaction():
        await anon.execute("select set_config('app.current_tenant_id', $1, true)", str(copia["a"]))
        vistas = await anon.fetch("select id from public.end_customers where tenant_id = $1", copia["b"])
        propias = await anon.fetch("select id from public.end_customers where tenant_id = $1", copia["a"])
        assert vistas == []
        assert len(propias) == 2
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await anon.execute("select public.anonymize_end_customer($1)", copia["personas"]["b"])


async def test_una_fila_bloqueada_falla_con_tope_y_se_reaplica_al_liberarse(
    rb, conectar_como, db_superuser, database_url, copia_restaurada
):
    copia = copia_restaurada
    p = copia["personas"]
    await _registrar_en_auditoria(
        db_superuser, copia["a"], "anonymize_end_customer", "end_customers", p["a_borrada"], "{}"
    )
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    otro = await asyncpg.connect(database_url)
    try:
        tx = otro.transaction()
        await tx.start()
        await otro.execute("select 1 from public.end_customers where id = $1 for update", p["a_borrada"])
        try:
            res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True, espera_bloqueo="300ms"), TOPE)
        finally:
            await tx.rollback()
    finally:
        await otro.close()

    assert [(i.estado, i.motivo) for i in res.items] == [("fallida", "bloqueada")]
    assert res.fallidas == 1
    assert (await _persona(db_superuser, p["a_borrada"]))["phone"] == "+5491100000000"

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert res.fallidas == 0
    assert (await _persona(db_superuser, p["a_borrada"]))["phone"] is None


async def test_un_negocio_que_ya_no_se_puede_purgar_se_omite(rb, conectar_como, db_superuser, copia_restaurada):
    """Si tras restaurar el negocio fue reactivado, la purga rechazada es una omisión, no un error."""
    copia = copia_restaurada
    await db_superuser.execute("update public.tenants set status = 'active' where id = $1", copia["c"])
    await _registrar_en_auditoria(
        db_superuser, copia["c"], "tenant_purge_step", "tenants", copia["c"], '{"step": "mark_tenant_purged"}'
    )
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)

    assert [(i.estado, i.motivo) for i in res.items] == [("omitida", "no_purgable")]
    assert (await _persona(db_superuser, copia["personas"]["c"]))["phone"] == "+5491100000000"


async def test_sin_registros_posteriores_el_plan_es_vacio_y_no_hace_nada(rb, conectar_como, copia_restaurada):
    plan = await _plan(rb, conectar_como, copia_restaurada)
    assert plan.anonimizaciones == [] and plan.purgas == []
    res = await rb.reaplicar(
        plan, await conectar_como("dashboard_service"), await conectar_como("purge_job"), aplicar=True
    )
    assert res.items == [] and res.fallidas == 0


async def test_un_registro_exactamente_en_la_fecha_desde_entra_al_plan_y_uno_anterior_no(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    desde = copia["desde"]
    p = copia["personas"]
    for persona, instante in ((p["a_borrada"], desde), (p["a_vecina"], desde - timedelta(microseconds=1))):
        await db_superuser.execute(
            "insert into public.audit_log (tenant_id, actor_type, action, entity, entity_id, metadata, created_at) "
            "values ($1, 'staff', 'anonymize_end_customer', 'end_customers', $2, "
            "'{\"fields_anonymized\": []}'::jsonb, $3)",
            copia["a"],
            persona,
            instante,
        )
    plan = await _plan(rb, conectar_como, copia)
    assert [x.end_customer_id for x in plan.anonimizaciones] == [p["a_borrada"]]


class _ConstanciaRota:
    """Conexión real de `purge_job` cuya constancia falla para los negocios indicados (la base no se toca)."""

    def __init__(self, real, negocios):
        self._real = real
        self._negocios = negocios

    def __getattr__(self, nombre):
        return getattr(self._real, nombre)

    async def fetchval(self, sql, *args):
        if "marcar_borrado_reaplicado" in sql and args[0] in self._negocios:
            raise RuntimeError("constancia caida")
        return await self._real.fetchval(sql, *args)


async def _constancias(db, copia):
    filas = await db.fetch(
        "select tenant_id, entity, entity_id from public.audit_log "
        "where action = 'reaplicado' and tenant_id = any($1::uuid[]) order by entity, entity_id",
        [copia["a"], copia["b"], copia["c"]],
    )
    return {(f["tenant_id"], f["entity"], f["entity_id"]) for f in filas}, len(filas)


async def test_una_corrida_completa_deja_una_constancia_por_borrado_y_repetirla_no_agrega_filas(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert res.fallidas == 0
    esperado = {(copia["a"], "end_customers", p["a_borrada"]), (copia["c"], "tenants", copia["c"])}
    assert await _constancias(db_superuser, copia) == (esperado, 2)

    await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert await _constancias(db_superuser, copia) == (esperado, 2)


async def test_si_la_constancia_de_la_purga_falla_la_purga_se_deshace_y_al_repetir_queda_completa(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, _ConstanciaRota(purga, {copia["c"]}), aplicar=True), TOPE)
    assert [(i.tipo, i.estado, i.motivo) for i in res.items] == [
        ("purga", "fallida", "constancia_fallida"),
        ("anonimizacion", "aplicada", None),
    ]
    # la purga se deshizo: el negocio sigue inactivo y con sus datos
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", copia["c"]) == "inactive"
    assert (await _persona(db_superuser, p["c"]))["phone"] == "+5491100000000"
    assert await _constancias(db_superuser, copia) == ({(copia["a"], "end_customers", p["a_borrada"])}, 1)

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert res.fallidas == 0
    assert (await _constancias(db_superuser, copia))[1] == 2


async def test_si_la_constancia_de_una_anonimizacion_falla_se_informa_y_al_repetir_se_completa(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    p = copia["personas"]
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, _ConstanciaRota(purga, {copia["a"]}), aplicar=True), TOPE)
    assert [(i.tipo, i.estado, i.motivo) for i in res.items] == [
        ("purga", "aplicada", None),
        ("anonimizacion", "fallida", "constancia_fallida"),
    ]
    assert res.fallidas == 1
    assert (await _constancias(db_superuser, copia))[1] == 1  # solo la del negocio purgado

    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert (await _constancias(db_superuser, copia))[0] >= {(copia["a"], "end_customers", p["a_borrada"])}
    assert (await _constancias(db_superuser, copia))[1] == 2


async def test_la_simulacion_y_lo_omitido_no_dejan_constancia(rb, conectar_como, db_superuser, copia_restaurada):
    copia = copia_restaurada
    await _registrar_en_auditoria(
        db_superuser, copia["b"], "anonymize_end_customer", "end_customers", copia["personas"]["a_vecina"], "{}"
    )
    plan = await _plan(rb, conectar_como, copia)
    anon = await conectar_como("dashboard_service")
    purga = await conectar_como("purge_job")
    await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=False), TOPE)
    res = await asyncio.wait_for(rb.reaplicar(plan, anon, purga, aplicar=True), TOPE)
    assert [i.estado for i in res.items] == ["omitida"]
    assert (await _constancias(db_superuser, copia))[1] == 0


async def test_dos_corridas_a_la_vez_dejan_una_sola_constancia_por_borrado(
    rb, conectar_como, db_superuser, copia_restaurada
):
    copia = copia_restaurada
    await _borrados_registrados(db_superuser, copia)
    plan = await _plan(rb, conectar_como, copia)
    conexiones = [(await conectar_como("dashboard_service"), await conectar_como("purge_job")) for _ in range(2)]

    await asyncio.wait_for(
        asyncio.gather(*(rb.reaplicar(plan, a, pj, aplicar=True, espera_bloqueo="20s") for a, pj in conexiones)), TOPE
    )
    assert (await _constancias(db_superuser, copia))[1] == 2
