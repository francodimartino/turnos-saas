"""Tope de intentos fallidos por IP al canjear un código: cada camino, cada borde y cada código de error.

Cada código admite 5 intentos en total; una misma IP no puede gastar más de 3 sobre el código vigente de un email
(configurable) ni más de 20 por hora y negocio sumando todos los emails (configurable). La base es el doble en memoria
de `soporte_acceso`; el SQL, los locks reales y los grants están en `test_integracion_acceso` y en pgTAP.
"""

import json
import logging

import pytest

from web_backend import acceso, config, consultas_acceso, rutas_acceso
from web_backend.tests.soporte import CLAVE_HMAC, TENANT_A, TENANT_B, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import (
    EMAIL,
    EMAIL_NORMALIZADO,
    IP,
    _entrar,
    _equivocado,
    _pedir,
    _sesion_abierta,
)
from web_backend.tests.test_datos_propios_unitario import _con_codigo_nuevo, _reautenticar

OTRA_IP = "198.51.100.7"
ATACANTE = "192.0.2.66"
CODIGO_DE_429 = "demasiados_intentos"


async def _con_codigo(app, cliente, *, email=EMAIL, slug="sol") -> str:
    assert (await _pedir(cliente, email=email, slug=slug)).status_code == 202
    return app.state.cliente_email.ultimo_codigo()


async def _fallar(cliente, codigo, veces, *, ip=ATACANTE, email=EMAIL, slug="sol") -> list[int]:
    """`veces` canjes equivocados desde una IP; devuelve los estados."""
    return [
        (await _entrar(cliente, _equivocado(codigo), ip=ip, email=email, slug=slug)).status_code for _ in range(veces)
    ]


def _fallos(pool) -> list[dict]:
    return pool.conn.acceso.fallos


# --- Tope por IP sobre el código vigente --------------------------------------------------------------------------


async def test_la_ip_que_gasto_tres_intentos_recibe_429_sin_gastar_los_del_codigo_y_la_duena_canjea_desde_otra():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    assert await _fallar(cliente, codigo, 3) == [401, 401, 401]
    assert pool.conn.acceso.codigos[0]["intentos"] == 3
    # Cuarto intento, incluso con el código correcto: 429 con espera y sin tocar el código.
    r = await _entrar(cliente, codigo, ip=ATACANTE)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_DE_429
    assert 1 <= int(r.headers["retry-after"]) <= 3600 and "set-cookie" not in r.headers
    assert pool.conn.acceso.codigos[0]["intentos"] == 3 and pool.conn.acceso.codigos[0]["usado"] is False
    assert len(_fallos(pool)) == 3
    # La persona dueña del email canjea desde otra IP: el código sigue vivo.
    ok = await _entrar(cliente, codigo, ip=OTRA_IP)
    assert ok.status_code == 200 and "set-cookie" in ok.headers
    assert pool.conn.acceso.codigos[0]["usado"] is True


async def test_el_tercer_fallo_todavia_es_401_y_el_cuarto_intento_es_el_primer_429():
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    assert await _fallar(cliente, codigo, 3) == [401, 401, 401]
    assert (await _entrar(cliente, _equivocado(codigo), ip=ATACANTE)).status_code == 429


async def test_con_dos_fallos_el_tercer_intento_correcto_todavia_abre_la_sesion():
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    assert await _fallar(cliente, codigo, 2) == [401, 401]
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 200


async def test_desde_dos_ips_distintas_se_gastan_los_cinco_intentos_del_codigo_y_el_sexto_ya_no_se_compara():
    """El tope por IP no reemplaza al del código: 3 + 2 desde dos IP lo agotan."""
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3, ip=ATACANTE)
    await _fallar(cliente, codigo, 2, ip=OTRA_IP)
    r = await _entrar(cliente, codigo, ip="203.0.113.99")
    assert r.status_code == 401 and pool.conn.acceso.codigos[0]["intentos"] == 5


