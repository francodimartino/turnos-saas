"""La poda de `inbound_messages` dentro de la corrida del job de purga: se llama aunque no haya negocios para purgar,
su falla no corta el resto de la corrida (y la deja fallida) y la cantidad borrada queda en el log."""

import json
from contextlib import asynccontextmanager

from platform_admin import ResultadoPurga
from platform_tenancy.testing import TransaccionPorExecute

from jobs_purga import __main__ as principal
from jobs_purga import proceso
from jobs_purga.proceso import ResultadoJob, ejecutar_job, exit_code
from jobs_purga.reintento_calendar import ResultadoLimpiezas


class _Reportador:
    def __init__(self):
        self.pasos: list[str] = []

    def capturar_excepcion(self, exc, **contexto):
        self.pasos.append(contexto["paso"])

    def capturar_mensaje(self, mensaje, **contexto):
        raise AssertionError("no hay negocios atrasados")


class _SinNegociosVencidos(TransaccionPorExecute):
    """Una conexión de `purge_job` en una base sin negocios para purgar."""

    def __init__(self, falla_poda):
        self.falla_poda = falla_poda
        self.podas = 0

    async def execute(self, sql, *args):
        return "OK"

    async def fetch(self, sql, *args):
        assert "list_tenants_due_for_purge" in sql
        return []

    async def fetchval(self, sql, *args):
        assert sql == "select public.prune_inbound_messages()"
        self.podas += 1
        if self.falla_poda:
            raise RuntimeError("base caída")
        return 3


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


async def _correr(monkeypatch, *, falla_poda):
    pasos = []

    async def limpiezas(*args, **kwargs):
        pasos.append("limpiezas")
        return ResultadoLimpiezas()

    async def anclar(*args, **kwargs):
        pasos.append("anclaje")
        return True

    monkeypatch.setattr(proceso, "reintentar_limpiezas", limpiezas)
    monkeypatch.setattr(proceso, "anclar_cadenas", anclar)
    conn, reportador = _SinNegociosVencidos(falla_poda), _Reportador()
    resultado = await ejecutar_job(_Pool(conn), None, None, reportador, borrar_logo=None)
    return resultado, conn, reportador, pasos


async def test_el_job_poda_los_mensajes_entrantes_sin_negocios_para_purgar(monkeypatch):
    resultado, conn, reportador, pasos = await _correr(monkeypatch, falla_poda=False)

    assert conn.podas == 1 and resultado.purga.mensajes_podados == 3
    assert reportador.pasos == [] and pasos == ["limpiezas", "anclaje"] and exit_code(resultado) == 0


async def test_si_falla_la_poda_el_resto_de_la_corrida_sigue_y_el_job_sale_con_error(monkeypatch):
    resultado, conn, reportador, pasos = await _correr(monkeypatch, falla_poda=True)

    assert conn.podas == 1 and resultado.purga.mensajes_podados is None
    assert reportador.pasos == ["prune_inbound_messages"] and pasos == ["limpiezas", "anclaje"]
    assert exit_code(resultado) == 1


def test_el_log_de_la_corrida_dice_cuantos_mensajes_entrantes_borro(monkeypatch, capsys):
    async def corrida():
        return ResultadoJob(ResultadoPurga((), mensajes_podados=3), ResultadoLimpiezas())

    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(principal, "_con_monitor", corrida)

    assert principal.main() == 0

    lineas = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    [terminada] = [x for x in lineas if x["message"] == "purga_terminada"]
    assert terminada["mensajes_podados"] == 3
