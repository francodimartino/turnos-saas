"""Leer el token de acceso: una integración inexistente no es lo mismo que una base que falló un momento."""

import uuid

import pytest
from platform_secrets import AccesoSecretoDenegado, ErrorSecretos, ErrorSecretosTransitorio

from platform_calendar import ErrorCalendar, ErrorConexionEliminada, ErrorLecturaIntegracion, crear_calendario


class _AlmacenQueFalla:
    """Almacén cuyo `obtener` levanta lo que se le indique."""

    def __init__(self, error):
        self._error = error

    async def obtener(self, integration_id):
        raise self._error


async def _leer(config, google, error):
    servicio = crear_calendario(config, _AlmacenQueFalla(error), google.cliente())
    return await servicio.token_de_acceso(uuid.uuid4())


async def test_una_integracion_inexistente_es_conexion_eliminada(config, google):
    with pytest.raises(ErrorConexionEliminada):
        await _leer(config, google, AccesoSecretoDenegado("no disponible"))


@pytest.mark.parametrize("error", [ErrorSecretosTransitorio("base caída"), ErrorSecretos("error de secrets")])
async def test_un_error_de_la_base_no_se_confunde_con_una_integracion_inexistente(config, google, error):
    with pytest.raises(ErrorLecturaIntegracion) as exc:
        await _leer(config, google, error)
    assert not isinstance(exc.value, ErrorConexionEliminada) and isinstance(exc.value, ErrorCalendar)
    assert exc.value.__cause__ is None
    assert google.pedidos == []


async def test_un_error_de_la_base_no_deja_nada_en_la_cache(config, google):
    cache: dict = {}
    servicio = crear_calendario(
        config, _AlmacenQueFalla(ErrorSecretosTransitorio("base caída")), google.cliente(), cache_tokens=cache
    )
    with pytest.raises(ErrorLecturaIntegracion):
        await servicio.token_de_acceso(uuid.uuid4())
    assert cache == {}