async def test_el_tope_se_configura_y_con_uno_el_segundo_intento_ya_es_429():
    app, _ = app_de_prueba(config=config_prueba(limite_fallos_por_ip_codigo=1))
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    assert await _fallar(cliente, codigo, 1) == [401]
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 429


async def test_los_fallos_de_una_ip_sobre_un_email_no_bloquean_otro_email_ni_otra_ip():
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    otro = await _con_codigo(app, cliente, email="beto@ejemplo.test")
    await _fallar(cliente, codigo, 3)
    assert (await _entrar(cliente, _equivocado(otro), ip=ATACANTE, email="beto@ejemplo.test")).status_code == 401
    assert (await _entrar(cliente, _equivocado(codigo), ip=OTRA_IP)).status_code == 401


async def test_pedir_un_codigo_nuevo_le_devuelve_los_intentos_a_quien_se_equivoco():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 429
    nuevo = await _con_codigo(app, cliente)
    assert (await _entrar(cliente, _equivocado(nuevo), ip=ATACANTE)).status_code == 401
    assert (await _entrar(cliente, nuevo, ip=ATACANTE)).status_code == 200
    assert pool.conn.acceso.codigos[-1]["usado"] is True


async def test_los_intentos_correctos_no_cuentan_ni_dejan_fila():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 200
    assert _fallos(pool) == []
    # Tres canjes correctos seguidos (un código nuevo cada vez) no acercan a la IP a ningún tope.
    for _ in range(3):
        assert (await _entrar(cliente, await _con_codigo(app, cliente), ip=ATACANTE)).status_code == 200
    assert _fallos(pool) == []


@pytest.mark.parametrize(
    "preparar",
    ["vencido", "usado", "agotado"],
)
async def test_un_rechazo_por_codigo_vencido_usado_o_agotado_tambien_cuenta_como_fallo_de_la_ip(preparar):
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    fila = pool.conn.acceso.codigos[0]
    fila.update({"vencido": {"vencido": True}.get(preparar, False), "usado": preparar == "usado"})
    fila["intentos"] = 5 if preparar == "agotado" else 0
    assert [(await _entrar(cliente, codigo, ip=ATACANTE)).status_code for _ in range(4)] == [401, 401, 401, 429]
    assert len(_fallos(pool)) == 3


async def test_el_retry_after_es_lo_que_falta_para_que_el_fallo_mas_viejo_del_tope_salga_de_la_ventana():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    for fila, edad in zip(_fallos(pool), (3000, 1200, 600), strict=True):  # del más viejo al más nuevo
        fila["edad_seg"] = edad
    r = await _entrar(cliente, codigo, ip=ATACANTE)
    assert r.status_code == 429 and r.headers["retry-after"] == str(3600 - 3000)


async def test_los_fallos_de_hace_mas_de_una_hora_ya_no_cuentan():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    for fila in _fallos(pool):
        fila["edad_seg"] = 3601
    assert (await _entrar(cliente, _equivocado(codigo), ip=ATACANTE)).status_code == 401


async def test_el_tope_cuenta_por_negocio():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 429
    en_b = await _con_codigo(app, cliente, slug="luna")
    assert (await _entrar(cliente, _equivocado(en_b), ip=ATACANTE, slug="luna")).status_code == 401
    assert {f["tenant_id"] for f in _fallos(pool)} == {TENANT_A, TENANT_B}


# --- Tope por hora sumando todos los emails ----------------------------------------------------------------------


async def _fallar_con_emails_distintos(cliente, cantidad, *, ip=ATACANTE, slug="sol") -> list[int]:
    return [
        (await _entrar(cliente, "123456", ip=ip, email=f"persona{n}@ejemplo.test", slug=slug)).status_code
        for n in range(cantidad)
    ]


async def test_el_vigesimo_fallo_de_una_ip_en_la_hora_todavia_es_401_y_el_siguiente_es_429():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert await _fallar_con_emails_distintos(cliente, 20) == [401] * 20
    r = await _entrar(cliente, "123456", ip=ATACANTE, email="otra@ejemplo.test")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_DE_429
    assert len(_fallos(pool)) == 20


