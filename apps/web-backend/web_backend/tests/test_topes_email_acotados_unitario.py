"""Los topes por email cuentan en 15 minutos, y un tope del servicio protege la cuota del enviador.

Los topes por email (en un negocio y sumando negocios) cuentan en ventanas de 15 minutos. Es la ventana del tope, no un
máximo del bloqueo: mientras sigan los pedidos a nombre de otra persona, esa persona no recibe códigos nuevos. El tope
del servicio cuenta todos los códigos pedidos en la hora, sea cual sea el email; los avisos de turnos no pasan por él.
La base es el doble en memoria de `soporte_acceso`.
"""

import pytest
from turnos_config import ConfigInvalida

from web_backend import acceso, rutas_acceso
from web_backend.config import Config
from web_backend.tests.soporte import CLAVE_HMAC, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import _pedidos, _pedir
from web_backend.tests.test_config_unitario import entorno

ANA = "ana@ejemplo.test"
VENTANA_EMAIL = 15 * 60


# --- Ventana del tope por email: 15 minutos -------------------------------------------------------------------------


async def test_sin_pedidos_nuevos_los_ajenos_dejan_de_contar_a_los_quince_minutos():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 5, email=ANA)] == [202] * 5  # el atacante, desde varias IP
    bloqueada = await _pedir(cliente, email=ANA, ip="203.0.113.200")  # la víctima, desde otro lugar
    assert bloqueada.status_code == 429 and bloqueada.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert 1 <= int(bloqueada.headers["retry-after"]) <= VENTANA_EMAIL
    # Si no llegan más pedidos, pasados los 15 minutos vuelve a poder pedir.
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = VENTANA_EMAIL
    for fila in pool.conn.acceso.pedidos_globales:
        fila["edad_seg"] = VENTANA_EMAIL
    acceso_ahora = acceso._ahora
    try:
        acceso._ahora = lambda: acceso_ahora() + VENTANA_EMAIL
        assert (await _pedir(cliente, email=ANA, ip="203.0.113.200")).status_code == 202
    finally:
        acceso._ahora = acceso_ahora


async def test_la_espera_del_tope_por_email_de_un_negocio_nunca_pasa_de_quince_minutos():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = 100
    r = await _pedir(cliente, email=ANA, ip="192.0.2.99")
    assert r.status_code == 429 and r.headers["retry-after"] == str(VENTANA_EMAIL - 100)


async def test_los_pedidos_de_hace_mas_de_quince_minutos_no_cuentan_para_el_email_del_negocio():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = VENTANA_EMAIL + 1
    assert (await _pedir(cliente, email=ANA, ip="192.0.2.99")).status_code == 202


async def test_el_tope_por_ip_sigue_siendo_por_hora():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 20, ip="192.0.2.5")
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = VENTANA_EMAIL + 1
    assert (await _pedir(cliente, email="nueva@ejemplo.test", ip="192.0.2.5")).status_code == 429


async def test_el_tope_entre_negocios_por_email_tambien_espera_a_lo_sumo_quince_minutos():
    app, _ = app_de_prueba(config=config_prueba(limite_codigos_por_email=5, limite_codigos_por_email_total=6))
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    assert (await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.50")).status_code == 202
    r = await _pedir(cliente, email=ANA, slug="luna", ip="192.0.2.51")
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= VENTANA_EMAIL


def test_el_periodo_del_tope_entre_negocios_cambia_cada_quince_minutos():
    base = 1_800_000_000
    antes = acceso.periodo_de(base + VENTANA_EMAIL - 1)
    despues = acceso.periodo_de(base + VENTANA_EMAIL)
    assert despues == antes + 1
    assert acceso.hash_email_global(CLAVE_HMAC, ANA, antes) != acceso.hash_email_global(CLAVE_HMAC, ANA, despues)


# --- Turnstile desde el 4.º pedido por email -------------------------------------------------------------------------


async def test_a_partir_del_cuarto_pedido_por_email_un_turnstile_invalido_da_400_y_no_envia_nada():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 3, email=ANA)] == [202] * 3
    app.state.turnstile.valido = False
    for ip in ("192.0.2.60", "192.0.2.61"):
        r = await _pedir(cliente, email=ANA, ip=ip)
        assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert len(pool.conn.acceso.codigos) == 3 and len(app.state.cliente_email.enviados) == 3


async def test_sin_token_de_turnstile_el_cuarto_pedido_no_pasa():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 3, email=ANA)
    app.state.turnstile.valido = False
    r = await _pedir(cliente, email=ANA, ip="192.0.2.60", captcha=None)
    assert r.status_code == 400 and len(pool.conn.acceso.codigos) == 3


# --- Tope global de códigos por hora ---------------------------------------------------------------------------------


def _config_con_servicio(limite: int):
    return config_prueba(limite_codigos_por_servicio=limite)


async def test_el_defecto_del_tope_del_servicio_es_quinientos_por_hora():
    assert config_prueba().limite_codigos_por_servicio == 500
    assert Config.desde_entorno(entorno()).limite_codigos_por_servicio == 500


async def test_al_llenarse_el_tope_del_servicio_responde_429_con_retry_after_y_no_envia_ni_guarda():
    app, pool = app_de_prueba(config=_config_con_servicio(3))
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 3)] == [202] * 3  # tres emails y tres IP distintos
    r = await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80", slug="luna")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    assert len(app.state.cliente_email.enviados) == 3 and len(pool.conn.acceso.codigos) == 3
    # Lo rechazado no anotó nada en el tope del servicio (que la transacción deshaga el del email lo prueba la
    # integración con la base real: acá el doble no revierte).
    assert (
        len([p for p in pool.conn.acceso.pedidos_globales if p["email_hash"] == acceso.hash_servicio(CLAVE_HMAC)]) == 3
    )


