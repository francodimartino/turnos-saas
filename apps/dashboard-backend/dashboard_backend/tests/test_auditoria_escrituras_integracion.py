"""Toda escritura del panel deja auditoría en su propio negocio, contra Postgres real con el rol `dashboard_service`.

Una misma cuenta en dos negocios, con B activo: cada caso de `soporte_auditoria_escrituras` deja sus filas en el
`audit_log` de B y ninguna en los demás. Las excepciones son los cambios de la cuenta (quedan en cada negocio de ella)
y aceptar una invitación (queda en el negocio que invitó).
"""

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte_auditoria_escrituras import CASOS, Escritura, coincide  # noqa: E402
from dashboard_backend.tests.soporte_multi_negocio import (  # noqa: E402
    Panel,
    audit_log_de,
    cadena_rota,
    negocios_de_prueba,
)


@pytest.fixture
async def escenario(db_superuser):
    async with negocios_de_prueba(db_superuser) as datos:
        yield datos


@pytest.fixture
async def escritura(conectar_como, db_superuser, escenario):
    preparada = Escritura(Panel(db_superuser, await conectar_como("dashboard_service"), escenario))
    yield preparada
    await preparada.cerrar()


async def _auditoria(db, escenario) -> dict[str, list]:
    return {letra: await audit_log_de(db, escenario[letra]) for letra in "abc"}


@pytest.mark.parametrize(("metodo", "plantilla"), sorted(CASOS), ids=[f"{m} {r}" for m, r in sorted(CASOS)])
async def test_la_escritura_queda_auditada_solo_donde_corresponde(
    metodo, plantilla, escritura, escenario, db_superuser
):
    caso = CASOS[(metodo, plantilla)]
    enviar = await caso.preparar(escritura)
    antes = await _auditoria(db_superuser, escenario)
    escritura.pedidos.clear()

    respuesta = await enviar()

    assert respuesta.is_success, respuesta.text
    assert any(m == metodo and coincide(plantilla, r) for m, r in escritura.pedidos), escritura.pedidos
    despues = await _auditoria(db_superuser, escenario)
    personales = [*escenario["correo"].values(), "@prueba.invalid", "+549"]
    for letra in "abc":
        assert despues[letra][: len(antes[letra])] == antes[letra], letra
        nuevas = despues[letra][len(antes[letra]) :]
        esperadas = caso.acciones if letra in caso.destinos else ()
        assert sorted(f["action"] for f in nuevas) == sorted(esperadas), letra
        for fila in nuevas:
            assert fila["actor_id"] == escenario["cuenta"]["ella"], (letra, fila["action"])
            assert not [p for p in personales if p in str(fila["metadata"])], (letra, fila["action"])
        assert await cadena_rota(db_superuser, escenario[letra]) is None, letra