async def test_el_tope_por_hora_es_independiente_del_del_codigo_y_se_configura():
    app, _ = app_de_prueba(config=config_prueba(limite_fallos_por_ip_hora=4))
    cliente = http(app)
    assert await _fallar_con_emails_distintos(cliente, 4) == [401] * 4
    # Ninguno de los 4 emails llegó a 3 fallos: lo que frena es el tope por hora.
    assert (await _entrar(cliente, "123456", ip=ATACANTE, email="persona0@ejemplo.test")).status_code == 429


async def test_el_tope_por_hora_no_bloquea_a_otra_ip_ni_a_otro_negocio_y_el_retry_after_sale_del_mas_viejo():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _fallar_con_emails_distintos(cliente, 20)
    _fallos(pool)[0]["edad_seg"] = 3000  # el que tiene que salir de la ventana es el más viejo del tope
    r = await _entrar(cliente, "123456", ip=ATACANTE, email="otra@ejemplo.test")
    assert r.status_code == 429 and r.headers["retry-after"] == "600"
    assert (await _entrar(cliente, "123456", ip=OTRA_IP, email="otra@ejemplo.test")).status_code == 401
    assert (await _entrar(cliente, "123456", ip=ATACANTE, email="otra@ejemplo.test", slug="luna")).status_code == 401


async def test_con_los_dos_topes_pasados_la_espera_es_la_mayor():
    app, pool = app_de_prueba(config=config_prueba(limite_fallos_por_ip_hora=3))
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    # Un fallo reciente sobre otro email: el tope por hora se alcanza antes que el del código.
    pool.conn.acceso.fallos.append({**_fallos(pool)[0], "email_hash": "f" * 64, "edad_seg": 10, "seq": 99})
    for fila, edad in zip(_fallos(pool)[:3], (3000, 2000, 1000), strict=True):
        fila["edad_seg"] = edad
    r = await _entrar(cliente, codigo, ip=ATACANTE)
    # Por el código: el tercero más nuevo (3000) sale en 600 s; por hora: el tercero más nuevo (2000) sale en 1600 s.
    assert r.status_code == 429 and r.headers["retry-after"] == "1600"


# --- Reautenticar comparte el mismo tope --------------------------------------------------------------------------


async def test_reautenticar_tiene_el_mismo_tope_y_la_duena_renueva_desde_otra_ip():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    for n in range(3):
        assert (await _reautenticar(cliente, token, _equivocado(codigo), ip=ATACANTE)).status_code == 401, n
    r = await _reautenticar(cliente, token, codigo, ip=ATACANTE)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_DE_429 and "retry-after" in r.headers
    assert pool.conn.acceso.codigos[-1]["intentos"] == 3 and pool.conn.acceso.codigos[-1]["usado"] is False
    assert (await _reautenticar(cliente, token, codigo, ip=OTRA_IP)).status_code == 200


async def test_los_fallos_del_ingreso_y_de_la_reautenticacion_suman_en_el_mismo_contador():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    await _fallar(cliente, codigo, 2)
    assert (await _reautenticar(cliente, token, _equivocado(codigo), ip=ATACANTE)).status_code == 401
    assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 429


async def test_reautenticar_sin_sesion_no_cuenta_ni_da_429():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    for _ in range(5):
        r = await _reautenticar(cliente, "x" * 43, _equivocado(codigo), ip=ATACANTE)
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert _fallos(pool) == []


async def test_reautenticar_con_el_email_de_otra_persona_cuenta_como_un_fallo_y_no_gasta_su_codigo():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    token = await _sesion_abierta(app, email="otra.persona@ejemplo.test")
    otro = pool.conn.acceso.codigos[0]
    antes = (otro["intentos"], otro["usado"])
    estados = [(await _reautenticar(cliente, token, codigo, email=EMAIL, ip=ATACANTE)).status_code for _ in range(3)]
    assert estados == [401, 401, 401] and len(_fallos(pool)) == 3
    assert (otro["intentos"], otro["usado"]) == antes
    r = await _reautenticar(cliente, token, codigo, email=EMAIL, ip=ATACANTE)  # el código ajeno es el correcto
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == CODIGO_DE_429


