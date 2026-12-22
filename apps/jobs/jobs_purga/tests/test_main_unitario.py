"""`python -m jobs_purga`: el cliente de Storage se cierra aunque falle el arranque posterior."""

import pytest

from jobs_purga import __main__ as principal


class _Borrador:
    def __init__(self):
        self.cerrado = False

    async def cerrar(self):
        self.cerrado = True


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setenv("PURGE_DATABASE_URL", "postgresql://purge@localhost/db?sslmode=require")
    monkeypatch.setattr(principal, "config_google_desde_entorno", lambda: None)
    monkeypatch.setattr(principal.SupabaseAuthAdmin, "desde_entorno", classmethod(lambda cls, env: object()))
    borrador = _Borrador()
    monkeypatch.setattr(principal, "borrador_desde_entorno", lambda env: borrador)
    return borrador


async def test_si_falla_crear_el_pool_se_cierra_el_cliente_de_storage(entorno, monkeypatch):
    async def pool_roto(*args, **kwargs):
        raise ConnectionError("sin base")

    monkeypatch.setattr(principal, "crear_pool", pool_roto)
    with pytest.raises(ConnectionError):
        await principal._correr()
    assert entorno.cerrado is True


async def test_si_el_job_falla_se_cierra_el_pool_y_el_cliente_de_storage(entorno, monkeypatch):
    class Pool:
        cerrado = False

        async def close(self):
            Pool.cerrado = True

    async def crear(*args, **kwargs):
        return Pool()

    async def job_roto(*args, **kwargs):
        raise RuntimeError("falla")

    monkeypatch.setattr(principal, "crear_pool", crear)
    monkeypatch.setattr(principal, "ejecutar_job_unico", job_roto)
    monkeypatch.setattr(principal.ConfigReintento, "desde_entorno", classmethod(lambda cls, env: None))
    with pytest.raises(RuntimeError):
        await principal._correr()
    assert entorno.cerrado is True and Pool.cerrado is True
