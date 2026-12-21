"""Tests unitarios del aviso de integraciones de Calendar sin uso hace mas de N dias (sin base)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from platform_admin import DatosInvalidos, listar_integraciones_de_calendario_sin_uso
from platform_admin.tests.falsos import ConexionFalsa, PoolFalso

UTC = timezone.utc  # noqa: UP017
ACTOR = uuid.UUID("22222222-2222-2222-2222-222222222222")
AHORA = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _fila(dias, tenant=None):
    return {
        "integration_id": uuid.uuid4(),
        "tenant_id": tenant or uuid.uuid4(),
        "professional_id": uuid.uuid4(),
        "last_used_at": AHORA - timedelta(days=dias),
    }


async def test_lista_con_dias_sin_uso_calculados_y_sin_ninguna_credencial():
    conn = ConexionFalsa({"from public.tenant_integrations": [_fila(91), _fila(200)]})
    filas = await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA)

    assert [f.dias_sin_uso for f in filas] == [91, 200]
    assert filas[0].ultimo_uso == AHORA - timedelta(days=91)
    assert set(filas[0].__dataclass_fields__) == {
        "integration_id",
        "tenant_id",
        "professional_id",
        "ultimo_uso",
        "dias_sin_uso",
    }


async def test_el_corte_es_estrictamente_mayor_a_los_dias_y_va_parametrizado():
    conn = ConexionFalsa({"from public.tenant_integrations": []})
    await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA)

    sql, args = conn.con("from public.tenant_integrations")[0]
    assert "last_used_at < $1" in sql  # un uso de exactamente 90 dias NO es "mas de 90"
    assert args[0] == AHORA - timedelta(days=90)
    assert "integration_type = 'google_calendar'" in sql
    assert "professional_id is not null" in sql
    assert "secret_id is not null" in sql  # una fila sin credencial (baja o purga) no es un permiso vivo
    assert "config" not in sql  # nunca se lee la configuracion
    assert sql.split(" from ")[0].count("secret_id") == 0  # ni se devuelve la referencia a la credencial


async def test_un_uso_de_exactamente_el_umbral_queda_afuera_del_corte():
    # el corte pasa a la base exactamente ahora - 90 dias: lo que tiene esa marca no cumple `<`
    conn = ConexionFalsa({"from public.tenant_integrations": []})
    await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, dias=90)
    assert conn.con("from public.tenant_integrations")[0][1][0] == datetime(2026, 3, 3, 12, 0, tzinfo=UTC)


async def test_los_mas_viejos_primero_y_con_tope():
    conn = ConexionFalsa({"from public.tenant_integrations": []})
    await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, limit=7)

    sql, args = conn.con("from public.tenant_integrations")[0]
    assert "order by last_used_at asc, id asc limit $2" in sql
    assert args[1] == 7


async def test_dias_personalizado():
    conn = ConexionFalsa({"from public.tenant_integrations": []})
    await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, dias=30)
    assert conn.con("from public.tenant_integrations")[0][1][0] == AHORA - timedelta(days=30)


async def test_sin_integraciones_devuelve_lista_vacia():
    conn = ConexionFalsa({"from public.tenant_integrations": []})
    assert await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA) == []


async def test_es_solo_lectura_nada_se_escribe():
    conn = ConexionFalsa({"from public.tenant_integrations": [_fila(120)]})
    await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA)
    for sql in conn.sqls():
        bajo = sql.lower()
        assert "insert" not in bajo and "update" not in bajo and "delete" not in bajo


@pytest.mark.parametrize("dias", [0, -1, 3651, True, False, 1.5, "90", None, float("nan")])
async def test_dias_invalidos_son_datos_invalidos_y_no_tocan_la_base(dias):
    conn = ConexionFalsa()
    with pytest.raises(DatosInvalidos):
        await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, dias=dias)
    assert conn.comandos == []


@pytest.mark.parametrize("limit", [0, -5, 10_000_000])
async def test_limit_invalido_es_datos_invalidos(limit):
    conn = ConexionFalsa()
    with pytest.raises(DatosInvalidos):
        await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, limit=limit)
    assert conn.comandos == []


async def test_los_bordes_validos_de_dias():
    for dias in (1, 3650):
        conn = ConexionFalsa({"from public.tenant_integrations": []})
        await listar_integraciones_de_calendario_sin_uso(PoolFalso(conn), actor_id=ACTOR, ahora=AHORA, dias=dias)
        assert conn.con("from public.tenant_integrations")[0][1][0] == AHORA - timedelta(days=dias)
