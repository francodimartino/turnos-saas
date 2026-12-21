"""GET /integraciones/calendar-sin-uso: HTTP <-> dominio, sin base real."""

import datetime
import uuid

import platform_admin as pa
import pytest

from admin_backend.tests.soporte import app_de_prueba, bearer, http

RUTA = "/integraciones/calendar-sin-uso"
AHORA = datetime.datetime(2026, 6, 1, 12, 0, tzinfo=datetime.timezone.utc)  # noqa: UP017


def _integracion(dias=120):
    return pa.IntegracionSinUso(
        integration_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        professional_id=uuid.uuid4(),
        ultimo_uso=AHORA - datetime.timedelta(days=dias),
        dias_sin_uso=dias,
    )


async def test_lista_con_actor_verificado_y_sin_exponer_credenciales(monkeypatch):
    visto = {}

    async def listar(pool, **kw):
        visto.update(kw)
        return [_integracion(120)]

    monkeypatch.setattr(pa, "listar_integraciones_de_calendario_sin_uso", listar)
    app, _, _ = app_de_prueba()
    admin_id = uuid.uuid4()
    async with http(app) as c:
        r = await c.get(f"{RUTA}?dias=45&limit=10", headers=bearer(user_id=admin_id))
    assert r.status_code == 200
    cuerpo = r.json()
    assert set(cuerpo[0]) == {"integration_id", "tenant_id", "professional_id", "ultimo_uso", "dias_sin_uso"}
    assert cuerpo[0]["dias_sin_uso"] == 120
    assert visto["actor_id"] == admin_id and visto["dias"] == 45 and visto["limit"] == 10


async def test_valores_por_defecto_90_dias_y_200_filas(monkeypatch):
    visto = {}

    async def listar(pool, **kw):
        visto.update(kw)
        return []

    monkeypatch.setattr(pa, "listar_integraciones_de_calendario_sin_uso", listar)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.get(RUTA, headers=bearer())
    assert r.status_code == 200 and r.json() == []
    assert visto["dias"] == 90 and visto["limit"] == 200


@pytest.mark.parametrize(
    "consulta",
    [
        "dias=0",
        "dias=-3",
        "dias=3651",
        "dias=abc",
        "dias=1.5",
        "dias=",
        "dias=1e2",
        "dias=%20",
        "limit=0",
        "limit=501",
        "limit=x",
        "limit=",
    ],
)
async def test_parametros_invalidos_son_422_con_codigo_y_nunca_500(consulta):
    app, _, pool = app_de_prueba()
    async with http(app) as c:
        r = await c.get(f"{RUTA}?{consulta}", headers=bearer())
    assert r.status_code == 422
    assert r.json()["detail"]["codigo"] == "datos_invalidos"
    assert r.json()["detail"]["mensaje"]


async def test_un_dato_invalido_del_dominio_es_422(monkeypatch):
    async def listar(pool, **kw):
        raise pa.DatosInvalidos("dias inválido")

    monkeypatch.setattr(pa, "listar_integraciones_de_calendario_sin_uso", listar)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.get(RUTA, headers=bearer())
    assert r.status_code == 422


async def test_exige_sesion_de_platform_admin_con_aal2():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        sin_token = await c.get(RUTA)
        no_admin = await c.get(RUTA, headers=bearer(is_platform_admin=False))
        aal1 = await c.get(RUTA, headers=bearer(aal="aal1"))
    assert sin_token.status_code in (401, 403)
    assert no_admin.status_code in (401, 403)
    assert aal1.status_code in (401, 403)


async def test_no_acepta_escrituras():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(RUTA, headers=bearer(), json={})
    assert r.status_code in (403, 405)


class _PoolQueFalla:
    def __init__(self, error):
        self._error = error

    def acquire(self):
        raise self._error


def _errores_de_base():
    asyncpg = pytest.importorskip("asyncpg")
    return [
        OSError("red caida"),
        ConnectionRefusedError("rechazada"),
        ConnectionResetError("cortada"),
        asyncpg.InterfaceError("conexion cerrada"),
        asyncpg.CannotConnectNowError("arrancando"),
        asyncpg.PostgresConnectionError("se cayo"),
        asyncpg.AdminShutdownError("apagando"),
        asyncpg.CrashShutdownError("crash"),
        asyncpg.TooManyConnectionsError("demasiadas"),
        asyncpg.QueryCanceledError("cancelada"),
        asyncpg.DiskFullError("disco lleno"),
    ]


@pytest.mark.parametrize("indice", range(11))
async def test_base_caida_o_conexion_cortada_es_503_con_codigo_estable_y_sin_detalle(indice):
    error = _errores_de_base()[indice]
    app, _, _ = app_de_prueba(pool=_PoolQueFalla(error))
    async with http(app) as c:
        r = await c.get(RUTA, headers=bearer())
    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "base_no_disponible"
    assert r.headers["retry-after"] == "5"
    for detalle in ("caida", "rechazada", "cortada", "apagando", "crash", "demasiadas", "cancelada", "disco"):
        assert detalle not in r.text


@pytest.mark.parametrize(
    "nombre", ["ReadOnlySQLTransactionError", "InsufficientPrivilegeError", "UniqueViolationError"]
)
async def test_un_error_de_base_que_no_es_de_disponibilidad_sigue_siendo_un_defecto_visible(nombre):
    asyncpg = pytest.importorskip("asyncpg")
    error = getattr(asyncpg, nombre)("detalle")
    app, _, _ = app_de_prueba(pool=_PoolQueFalla(error))
    async with http(app) as c:
        r = await c.get(RUTA, headers=bearer())
    assert r.status_code == 500 and "detalle" not in r.text


async def test_el_timeout_del_pool_sigue_siendo_servicio_ocupado():
    app, _, _ = app_de_prueba(pool=_PoolQueFalla(TimeoutError()))
    async with http(app) as c:
        r = await c.get(RUTA, headers=bearer())
    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "servicio_ocupado"
