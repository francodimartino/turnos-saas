"""Eventos de seguridad del job de purga: `ejecucion_job` por corrida, `borrado_datos` por negocio y `fallo_integracion`
del paso externo que falló. Solo ids de negocio: nunca datos del negocio ni de su gente."""

import uuid

import pytest
from platform_admin import ResultadoPurga, ResultadoTenantPurga
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from jobs_purga import proceso
from jobs_purga.proceso import ejecutar, ejecutar_job_unico, eventos_de_la_purga
from jobs_purga.reintento_calendar import ResultadoLimpiezas
from jobs_purga.tests.test_proceso_unitario import _PoolConCandado


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _tenant(estado="purged", paso=None):
    return ResultadoTenantPurga(uuid.uuid4(), 100, estado, paso)


def _purga(*tenants, error_listado=False, error_poda=False):
    return ResultadoPurga(tuple(tenants), 0, error_listado=error_listado, error_poda=error_poda)


def test_cada_negocio_purgado_emite_borrado_datos_ok(eventos):
    a, b = _tenant(), _tenant()
    eventos_de_la_purga(_purga(a, b))
    assert eventos.tipos() == ["borrado_datos", "borrado_datos"]
    primero = eventos.todos()[0]
    assert primero["resultado"] == "ok" and primero["recurso"] == f"negocio:{a.tenant_id}"
    assert primero["tenant_id"] == str(a.tenant_id) and primero["motivo"] == "purga"
    assert primero["actor_id"] is None and primero["huella_ip"] is None
    sin_datos_personales(primero)


@pytest.mark.parametrize(
    ("paso", "integracion", "motivo"),
    [
        ("calendar_scrub", "google_calendar", "no_disponible"),
        ("delete_auth_accounts", "supabase_auth", "no_disponible"),
        ("delete_logo", "almacenamiento", "no_disponible"),
    ],
)
def test_un_paso_externo_que_falla_emite_borrado_fallido_y_fallo_de_integracion(eventos, paso, integracion, motivo):
    t = _tenant("fallido", paso)
    eventos_de_la_purga(_purga(t))
    borrado, fallo = eventos.todos()
    assert borrado["evento"] == "borrado_datos" and borrado["resultado"] == "fallido"
    assert borrado["motivo"] == f"paso_{paso}" and borrado["tenant_id"] == str(t.tenant_id)
    assert fallo["evento"] == "fallo_integracion" and fallo["recurso"] == integracion and fallo["motivo"] == motivo


@pytest.mark.parametrize("paso", ["begin_tenant_purge", "purge_tenant_data", "mark_tenant_purged", None])
def test_un_paso_de_la_base_que_falla_emite_solo_borrado_fallido(eventos, paso):
    eventos_de_la_purga(_purga(_tenant("fallido", paso)))
    [borrado] = eventos.todos()
    assert borrado["resultado"] == "fallido"
    assert borrado["motivo"] == (f"paso_{paso}" if paso else "purga")


def test_un_listado_o_una_poda_fallida_emite_fallo_de_la_base(eventos):
    eventos_de_la_purga(_purga(error_listado=True))
    eventos_de_la_purga(_purga(error_poda=True))
    assert [(e["evento"], e["recurso"]) for e in eventos.todos()] == [("fallo_integracion", "base_de_datos")] * 2


def test_sin_negocios_vencidos_no_hay_borrados(eventos):
    eventos_de_la_purga(_purga())
    assert eventos.todos() == []


def test_muchos_negocios_dan_un_evento_cada_uno_sin_duplicados(eventos):
    tenants = [_tenant() for _ in range(200)]
    eventos_de_la_purga(_purga(*tenants))
    assert len({e["tenant_id"] for e in eventos.todos()}) == 200


async def test_ejecutar_emite_los_eventos_del_resultado_de_la_purga(eventos, monkeypatch):
    t = _tenant()

    async def purgar(*_a, **_k):
        return _purga(t)

    monkeypatch.setattr(proceso, "purgar_tenants_vencidos", purgar)
    resultado = await ejecutar("pool", "auth", "fabrica", "reportador", borrar_logo="borrador")
    assert resultado.purgados == 1
    assert [e["tenant_id"] for e in eventos.de("borrado_datos")] == [str(t.tenant_id)]