# --- No revela si hay un código pedido ni si el email existe -----------------------------------------------------


async def test_sin_codigo_pedido_los_fallos_se_cuentan_igual_y_el_429_es_identico_al_de_con_codigo():
    app, pool = app_de_prueba()
    cliente = http(app)
    sin_codigo = await _fallar(cliente, "123456", 3, email="nadie@ejemplo.test")
    assert sin_codigo == [401, 401, 401] and len(_fallos(pool)) == 3
    r_sin = await _entrar(cliente, "123456", ip=ATACANTE, email="nadie@ejemplo.test")
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3, ip=OTRA_IP)
    r_con = await _entrar(cliente, codigo, ip=OTRA_IP)
    assert r_sin.status_code == r_con.status_code == 429
    assert r_sin.json() == r_con.json()
    assert not any(c.isdigit() for c in r_sin.text)
    assert set(r_sin.headers) == set(r_con.headers)


async def test_con_o_sin_codigo_pedido_el_recorrido_de_estados_es_el_mismo():
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente, email="ana@ejemplo.test")
    con = [
        (await _entrar(cliente, _equivocado(codigo), ip=ATACANTE, email="ana@ejemplo.test")).status_code
        for _ in range(5)
    ]
    sin = [(await _entrar(cliente, "123456", ip=ATACANTE, email="nadie@ejemplo.test")).status_code for _ in range(5)]
    assert con == sin == [401, 401, 401, 429, 429]


async def test_pedir_el_codigo_despues_de_los_fallos_sin_codigo_tambien_devuelve_los_intentos():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _fallar(cliente, "123456", 3, email="ana@ejemplo.test")
    assert (await _entrar(cliente, "123456", ip=ATACANTE, email="ana@ejemplo.test")).status_code == 429
    codigo = await _con_codigo(app, cliente, email="ana@ejemplo.test")
    assert (await _entrar(cliente, codigo, ip=ATACANTE, email="ana@ejemplo.test")).status_code == 200


# --- Lo que se guarda, locks y silencio ---------------------------------------------------------------------------


async def test_el_fallo_guarda_solo_hashes_del_email_y_de_la_ip_con_el_negocio():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _fallar(cliente, "123456", 1, ip=ATACANTE)
    (fila,) = _fallos(pool)
    assert fila["tenant_id"] == TENANT_A
    assert fila["email_hash"] == acceso.hash_email(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO)
    assert fila["ip_hash"] == acceso.hash_ip(CLAVE_HMAC, TENANT_A, ATACANTE)
    assert EMAIL_NORMALIZADO not in repr(fila) and ATACANTE not in repr(fila)


async def test_el_canje_toma_su_lock_por_ip_antes_de_contar_y_nunca_los_del_pedido():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    antes = len(pool.conn.acceso.bloqueos)
    pool.conn.acceso.orden.clear()
    await _entrar(cliente, _equivocado(codigo), ip=ATACANTE)
    claves = pool.conn.acceso.bloqueos[antes:]
    assert len(claves) == 1 and claves[0].startswith(f"fallos:{TENANT_A}:")
    assert ATACANTE not in claves[0]
    assert not claves[0].startswith(("email:", "ip:"))  # otro espacio de claves: no choca con los del pedido
    assert pool.conn.acceso.orden == ["lock", "conteo", "conteo"]


async def test_dos_canjes_de_la_misma_ip_comparten_el_lock_y_de_otra_ip_no():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _fallar(cliente, "123456", 1, ip=ATACANTE)
    await _fallar(cliente, "123456", 1, ip=ATACANTE, email="otro@ejemplo.test")
    await _fallar(cliente, "123456", 1, ip=OTRA_IP)
    a, b, c = pool.conn.acceso.bloqueos
    assert a == b and a != c


