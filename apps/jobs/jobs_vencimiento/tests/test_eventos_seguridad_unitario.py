"""Eventos de seguridad del job de vencimiento: una `ejecucion_job` por corrida, con su resultado y sin datos."""

import logging
import uuid

import pytest
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from jobs_vencimiento import ejecutar_unico
from jobs_vencimiento.__main__ import main
from jobs_vencimiento.tests.test_proceso_unitario import BaseConCandado, Reportes, fila


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


async def test_una_corrida_limpia_emite_un_solo_ejecucion_job_ok(eventos):
    base = BaseConCandado(vencidos=[fila(uuid.uuid4())])
    r = await ejecutar_unico(base, reportar=Reportes())
    assert r.ok
    [evento] = eventos.todos()
    assert evento["evento"] == "ejecucion_job" and evento["resultado"] == "ok" and evento["recurso"] == "vencimiento"
    assert evento["motivo"] is None and evento["actor_id"] is None and evento["tenant_id"] is None
    sin_datos_personales(evento)


async def test_una_corrida_sin_nada_que_vencer_tambien_deja_su_evento(eventos):
    await ejecutar_unico(BaseConCandado(), reportar=Reportes())
    assert eventos.tipos() == ["ejecucion_job"]


async def test_una_corrida_con_fallos_emite_ejecucion_job_fallida(eventos):
    base = BaseConCandado(vencidos=[fila(uuid.uuid4())], fallan={"select public.prune_bot_sessions()"})
    r = await ejecutar_unico(base, reportar=Reportes())
    assert not r.ok
    [evento] = eventos.todos()
    assert evento["resultado"] == "fallido" and evento["motivo"] == "con_fallos"


async def test_si_otra_instancia_corre_emite_ejecucion_job_ok_con_su_motivo(eventos):
    base = BaseConCandado(vencidos=[fila(uuid.uuid4())], candado_libre=False)
    r = await ejecutar_unico(base, reportar=Reportes())
    assert r.omitida
    [evento] = eventos.todos()
    assert evento["resultado"] == "ok" and evento["motivo"] == "otra_instancia_en_curso"


async def test_los_datos_del_cliente_de_un_fallo_no_llegan_al_evento(eventos):
    base = BaseConCandado(vencidos=[fila(uuid.uuid4())], fallan={"select public.prune_notification_outbox($1)"})
    await ejecutar_unico(base, reportar=Reportes())
    assert "5491155550001" not in str(eventos.todos())


def test_si_el_job_se_cae_emite_ejecucion_job_fallida_con_el_motivo_caido(eventos, monkeypatch, caplog):
    monkeypatch.setenv("SCHEDULER_DATABASE_URL", "postgresql://scheduler_job@localhost/db?sslmode=require")
    monkeypatch.delenv("SENTRY_DSN", raising=False)

    async def cae(*_a, **_k):
        raise ConnectionError("sin base: detalle interno")

    monkeypatch.setattr("jobs_vencimiento.__main__.ejecutar_con_monitor_vencimiento", cae)
    with caplog.at_level(logging.ERROR):
        assert main() == 1
    [evento] = eventos.todos()
    assert evento["evento"] == "ejecucion_job" and evento["resultado"] == "fallido" and evento["motivo"] == "caido"
    assert "detalle interno" not in str(evento)


def test_la_configuracion_ausente_no_emite_eventos(eventos, monkeypatch):
    monkeypatch.delenv("SCHEDULER_DATABASE_URL", raising=False)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert main() == 1
    assert eventos.todos() == []
