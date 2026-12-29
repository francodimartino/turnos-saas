"""`apariciones`: la comprobación de que un número no se filtró, sin falsos positivos por ids aleatorios. La usan los
tests de auditoría y de eventos de los dos paneles."""

import datetime
import uuid

import pytest

from turnos_observabilidad.testing import apariciones

CON_217 = uuid.UUID("a1b2c3d4-0217-4217-a217-f4bf6c7f217d")


@pytest.mark.parametrize(
    "argumento",
    [
        '{"claves": ["x"], "valor": 217}',
        '{"a": {"b": ["de 90 a 217 dias"]}}',
        '{"217": 1}',
        {"claves": [217]},
        "quedó en 217",
        "[filtrado] 217",
        "20261217",
        217,
    ],
)
def test_una_fuga_del_valor_se_detecta(argumento):
    assert apariciones("217", ("settings_updated", uuid.uuid4(), argumento))


def test_los_identificadores_y_las_marcas_de_tiempo_no_cuentan_como_fuga():
    datos = (
        CON_217,
        str(CON_217),
        "217" + "a" * 61,
        "2026-12-29T10:21:07.000217+00:00",
        datetime.datetime(2026, 12, 29, 10, 21, 7, 217, tzinfo=datetime.timezone.utc),  # noqa: UP017
        f'{{"id": "{CON_217}"}}',
    )
    assert apariciones("217", datos) == []