async def test_un_429_no_escribe_audita_ni_manda_email_y_no_gasta_intentos():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    auditadas, fallos, enviados = (
        len(pool.conn.acceso.auditoria),
        len(_fallos(pool)),
        len(app.state.cliente_email.enviados),
    )
    for _ in range(3):
        assert (await _entrar(cliente, codigo, ip=ATACANTE)).status_code == 429
    assert (len(pool.conn.acceso.auditoria), len(_fallos(pool)), len(app.state.cliente_email.enviados)) == (
        auditadas,
        fallos,
        enviados,
    )
    assert pool.conn.acceso.codigos[0]["intentos"] == 3


async def test_con_ip_desconocida_no_hay_tope_ni_se_guarda_nada_de_la_ip(monkeypatch):
    monkeypatch.setattr(rutas_acceso, "ip_real", lambda *_: acceso.IP_DESCONOCIDA)
    app, pool = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    codigo = app.state.cliente_email.ultimo_codigo()
    antes = len(pool.conn.acceso.bloqueos)
    estados = [(await _entrar(cliente, _equivocado(codigo))).status_code for _ in range(6)]
    assert estados == [401] * 6  # solo manda el tope de intentos del código (el sexto ya no se compara)
    assert _fallos(pool) == [] and pool.conn.acceso.bloqueos[antes:] == []
    assert pool.conn.acceso.codigos[0]["intentos"] == 5


async def test_si_la_base_falla_al_contar_los_fallos_es_503_y_nunca_500():
    app, pool = app_de_prueba()
    original = pool.conn.fetchrow

    async def falla(sql, *args):
        if sql == consultas_acceso.SQL_ESPERA_TOPE_FALLOS_CODIGO:
            raise ConnectionResetError("conexión cortada")
        return await original(sql, *args)

    pool.conn.fetchrow = falla  # type: ignore[method-assign]
    r = await _entrar(http(app), "123456", ip=ATACANTE)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"


async def test_ni_la_ip_ni_el_email_ni_el_codigo_aparecen_en_los_logs_del_429(caplog):
    caplog.set_level(logging.DEBUG)
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo(app, cliente)
    await _fallar(cliente, codigo, 3)
    r = await _entrar(cliente, codigo, ip=ATACANTE)
    assert r.status_code == 429
    registro = "\n".join(f"{x.getMessage()} {x.__dict__.get('extra', '')}" for x in caplog.records)
    for secreto in (ATACANTE, EMAIL_NORMALIZADO, EMAIL, codigo, IP):
        assert secreto not in registro
    assert json.dumps(r.json()).find(ATACANTE) == -1


# --- Topes de configuración --------------------------------------------------------------------------------------


def test_los_defectos_son_tres_por_codigo_y_veinte_por_hora_y_el_primero_es_menor_que_los_intentos_del_codigo():
    c = config_prueba()
    assert (c.limite_fallos_por_ip_codigo, c.limite_fallos_por_ip_hora) == (3, 20)
    assert c.limite_fallos_por_ip_codigo < acceso.MAX_INTENTOS


@pytest.mark.parametrize("valor", [acceso.MAX_INTENTOS, acceso.MAX_INTENTOS + 1, 0, -1])
def test_un_tope_por_codigo_invalido_no_deja_construir_la_configuracion(valor):
    with pytest.raises(config.ConfigInvalida, match="CODIGO_LIMITE_FALLOS_IP"):
        config_prueba(limite_fallos_por_ip_codigo=valor)


@pytest.mark.parametrize("valor", [0, -1, config.LIMITE_CODIGOS_MAXIMO + 1])
def test_un_tope_por_hora_invalido_no_deja_construir_la_configuracion(valor):
    with pytest.raises(config.ConfigInvalida, match="CODIGO_LIMITE_FALLOS_IP_HORA"):
        config_prueba(limite_fallos_por_ip_hora=valor)
