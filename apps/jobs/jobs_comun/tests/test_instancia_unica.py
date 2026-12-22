"""Candado de una sola instancia por job: se toma dentro de una transacción abierta durante toda la corrida."""

from contextlib import asynccontextmanager

import pytest

from jobs_comun import clave_candado, instancia_unica


class TransaccionFalsa:
    def __init__(self, eventos):
        self._eventos = eventos

    async def __aenter__(self):
        self._eventos.append("begin")

    async def __aexit__(self, tipo, valor, traza):
        self._eventos.append("rollback" if tipo else "commit")
        return False


class ConexionFalsa:
    def __init__(self, eventos, tomado=True, falla=None):
        self.eventos = eventos
        self.tomado = tomado
        self.falla = falla
        self.sentencias = []

    def transaction(self):
        return TransaccionFalsa(self.eventos)

    async def fetchval(self, sql, *args):
        self.eventos.append("candado")
        self.sentencias.append((sql, args))
        if self.falla:
            raise self.falla
        return self.tomado


class PoolFalso:
    def __init__(self, **kwargs):
        self.eventos = []
        self.conexion = ConexionFalsa(self.eventos, **kwargs)

    @asynccontextmanager
    async def acquire(self):
        self.eventos.append("acquire")
        try:
            yield self.conexion
        finally:
            self.eventos.append("release")


async def test_toma_el_candado_de_transaccion_con_la_clave_del_job_y_lo_conserva_mientras_corre_el_bloque():
    pool = PoolFalso()
    async with instancia_unica(pool, "un-job") as tomado:
        assert tomado is True
        assert pool.eventos == ["acquire", "begin", "candado"]  # el bloque corre con la transacción abierta
    assert pool.eventos[-3:] == ["candado", "commit", "release"]
    ((sql, args),) = pool.conexion.sentencias
    assert "pg_try_advisory_xact_lock" in sql and "pg_advisory_lock" not in sql.replace("pg_try_advisory_xact_lock", "")
    assert args == (clave_candado("un-job"),)


async def test_dos_jobs_distintos_no_comparten_la_clave_y_la_clave_es_estable():
    assert clave_candado("a") != clave_candado("b")
    assert clave_candado("a") == clave_candado("a")


async def test_si_otra_instancia_lo_tiene_devuelve_false_y_no_espera():
    pool = PoolFalso(tomado=False)
    async with instancia_unica(pool, "un-job") as tomado:
        assert tomado is False
    assert pool.eventos == ["acquire", "begin", "candado", "commit", "release"]


async def test_un_resultado_nulo_del_candado_cuenta_como_no_tomado():
    pool = PoolFalso(tomado=None)
    async with instancia_unica(pool, "un-job") as tomado:
        assert tomado is False


async def test_si_el_bloque_falla_la_transaccion_se_deshace_y_la_conexion_se_devuelve():
    pool = PoolFalso()
    with pytest.raises(RuntimeError, match="boom"):
        async with instancia_unica(pool, "un-job"):
            raise RuntimeError("boom")
    assert pool.eventos[-2:] == ["rollback", "release"]


async def test_si_falla_tomar_el_candado_el_error_sube_y_la_conexion_se_devuelve():
    pool = PoolFalso(falla=ConnectionError("sin base"))
    with pytest.raises(ConnectionError):
        async with instancia_unica(pool, "un-job"):
            pytest.fail("no tiene que correr sin saber si el candado se tomó")
    assert pool.eventos[-2:] == ["rollback", "release"]
