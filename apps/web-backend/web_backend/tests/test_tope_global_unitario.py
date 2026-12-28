"""Tope general de pedidos de código por email, sumando todos los negocios: cada camino, cada borde y la configuración.

La base es el doble en memoria de `soporte_acceso`; el conteo y el registro reales (la función de la base, sus
privilegios, el vencimiento y los locks con conexiones distintas) están en `test_integracion_acceso` y en pgTAP.
"""

import json
import logging

import pytest
from turnos_config import ConfigInvalida
from turnos_email import ErrorEmail

from web_backend import acceso, config, consultas_acceso, rutas_acceso
from web_backend.config import Config
from web_backend.tests.soporte import CLAVE_HMAC, TENANT_A, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import EMAIL, EMAIL_NORMALIZADO, IP, _pedidos, _pedir
from web_backend.tests.test_config_unitario import entorno

ANA = "ana@ejemplo.test"


def _globales(pool) -> list[dict]:
    return pool.conn.acceso.globales_de_email()


def _config_de_dos_negocios(total: int = 6):
    """Hasta 5 por email y por negocio y `total` entre los dos negocios de la prueba (sol y luna)."""
    return config_prueba(limite_codigos_por_email=min(5, total), limite_codigos_por_email_total=total)


# --- El tope suma los negocios --------------------------------------------------------------------------------------


async def test_el_defecto_es_diez_y_cada_pedido_admitido_se_anota_con_un_hash_sin_negocio():
    assert config_prueba().limite_codigos_por_email_total == 10
    app, pool = app_de_prueba()
    assert (await _pedir(http(app), email=ANA)).status_code == 202
    assert [p["email_hash"] for p in _globales(pool)] == [
        acceso.hash_email_global(CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora()))
    ]


async def test_el_ultimo_pedido_dentro_del_tope_pasa_y_el_siguiente_da_429_aunque_el_negocio_tenga_lugar():
    app, pool = app_de_prueba(config=_config_de_dos_negocios(6))
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 5, email=ANA)] == [202] * 5  # tope del negocio sol
    assert (await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.50")).status_code == 202  # el sexto, el borde
    r = await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.51")  # luna solo lleva uno: el tope general
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    assert len(app.state.cliente_email.enviados) == 6 and len(pool.conn.acceso.codigos) == 6


async def test_la_respuesta_del_tope_general_es_la_misma_que_la_de_los_topes_por_negocio():
    app, _ = app_de_prueba(config=_config_de_dos_negocios(6))
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    por_negocio = await _pedir(cliente, email=ANA, ip="192.0.2.50")
    await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.50")
    general = await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.51")
    assert por_negocio.status_code == general.status_code == 429
    assert por_negocio.json() == general.json()
    for r in (por_negocio, general):
        assert not any(c.isdigit() for c in r.text)  # ni el contador, ni el tope, ni la espera


async def test_la_espera_es_lo_que_falta_para_que_termine_el_periodo_de_quince_minutos():
    app, _ = app_de_prueba(config=_config_de_dos_negocios(2))
    cliente = http(app)
    await _pedir(cliente, email=ANA, ip="192.0.2.1")
    await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.2")
    r = await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.3")
    assert r.status_code == 429 and int(r.headers["retry-after"]) == 800  # el reloj de prueba está a 100 s del inicio


async def test_los_pedidos_de_mas_de_una_hora_no_cuentan_y_se_podan():
    app, pool = app_de_prueba(config=_config_de_dos_negocios(2))
    cliente = http(app)
    await _pedir(cliente, email=ANA, ip="192.0.2.1")
    await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.2")
    for fila in _globales(pool):
        fila["edad_seg"] = 3601
    assert (await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.3")).status_code == 202
    assert len(_globales(pool)) == 1  # los dos vencidos se borraron


async def test_otro_email_no_comparte_el_tope_general():
    app, _ = app_de_prueba(config=_config_de_dos_negocios(1))
    cliente = http(app)
    assert (await _pedir(cliente, email=ANA)).status_code == 202
    assert (await _pedir(cliente, email=ANA, ip="192.0.2.9", slug="luna")).status_code == 429
    assert (await _pedir(cliente, email="beto@ejemplo.test", ip="192.0.2.9", slug="luna")).status_code == 202


async def test_el_mismo_email_con_otra_forma_de_escribirlo_cuenta_igual():
    app, _ = app_de_prueba(config=_config_de_dos_negocios(1))
    cliente = http(app)
    assert (await _pedir(cliente, email=ANA)).status_code == 202
    assert (await _pedir(cliente, email=f"  {ANA.upper()} ", ip="192.0.2.9", slug="luna")).status_code == 429


# --- Un rechazo por cualquier tope no cuenta en ninguno --------------------------------------------------------------


async def test_un_pedido_rechazado_por_el_tope_del_negocio_no_cuenta_en_el_general():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    for _ in range(3):
        assert (await _pedir(cliente, email=ANA, ip="192.0.2.50")).status_code == 429
    assert len(_globales(pool)) == 5


async def test_un_pedido_rechazado_por_el_tope_de_ip_no_cuenta_en_el_general():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 20, ip="192.0.2.5")
    antes = len(_globales(pool))
    assert (await _pedir(cliente, email=ANA, ip="192.0.2.5")).status_code == 429
    assert len(_globales(pool)) == antes
    assert acceso.hash_email_global(CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora())) not in [
        p["email_hash"] for p in _globales(pool)
    ]


