"""Plan de ejecución de la consulta del tope por alias de email, con volumen de prueba.

El tope cuenta por `alias_hash` (índice parcial `codigos_web_alias_idx`) y, para los pedidos anteriores a esa columna,
por `email_hash` (`codigos_web_email_idx`). Un `or` entre las dos condiciones podía impedir el uso de los índices; la
consulta combina dos ramas y acá se comprueba que cada una recorre el suyo y que el resultado no cambió.
"""

import json
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from web_backend import consultas_acceso  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _negocio  # noqa: E402

ALIAS = "a" * 64
OTRO_ALIAS = "b" * 64
EMAIL_VIEJO = "c" * 64
TOPE = 3

# La consulta anterior (con `or`), con la misma ventana de 15 minutos, como referencia de que el resultado no cambió.
CONSULTA_CON_OR = """
select greatest(1, ceil(extract(epoch from (created_at + interval '15 minutes' - now()))))::int as espera_seg
from public.codigos_web
where tenant_id = $1 and (alias_hash = $2 or (alias_hash is null and email_hash = $4))
  and created_at > now() - interval '15 minutes'
  and (activado_at is not null or (usado_at is null and created_at > now() - interval '2 minutes'))
order by created_at desc
offset ($3::int - 1)
limit 1
"""


def _con_literales(consulta: str, tenant: uuid.UUID, alias: str, tope: int, email: str) -> str:
    """Reemplaza los parámetros por literales para que el planificador use las estadísticas reales."""
    for numero, valor in ((4, f"'{email}'::text"), (3, str(tope)), (2, f"'{alias}'::text"), (1, f"'{tenant}'::uuid")):
        consulta = consulta.replace(f"${numero}", valor)
    return consulta


def _nodos(plan: dict) -> list[dict]:
    nodos = [plan]
    for hijo in plan.get("Plans", []):
        nodos.extend(_nodos(hijo))
    return nodos


@pytest.fixture
async def negocio_con_volumen(db_superuser):
    sufijo = uuid.uuid4().hex[:8]
    tenant = await _negocio(db_superuser, nombre="Estética Sol", slug=f"it-plan-tope-{sufijo}")
    otro = await _negocio(db_superuser, nombre="Barbería Luna", slug=f"it-plan-tope-o-{sufijo}")
    for dueno in (tenant, otro):
        # Volumen: pedidos de buzones distintos repartidos en la última hora, con y sin `alias_hash`.
        await db_superuser.execute(
            """
            insert into public.codigos_web
              (tenant_id, email_hash, codigo_hash, created_at, expira_at, activado_at, alias_hash)
            select $1, md5(n::text) || md5((n + 1)::text), repeat('d', 64), c, c + interval '5 minutes', c,
                   case when n % 2 = 0 then md5(n::text) || md5((n + 2)::text) end
            from (select n, now() - (n % 3000) * interval '1 second' as c from generate_series(1, 6000) n) s
            """,
            dueno,
        )
    # Casos de interés: dos alias del mismo buzón y pedidos sin `alias_hash`.
    for alias, minutos in ((ALIAS, 1), (ALIAS, 2), (ALIAS, 3), (OTRO_ALIAS, 4), (None, 5), (None, 6), (None, 7)):
        await db_superuser.execute(
            "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at, activado_at, "
            "alias_hash) values ($1, $2, repeat('d', 64), now() - $3 * interval '1 minute', "
            "now() - $3 * interval '1 minute' + interval '5 minutes', now() - $3 * interval '1 minute', $4)",
            tenant,
            EMAIL_VIEJO,
            minutos,
            alias,
        )
    await db_superuser.execute("analyze public.codigos_web")
    try:
        yield tenant
    finally:
        await _borrar(db_superuser, "delete from public.codigos_web where tenant_id = any($1::uuid[])", [tenant, otro])
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", [tenant, otro])


async def _plan(db, consulta: str) -> dict:
    async with db.transaction():
        # Con tablas chicas el planificador prefiere recorrerlas enteras; esto comprueba que el índice es utilizable.
        await db.execute("set local enable_seqscan = off")
        resultado = await db.fetchval("explain (format json) " + consulta)
    return json.loads(resultado)[0]["Plan"]


async def test_cada_rama_del_tope_usa_su_indice(db_superuser, negocio_con_volumen):
    consulta = _con_literales(consultas_acceso.SQL_ESPERA_TOPE_EMAIL, negocio_con_volumen, ALIAS, TOPE, EMAIL_VIEJO)
    plan = await _plan(db_superuser, consulta)
    nodos = [n for n in _nodos(plan) if n.get("Relation Name") == "codigos_web"]
    # El plan elegido queda en el mensaje del fallo, para dejar registrado qué recorrió cada rama.
    registro = json.dumps([(n["Node Type"], n.get("Index Name")) for n in nodos])
    indices = {n.get("Index Name") for n in nodos}
    assert "codigos_web_alias_idx" in indices, registro
    assert "codigos_web_email_idx" in indices, registro
    assert not any(n["Node Type"] == "Seq Scan" for n in nodos), registro


@pytest.mark.parametrize("tope", [1, 2, 3, 4, 7, 8, 50])
@pytest.mark.parametrize("alias", [ALIAS, OTRO_ALIAS, "e" * 64])
async def test_el_resultado_es_el_de_la_consulta_con_or(db_superuser, negocio_con_volumen, alias, tope):
    args = (negocio_con_volumen, alias, tope, EMAIL_VIEJO)
    nueva = await db_superuser.fetchrow(consultas_acceso.SQL_ESPERA_TOPE_EMAIL, *args)
    anterior = await db_superuser.fetchrow(CONSULTA_CON_OR, *args)
    assert (nueva is None) == (anterior is None)
    if nueva is not None:
        # `now()` avanza entre una consulta y la otra: la diferencia es de segundos, no de orden de filas.
        assert abs(nueva["espera_seg"] - anterior["espera_seg"]) <= 1


async def test_los_casos_del_borde_del_tope(db_superuser, negocio_con_volumen):
    # ALIAS tiene 3 pedidos con alias y EMAIL_VIEJO 3 sin alias: con tope 3 y alias, el tercero marca la espera.
    exacto = await db_superuser.fetchrow(
        consultas_acceso.SQL_ESPERA_TOPE_EMAIL, negocio_con_volumen, ALIAS, 6, EMAIL_VIEJO
    )
    assert exacto is not None  # 3 con alias + 3 sin alias: el sexto más nuevo está en la ventana
    sin_lugar_justo = await db_superuser.fetchrow(
        consultas_acceso.SQL_ESPERA_TOPE_EMAIL, negocio_con_volumen, ALIAS, 7, EMAIL_VIEJO
    )
    assert sin_lugar_justo is None
    inexistente = await db_superuser.fetchrow(
        consultas_acceso.SQL_ESPERA_TOPE_EMAIL, negocio_con_volumen, "f" * 64, 1, "0" * 64
    )
    assert inexistente is None
