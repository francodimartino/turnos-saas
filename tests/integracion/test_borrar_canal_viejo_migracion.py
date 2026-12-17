"""La migración que borra `channel` y `channel_user_id` de `end_customers`, ejecutada tal cual sobre datos previos.

La base de prueba ya tiene la migración aplicada, así que cada test, dentro de una transacción que siempre se
deshace, recrea las dos columnas, carga fichas "de antes" y corre el archivo de la migración entero.
"""

import re
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

MIGRACION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "20260103004600_borrar_canal_viejo_de_end_customers.sql"
)

MIGRACIONES = MIGRACION.parent

_COLUMNAS = (
    "select column_name from information_schema.columns where table_schema = 'public' and table_name = 'end_customers'"
)


def _bloque(archivo: str, patron: str) -> str:
    """Sentencia tomada tal cual de una migración (no una copia escrita en el test)."""
    m = re.search(patron, (MIGRACIONES / archivo).read_text(encoding="utf-8"), re.S | re.I)
    assert m, f"no se encontró {patron!r} en {archivo}"
    return m.group(0)


async def _recrear_esquema_previo(conn):
    """Lo que la migración borra, tal como lo dejaban las migraciones anteriores (columnas, unicidad, check, índice,
    trigger y las dos funciones)."""
    await conn.execute(
        """
        alter table public.end_customers
          add column channel text null check (channel in ('telegram', 'whatsapp')),
          add column channel_user_id text null;
        alter table public.end_customers
          add constraint end_customers_tenant_id_channel_channel_user_id_key
            unique (tenant_id, channel, channel_user_id),
          add constraint end_customers_canal_identificador_check
            check ((channel is null) = (channel_user_id is null and channel_user_hash is null));
        create index end_customers_tenant_channel_hash_idx
          on public.end_customers (tenant_id, channel, channel_user_hash);
        """
    )
    await conn.execute(
        _bloque(
            "20260103003910_bot_usa_canales_cliente.sql",
            r"create function public\.reflejar_canal_en_end_customer\(\).*?\n\$\$;",
        )
    )
    await conn.execute(
        _bloque(
            "20260103003910_bot_usa_canales_cliente.sql",
            r"create trigger canales_cliente_reflejar_en_end_customer.*?;",
        )
    )
    await conn.execute(
        _bloque("20260103004000_outbox_multicanal.sql", r"create function public\.reclamar_avisos_telegram\(.*?\n\$\$;")
    )


async def _lo_que_borra_la_migracion(conn) -> dict:
    return {
        "columnas": sorted(
            (await _columnas(conn)) & {"channel", "channel_user_id"},
        ),
        "unicidad": await conn.fetchval(
            "select count(*) from pg_constraint where conrelid = 'public.end_customers'::regclass "
            "and conname = 'end_customers_tenant_id_channel_channel_user_id_key'"
        ),
        "check": await conn.fetchval(
            "select count(*) from pg_constraint where conrelid = 'public.end_customers'::regclass "
            "and conname = 'end_customers_canal_identificador_check'"
        ),
        "indice": await conn.fetchval(
            "select count(*) from pg_indexes where indexname = 'end_customers_tenant_channel_hash_idx'"
        ),
        "trigger": await conn.fetchval(
            "select count(*) from pg_trigger where tgname = 'canales_cliente_reflejar_en_end_customer'"
        ),
        "funciones": sorted(
            r["proname"]
            for r in await conn.fetch(
                "select proname from pg_proc where pronamespace = 'public'::regnamespace "
                "and proname in ('reflejar_canal_en_end_customer', 'reclamar_avisos_telegram')"
            )
        ),
    }


@pytest.fixture
async def antes(db_superuser):
    """Transacción abierta con el esquema previo recreado y un tenant; siempre se deshace."""
    tx = db_superuser.transaction()
    await tx.start()
    try:
        await _recrear_esquema_previo(db_superuser)
        tenant = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, 'Migra', $2)", tenant, f"it-mig-{tenant.hex[:8]}"
        )
        yield db_superuser, tenant
    finally:
        await tx.rollback()


async def _ficha(conn, tenant, *, canal=None, identificador=None, hash_=None, canales_cliente=True):
    ficha = uuid.uuid4()
    await conn.execute(
        "insert into public.end_customers (id, tenant_id, channel, channel_user_id, channel_user_hash) "
        "values ($1, $2, $3, $4, $5)",
        ficha,
        tenant,
        canal,
        identificador,
        hash_,
    )
    if canal and identificador and canales_cliente:
        await conn.execute(
            "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
            "values ($1, $2, $3, $4, now())",
            tenant,
            ficha,
            canal,
            identificador,
        )
    return ficha


async def _correr(conn):
    await conn.execute(MIGRACION.read_text(encoding="utf-8"))


async def _columnas(conn):
    return {r["column_name"] for r in await conn.fetch(_COLUMNAS)}