async def test_un_pedido_rechazado_por_el_tope_general_no_cuenta_en_el_del_negocio_ni_en_el_de_ip_ni_audita():
    app, pool = app_de_prueba(config=_config_de_dos_negocios(1))
    cliente = http(app)
    await _pedir(cliente, email=ANA, ip="192.0.2.1")
    auditadas = len(pool.conn.acceso.auditoria)
    for _ in range(3):
        assert (await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.2")).status_code == 429
    assert [c["tenant_id"] for c in pool.conn.acceso.codigos] == [TENANT_A]
    assert len(pool.conn.acceso.auditoria) == auditadas and len(_globales(pool)) == 1
    assert len(app.state.cliente_email.enviados) == 1


async def test_los_topes_por_negocio_y_por_ip_siguen_igual_con_el_general_holgado():
    app, _ = app_de_prueba()
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 5, email=ANA)] == [202] * 5
    assert (await _pedir(cliente, email=ANA, ip="192.0.2.50")).status_code == 429  # 5 por email y negocio
    assert [r.status_code for r in await _pedidos(cliente, 20, ip="192.0.2.7")] == [202] * 20
    assert (await _pedir(cliente, email="nuevo@ejemplo.test", ip="192.0.2.7")).status_code == 429  # 20 por IP


async def test_si_el_envio_falla_el_pedido_igual_cuenta_en_el_general():
    app, pool = app_de_prueba(config=_config_de_dos_negocios(2))
    cliente = http(app)
    app.state.cliente_email.error = ErrorEmail(estado_http=500)
    assert (await _pedir(cliente, email=ANA)).status_code == 503
    assert len(_globales(pool)) == 1 and len(pool.conn.acceso.codigos) == 1


# --- Orden de los locks y de los conteos -----------------------------------------------------------------------------


async def test_el_tope_general_se_consulta_despues_de_los_dos_locks_y_de_los_dos_conteos_del_negocio():
    app, pool = app_de_prueba()
    await _pedir(http(app))
    assert pool.conn.acceso.orden == ["lock", "lock", "conteo", "conteo", "conteo_global", "conteo_global"]


async def test_con_ip_desconocida_el_general_igual_se_consulta_al_final(monkeypatch):
    monkeypatch.setattr(rutas_acceso, "ip_real", lambda *_: acceso.IP_DESCONOCIDA)
    app, pool = app_de_prueba()
    await _pedir(http(app))
    assert pool.conn.acceso.orden == ["lock", "conteo", "conteo_global", "conteo_global"]


