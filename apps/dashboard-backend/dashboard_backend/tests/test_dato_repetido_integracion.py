"""Alta y edición rechazadas por un dato repetido, contra Postgres real con el rol `dashboard_service`.

El escenario (negocios A y B con su staff) es el de los tests de clientes. Datos ficticios.
"""

import json
import uuid

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend import gestion_clientes  # noqa: E402
from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes  # noqa: E402
from dashboard_backend.tests.test_clientes_integracion import (  # noqa: E402, F401
    _alta,
    _h,
    _PoolDeUnaConexion,
    dashboard,
    escenario,  # noqa: F811
)

TEL = "+5491155500191"
EMAIL = "repetida@correo.com"


@pytest.fixture
def app(dashboard):  # noqa: F811
    return app_clientes(pool=_PoolDeUnaConexion(dashboard))[0]


async def _rechazos(db, ficha):
    filas = await db.fetch(
        "select actor_type, actor_id, metadata::text as metadata from public.audit_log"
        " where action = 'customer_duplicate_rejected' and entity = 'end_customers' and entity_id = $1::uuid"
        " order by created_at",
        ficha,
    )
    assert all(f["actor_type"] == "staff" and f["actor_id"] is not None for f in filas)
    return [json.loads(f["metadata"]) for f in filas]


async def _fichas(db, escenario):  # noqa: F811
    return await db.fetch(
        "select id, name, phone, email, notas from public.end_customers where tenant_id = $1 order by id",
        escenario["a"],
    )


async def _ficha(app, escenario, **datos):  # noqa: F811
    r = await _alta(app, escenario, **datos)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_el_alta_rechazada_queda_anotada_y_su_clave_se_puede_reintentar(app, db_superuser, escenario):  # noqa: F811
    otra = await _ficha(app, escenario, phone=TEL, name="Ana Prueba")
    clave = str(uuid.uuid4())
    cabeceras = _h(escenario, "completo") | {"Idempotency-Key": clave}
    antes = await _fichas(db_superuser, escenario)
    cuerpo = {"phone": TEL, "name": "Repetida"}

    primera = await http(app).post("/clientes", json=cuerpo, headers=cabeceras)
    segunda = await http(app).post("/clientes", json=cuerpo, headers=cabeceras)

    assert primera.json()["detail"]["codigo"] == "cliente_duplicado", primera.text
    assert (segunda.status_code, segunda.json()) == (primera.status_code, primera.json())
    assert await _rechazos(db_superuser, otra) == [{"campo": "phone"}] * 2
    assert await _fichas(db_superuser, escenario) == antes
    sin_respuesta = await db_superuser.fetchval(
        "select count(*) from public.claves_idempotencia_panel where tenant_id = $1 and clave = $2",
        escenario["a"],
        uuid.UUID(clave),
    )
    assert sin_respuesta == 0
    corregida = await http(app).post("/clientes", json=cuerpo | {"phone": "+5491155500192"}, headers=cabeceras)
    assert corregida.status_code == 201, corregida.text


async def test_la_edicion_rechazada_queda_anotada_sin_cambiar_ningun_otro_dato(app, db_superuser, escenario):  # noqa: F811
    otra = await _ficha(app, escenario, phone=TEL, name="Ana Prueba", email=EMAIL)
    propia = await _ficha(app, escenario, phone="+5491155500193", name="Propia")
    antes = await _fichas(db_superuser, escenario)

    for repetido in ({"phone": TEL}, {"email": EMAIL}):
        cambios = {"name": "No debe quedar", "notas": "Tampoco"} | repetido
        r = await http(app).patch(f"/clientes/{propia}", json=cambios, headers=_h(escenario, "completo"))
        assert (r.status_code, r.json()["detail"]["cliente_id"]) == (409, otra), r.text

    assert await _rechazos(db_superuser, otra) == [{"campo": "phone"}, {"campo": "email"}]
    assert await _fichas(db_superuser, escenario) == antes


async def test_el_choque_con_el_indice_unico_tambien_queda_anotado(app, db_superuser, escenario, monkeypatch):  # noqa: F811
    otra = await _ficha(app, escenario, phone=TEL, name="Ana Prueba", email=EMAIL)
    antes = await _fichas(db_superuser, escenario)

    async def sin_consulta_previa(*_args):
        return None

    # Como en una carrera: la consulta previa no la ve y el choque lo detecta la base al escribir.
    monkeypatch.setattr(gestion_clientes, "_sin_email_repetido", sin_consulta_previa)
    r = await _alta(app, escenario, phone="+5491155500194", name="Carrera", email=EMAIL)

    assert (r.status_code, r.json()["detail"]["cliente_id"]) == (409, otra), r.text
    assert await _rechazos(db_superuser, otra) == [{"campo": "email"}]
    assert await _fichas(db_superuser, escenario) == antes