async def test_la_corrida_completa_emite_un_solo_ejecucion_job_ok(eventos, monkeypatch):
    async def purgar(*_a, **_k):
        return _purga(_tenant())

    async def limpiezas(*_a, **_k):
        return ResultadoLimpiezas()

    async def anclar(*_a, **_k):
        return True

    monkeypatch.setattr(proceso, "purgar_tenants_vencidos", purgar)
    monkeypatch.setattr(proceso, "reintentar_limpiezas", limpiezas)
    monkeypatch.setattr(proceso, "anclar_cadenas", anclar)
    resultado = await ejecutar_job_unico(_PoolConCandado(True), "auth", "fabrica", "reportador", borrar_logo="b")
    assert resultado.ok
    [job] = eventos.de("ejecucion_job")
    assert job["resultado"] == "ok" and job["recurso"] == "purga" and job["motivo"] is None
    assert eventos.tipos() == ["borrado_datos", "ejecucion_job"]


async def test_una_corrida_con_un_negocio_fallido_emite_ejecucion_job_fallida(eventos, monkeypatch):
    async def purgar(*_a, **_k):
        return _purga(_tenant("fallido", "delete_logo"))

    async def limpiezas(*_a, **_k):
        return ResultadoLimpiezas()

    async def anclar(*_a, **_k):
        return True

    monkeypatch.setattr(proceso, "purgar_tenants_vencidos", purgar)
    monkeypatch.setattr(proceso, "reintentar_limpiezas", limpiezas)
    monkeypatch.setattr(proceso, "anclar_cadenas", anclar)
    resultado = await ejecutar_job_unico(_PoolConCandado(True), "auth", "fabrica", "reportador", borrar_logo="b")
    assert not resultado.ok
    [job] = eventos.de("ejecucion_job")
    assert job["resultado"] == "fallido" and job["motivo"] == "con_fallos"


async def test_si_el_anclaje_falla_emite_fallo_de_la_base_y_la_corrida_es_fallida(eventos, monkeypatch):
    async def purgar(*_a, **_k):
        return _purga()

    async def limpiezas(*_a, **_k):
        return ResultadoLimpiezas()

    async def anclar(*_a, **_k):
        return False

    monkeypatch.setattr(proceso, "purgar_tenants_vencidos", purgar)
    monkeypatch.setattr(proceso, "reintentar_limpiezas", limpiezas)
    monkeypatch.setattr(proceso, "anclar_cadenas", anclar)
    await ejecutar_job_unico(_PoolConCandado(True), "auth", "fabrica", "reportador", borrar_logo="b")
    assert [(e["evento"], e["motivo"]) for e in eventos.todos()] == [
        ("fallo_integracion", "anclaje_de_cadenas"),
        ("ejecucion_job", "con_fallos"),
    ]


async def test_si_otra_instancia_purga_emite_ejecucion_job_ok_con_su_motivo(eventos):
    resultado = await ejecutar_job_unico(_PoolConCandado(False), "auth", "fabrica", "reportador", borrar_logo="b")
    assert resultado.omitido
    [job] = eventos.todos()
    assert job["evento"] == "ejecucion_job" and job["resultado"] == "ok" and job["motivo"] == "otra_instancia_en_curso"


def test_si_el_job_se_cae_emite_ejecucion_job_fallida_con_el_motivo_caido(eventos, monkeypatch):
    from jobs_purga import __main__ as principal

    async def cae():
        raise ConnectionError("sin base: detalle interno")

    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(principal, "_con_monitor", cae)
    assert principal.main() == 1
    [job] = eventos.todos()
    assert job["evento"] == "ejecucion_job" and job["resultado"] == "fallido" and job["motivo"] == "caido"
    assert "detalle interno" not in str(job)