def test_el_hash_general_lleva_dominio_propio_sin_negocio_y_depende_de_la_clave():
    h = acceso.hash_email_global(CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora()))
    assert len(h) == 64 and h == acceso.hash_email_global(CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora()))
    assert h != acceso.hash_email_global("otra-clave-" + CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora()))
    assert h != acceso.hash_email(CLAVE_HMAC, TENANT_A, ANA)  # no coincide con el de `codigos_web`
    assert h != acceso.hash_ip(CLAVE_HMAC, TENANT_A, ANA)
    assert ANA not in h


def test_la_sentencia_llama_solo_a_la_funcion_y_no_toca_la_tabla():
    sql = consultas_acceso.SQL_TOPE_GLOBAL_EMAIL
    assert "public.registrar_pedido_codigo_global($1, $2)" in sql and "pedidos_codigo_web_global" not in sql


# --- Lo que no se filtra ---------------------------------------------------------------------------------------------


async def test_ni_el_email_ni_el_hash_ni_la_ip_aparecen_en_los_logs_ni_en_el_cuerpo_del_429(caplog):
    caplog.set_level(logging.DEBUG)
    app, _ = app_de_prueba(config=_config_de_dos_negocios(1))
    cliente = http(app)
    await _pedir(cliente)
    r = await _pedir(cliente, slug="luna")
    assert r.status_code == 429
    registro = "\n".join(f"{x.getMessage()} {x.__dict__.get('extra', '')}" for x in caplog.records)
    secretos = (
        EMAIL,
        EMAIL_NORMALIZADO,
        IP,
        acceso.hash_email_global(CLAVE_HMAC, EMAIL_NORMALIZADO, acceso.periodo_de(acceso._ahora())),
        acceso.hash_email(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO),
    )
    for secreto in secretos:
        assert secreto not in registro and secreto not in json.dumps(r.json())


# --- Configuración ---------------------------------------------------------------------------------------------------


def test_el_tope_general_tiene_defecto_diez_y_se_configura_por_variable_de_entorno():
    assert Config.desde_entorno(entorno()).limite_codigos_por_email_total == 10
    c = Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_TOTAL_HORA="25"))
    assert c.limite_codigos_por_email_total == 25


@pytest.mark.parametrize("valor", ["abc", "0", "-2", "1.5", "1001"])
def test_un_tope_general_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="CODIGOS_LIMITE_EMAIL_TOTAL_HORA"):
        Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_TOTAL_HORA=valor))


def test_el_tope_general_igual_al_del_negocio_es_valido_y_uno_menor_impide_arrancar():
    c = Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_HORA="7", CODIGOS_LIMITE_EMAIL_TOTAL_HORA="7"))
    assert (c.limite_codigos_por_email, c.limite_codigos_por_email_total) == (7, 7)
    with pytest.raises(ConfigInvalida, match="CODIGOS_LIMITE_EMAIL_TOTAL_HORA.*CODIGOS_LIMITE_EMAIL_HORA"):
        Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_HORA="7", CODIGOS_LIMITE_EMAIL_TOTAL_HORA="6"))


def test_subir_solo_el_tope_del_negocio_por_encima_del_general_por_defecto_impide_arrancar():
    with pytest.raises(ConfigInvalida, match="CODIGOS_LIMITE_EMAIL_TOTAL_HORA"):
        Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_HORA="11"))


@pytest.mark.parametrize("por_email, total", [(5, 4), (11, 10), (1, 0), (1, config.LIMITE_CODIGOS_MAXIMO + 1)])
def test_construir_a_mano_una_configuracion_con_un_general_invalido_tambien_falla(por_email, total):
    with pytest.raises(ConfigInvalida):
        config_prueba(limite_codigos_por_email=por_email, limite_codigos_por_email_total=total)
