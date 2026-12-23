"""El admin-backend exige la cabecera secreta de origen (Cloudflare) y solo entonces confía en `CF-Connecting-IP`."""

import dataclasses
import secrets

import pytest
from platform_auth import VerificadorJWT
from turnos_proteccion_login import ConfigIp
from turnos_seguridad_http import ConfigOrigen

from admin_backend.app import crear_app
from admin_backend.config import Config, ConfigInvalida
from admin_backend.tests.soporte import AUD, SECRETO, AuthAdminFalso, PoolFalso, config_prueba, http
from admin_backend.tests.test_config_unitario import BASE

SECRETO_ORIGEN = secrets.token_urlsafe(32)
ORIGEN_ENTORNO = {"ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado", "ORIGEN_CABECERA_SECRETO": SECRETO_ORIGEN}


def _sin_origen():
    return {k: v for k, v in BASE.items() if not k.startswith("ORIGEN_")}


def test_sin_las_variables_de_origen_no_arranca_ni_en_desarrollo():
    entorno = _sin_origen()
    entorno.pop("ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO", None)
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA"):
        Config.desde_entorno(entorno)
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA"):
        Config.desde_entorno({**entorno, "RENDER": "true"})


def test_con_las_variables_la_config_queda_activa_y_exige_origen_para_la_ip():
    c = Config.desde_entorno({**_sin_origen(), **ORIGEN_ENTORNO, "LOGIN_IP_HEADER": "CF-Connecting-IP"})
    assert c.origen.activo and c.config_ip.exigir_origen_verificado is True
    assert SECRETO_ORIGEN not in repr(c)


def test_excepcion_de_desarrollo_desactiva_y_no_rige_en_produccion():
    entorno = {**_sin_origen(), "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1"}
    assert Config.desde_entorno(entorno).origen.activo is False
    with pytest.raises(ConfigInvalida, match="ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"):
        Config.desde_entorno({**entorno, "RENDER": "true"})


def _app():
    config = dataclasses.replace(
        config_prueba(),
        origen=ConfigOrigen.desde_entorno(ORIGEN_ENTORNO),
        config_ip=ConfigIp(header="cf-connecting-ip", exigir_origen_verificado=True),
    )
    return crear_app(
        config,
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=PoolFalso(),
        pool_readonly=PoolFalso(),
        cliente_auth_admin=AuthAdminFalso(),
        configurar_observabilidad=False,
    )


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
    assert r.status_code != 403
