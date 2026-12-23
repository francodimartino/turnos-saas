"""El web-backend exige la cabecera secreta de origen (Cloudflare) y solo entonces confía en `CF-Connecting-IP`."""

import dataclasses
import secrets

import pytest
from turnos_proteccion_login import ConfigIp
from turnos_seguridad_http import ConfigOrigen

from web_backend.config import Config, ConfigInvalida
from web_backend.tests.soporte import app_de_prueba, config_prueba, http
from web_backend.tests.test_config_unitario import BASE, entorno

SECRETO_ORIGEN = secrets.token_urlsafe(32)
ORIGEN_ENTORNO = {"ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado", "ORIGEN_CABECERA_SECRETO": SECRETO_ORIGEN}


def test_sin_las_variables_de_origen_no_arranca_ni_en_desarrollo():
    sin = {k: None for k in BASE if k.startswith("ORIGEN_")}
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA"):
        Config.desde_entorno(entorno(**sin))
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA"):
        Config.desde_entorno(entorno(RENDER="true", **sin))


def test_con_las_variables_la_config_queda_activa_y_exige_origen_para_la_ip():
    c = Config.desde_entorno(entorno(**ORIGEN_ENTORNO))
    assert c.origen.activo and c.ip.exigir_origen_verificado is True
    assert SECRETO_ORIGEN not in repr(c)


def test_excepcion_de_desarrollo_desactiva_y_no_rige_en_produccion():
    sin = {"ORIGEN_CABECERA_NOMBRE": None, "ORIGEN_CABECERA_SECRETO": None}
    local = entorno(ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO="1", **sin)
    c = Config.desde_entorno(local)
    assert c.origen.activo is False and c.ip.exigir_origen_verificado is False
    with pytest.raises(ConfigInvalida, match="ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"):
        Config.desde_entorno({**local, "RENDER": "true"})


def _app():
    config = dataclasses.replace(
        config_prueba(),
        origen=ConfigOrigen.desde_entorno(ORIGEN_ENTORNO),
        ip=ConfigIp(header="cf-connecting-ip", exigir_origen_verificado=True),
    )
    return app_de_prueba(config=config)[0]


async def test_la_app_rechaza_sin_cabecera_y_con_incorrecta_y_deja_pasar_con_la_correcta():
    async with http(_app()) as c:
        assert (await c.get("/no-existe")).status_code == 403
        assert (await c.get("/no-existe", headers={"X-Origen-Verificado": "mal"})).status_code == 403
        correcta = await c.get("/no-existe", headers={"X-Origen-Verificado": SECRETO_ORIGEN})
    assert correcta.status_code == 404


async def test_el_403_de_origen_emite_acceso_denegado_con_la_huella_de_la_ip_y_sin_el_secreto():
    from turnos_observabilidad.testing import capturar_eventos

    with capturar_eventos() as capturados:
        async with http(_app()) as c:
            r = await c.get("/no-existe", headers={"X-Origen-Verificado": "mal", "CF-Connecting-IP": "203.0.113.9"})
            ok = await c.get("/no-existe", headers={"X-Origen-Verificado": SECRETO_ORIGEN})
    assert r.status_code == 403 and ok.status_code == 404
    [evento] = capturados.todos()
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == "origen"
    assert evento["motivo"] == "cabecera_incorrecta"
    texto = str(evento)
    assert SECRETO_ORIGEN not in texto and "203.0.113.9" not in texto


async def test_health_queda_exento():
    async with http(_app()) as c:
        r = await c.get("/health")
    assert r.status_code in (200, 503)


async def test_un_pedido_directo_con_ip_falsificada_no_esquiva_el_tope_por_ip():
    """Sin la cabecera secreta el pedido ni llega a las rutas: no hay IP falsificada que contar."""
    async with http(_app()) as c:
        r = await c.post("/acceso/codigo", headers={"CF-Connecting-IP": "9.9.9.9"}, json={})
    assert r.status_code == 403