async def test_aborta_con_la_cantidad_y_sin_datos_personales_si_una_ficha_no_tiene_su_canal(antes):
    conn, tenant = antes
    await _ficha(conn, tenant, canal="telegram", identificador="tg-ok")
    await _ficha(conn, tenant, canal="telegram", identificador="tg-secreto-1", canales_cliente=False)
    await _ficha(conn, tenant, canal="whatsapp", identificador="wa-secreto-2", canales_cliente=False)

    with pytest.raises(asyncpg.CheckViolationError) as error:
        async with conn.transaction():
            await _correr(conn)
    mensaje = str(error.value)
    assert "2 ficha(s)" in mensaje and "no se borró nada" in mensaje
    assert "secreto" not in mensaje and "tg-" not in mensaje and "wa-" not in mensaje
    assert {"channel", "channel_user_id"} <= await _columnas(conn)  # nada se borró


async def test_aborta_si_el_canal_viejo_esta_en_canales_cliente_pero_de_otra_ficha(antes):
    conn, tenant = antes
    titular = await _ficha(conn, tenant, canal="telegram", identificador="tg-1")
    otra = await _ficha(conn, tenant, canal="telegram", identificador="tg-2", canales_cliente=False)
    await conn.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', 'tg-2', now())",
        tenant,
        titular,
    )
    assert otra != titular
    with pytest.raises(asyncpg.CheckViolationError, match=r"1 ficha\(s\)"):
        async with conn.transaction():
            await _correr(conn)


async def test_con_todas_las_fichas_cubiertas_borra_las_columnas_y_conserva_lo_demas(antes):
    conn, tenant = antes
    viva = await _ficha(conn, tenant, canal="telegram", identificador="tg-viva")
    dormida = await _ficha(conn, tenant, canal="telegram", hash_="hash-dormida")
    sin_canal = await _ficha(conn, tenant)

    previo = await _lo_que_borra_la_migracion(conn)
    assert previo == {
        "columnas": ["channel", "channel_user_id"],
        "unicidad": 1,
        "check": 1,
        "indice": 1,
        "trigger": 1,
        "funciones": ["reclamar_avisos_telegram", "reflejar_canal_en_end_customer"],
    }

    await _correr(conn)

    assert await _lo_que_borra_la_migracion(conn) == {
        "columnas": [],
        "unicidad": 0,
        "check": 0,
        "indice": 0,
        "trigger": 0,
        "funciones": [],
    }

    columnas = await _columnas(conn)
    assert "channel" not in columnas and "channel_user_id" not in columnas
    assert "channel_user_hash" in columnas  # el pseudónimo del recontacto se conserva
    hashes = {
        r["id"]: r["channel_user_hash"]
        for r in await conn.fetch("select id, channel_user_hash from public.end_customers where tenant_id = $1", tenant)
    }
    assert hashes == {viva: None, dormida: "hash-dormida", sin_canal: None}
    assert await conn.fetchval("select count(*) from public.canales_cliente where tenant_id = $1", tenant) == 1
    # la unicidad y los índices que dependían de las columnas se fueron con ellas; el del pseudónimo quedó
    restricciones = await conn.fetch(
        "select pg_get_constraintdef(oid) as d from pg_constraint where conrelid = 'public.end_customers'::regclass"
    )
    assert not [r for r in restricciones if "channel" in r["d"].replace("channel_user_hash", "")]
    indices = {
        r["indexname"] for r in await conn.fetch("select indexname from pg_indexes where tablename = 'end_customers'")
    }
    assert "end_customers_tenant_channel_hash_idx" not in indices
    assert "end_customers_tenant_hash_idx" in indices


async def test_la_migracion_es_re_ejecutable_sobre_la_base_ya_migrada(db_superuser):
    tx = db_superuser.transaction()
    await tx.start()
    try:
        await _correr(db_superuser)
        columnas = await _columnas(db_superuser)
        assert "channel" not in columnas and "channel_user_id" not in columnas
    finally:
        await tx.rollback()


async def test_la_ficha_dormida_se_reconoce_por_el_pseudonimo_sin_la_columna_del_canal(antes):
    conn, tenant = antes
    await conn.execute(
        "select vault.create_secret('clave-de-prueba-migracion', 'channel_user_hmac_key') "
        "where not exists (select 1 from vault.secrets where name = 'channel_user_hmac_key')"
    )
    hash_ = await conn.fetchval("select public.pseudonymize_channel_user($1, 'telegram', 'tg-d')", tenant)
    dormida = await _ficha(conn, tenant, canal="telegram", hash_=hash_)
    await conn.execute("update public.end_customers set deleted_at = now() where id = $1", dormida)

    await _correr(conn)

    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    assert await conn.fetchval("select id from public.find_dormant_end_customer('telegram', 'tg-d')") == dormida
    assert await conn.fetchval("select count(*) from public.find_dormant_end_customer('whatsapp', 'tg-d')") == 0