async def test_el_ultimo_pedido_dentro_del_tope_del_servicio_pasa():
    app, _ = app_de_prueba(config=_config_con_servicio(3))
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 3)] == [202] * 3


async def test_la_espera_del_tope_del_servicio_es_la_del_pedido_mas_viejo_de_la_hora():
    app, pool = app_de_prueba(config=_config_con_servicio(2))
    cliente = http(app)
    await _pedidos(cliente, 2)
    clave = acceso.hash_servicio(CLAVE_HMAC)
    [p for p in pool.conn.acceso.pedidos_globales if p["email_hash"] == clave][0]["edad_seg"] = 3000
    r = await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80")
    assert r.status_code == 429 and r.headers["retry-after"] == "600"


async def test_pasada_la_hora_el_tope_del_servicio_se_libera():
    app, pool = app_de_prueba(config=_config_con_servicio(2))
    cliente = http(app)
    await _pedidos(cliente, 2)
    for fila in pool.conn.acceso.pedidos_globales:
        fila["edad_seg"] = 3601
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80")).status_code == 202


async def test_llenar_el_tope_del_servicio_emite_una_alerta_a_sentry_sin_datos_personales(monkeypatch):
    alertas = []
    monkeypatch.setattr(rutas_acceso, "reportar_a_sentry", lambda descripcion, **et: alertas.append((descripcion, et)))
    app, _ = app_de_prueba(config=_config_con_servicio(1))
    cliente = http(app)
    await _pedir(cliente, email=ANA)
    assert alertas == []
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80")).status_code == 429
    assert [a[0] for a in alertas] == ["tope_global_de_codigos_lleno"]
    assert "ejemplo.test" not in str(alertas) and "192.0.2" not in str(alertas)


async def test_la_alerta_del_tope_del_servicio_es_una_por_ventana_y_por_proceso(monkeypatch):
    alertas = []
    monkeypatch.setattr(rutas_acceso, "reportar_a_sentry", lambda descripcion, **et: alertas.append(descripcion))
    app, _ = app_de_prueba(config=_config_con_servicio(1))
    cliente = http(app)
    await _pedir(cliente, email=ANA)
    for n in range(3):
        assert (await _pedir(cliente, email=f"otra{n}@ejemplo.test", ip="192.0.2.80")).status_code == 429
    assert len(alertas) == 1
    ahora = acceso._ahora
    monkeypatch.setattr(acceso, "_ahora", lambda: ahora() + VENTANA_EMAIL)
    assert (await _pedir(cliente, email="otra9@ejemplo.test", ip="192.0.2.80")).status_code == 429
    assert len(alertas) == 2


async def test_los_topes_por_email_o_ip_no_alertan_como_tope_del_servicio(monkeypatch):
    alertas = []
    monkeypatch.setattr(rutas_acceso, "reportar_a_sentry", lambda descripcion, **et: alertas.append(descripcion))
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    assert (await _pedir(cliente, email=ANA, ip="192.0.2.99")).status_code == 429
    assert alertas == []


async def test_un_pedido_rechazado_por_el_email_no_gasta_cupo_del_servicio():
    app, pool = app_de_prueba(config=_config_con_servicio(6))
    cliente = http(app)
    await _pedidos(cliente, 5, email=ANA)
    for _ in range(4):
        assert (await _pedir(cliente, email=ANA, ip="192.0.2.99")).status_code == 429
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80")).status_code == 202


async def test_si_el_tope_del_servicio_falla_el_pedido_vuelve_atras_y_no_es_un_500():
    app, pool = app_de_prueba(config=_config_con_servicio(1))
    cliente = http(app)
    await _pedir(cliente)
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.80")).status_code == 429
    assert len(pool.conn.acceso.codigos) == 1


def test_los_avisos_de_turnos_no_comparten_el_tope_del_servicio():
    # El tope vive solo en `pedir_codigo` (`acceso`): el enviador de avisos no llama a `registrar_pedido_codigo_global`.
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[3]
    for ruta in (raiz / "apps").rglob("*.py"):
        partes = ruta.relative_to(raiz).parts
        if "web_backend" in partes or "tests" in partes:
            continue
        assert "registrar_pedido_codigo_global" not in ruta.read_text(encoding="utf-8"), ruta


def test_el_hash_del_servicio_tiene_dominio_propio_y_depende_de_la_clave():
    h = acceso.hash_servicio(CLAVE_HMAC)
    assert len(h) == 64 and h == acceso.hash_servicio(CLAVE_HMAC)
    assert h != acceso.hash_servicio("otra-clave-" + CLAVE_HMAC)
    assert h != acceso.hash_email_global(CLAVE_HMAC, ANA, acceso.periodo_de(acceso._ahora()))


# --- Configuración ---------------------------------------------------------------------------------------------------


def test_el_tope_del_servicio_se_configura_por_entorno():
    assert Config.desde_entorno(entorno(CODIGOS_LIMITE_SERVICIO_HORA="1200")).limite_codigos_por_servicio == 1200


@pytest.mark.parametrize("valor", ["0", "-1", "abc", "1.5", "100001"])
def test_un_tope_del_servicio_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="CODIGOS_LIMITE_SERVICIO_HORA"):
        Config.desde_entorno(entorno(CODIGOS_LIMITE_SERVICIO_HORA=valor))


@pytest.mark.parametrize("valor", [0, -5, 100_001])
def test_construir_la_config_a_mano_con_un_tope_del_servicio_invalido_falla(valor):
    with pytest.raises(ConfigInvalida, match="CODIGOS_LIMITE_SERVICIO_HORA"):
        config_prueba(limite_codigos_por_servicio=valor)
