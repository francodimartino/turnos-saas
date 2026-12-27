"""Alias de email para los topes: `email_alias`, sus hashes y el efecto sobre los topes (doble en memoria)."""

import pytest

from web_backend import acceso
from web_backend.tests.soporte import CLAVE_HMAC, TENANT_A, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import _pedidos, _pedir

JUAN = "juan@gmail.com"


@pytest.mark.parametrize(
    "escrito",
    ["juan+1@gmail.com", "j.u.a.n@gmail.com", "JUAN@googlemail.com", "  Juan@Gmail.com ", "j.u.a.n+x.y@GoogleMail.com"],
)
def test_los_alias_de_gmail_son_el_mismo_buzon(escrito):
    assert acceso.email_alias(escrito) == JUAN


def test_en_otro_dominio_se_quita_el_mas_pero_no_los_puntos():
    assert acceso.email_alias("Ana.Perez+tienda@ejemplo.test") == "ana.perez@ejemplo.test"
    assert acceso.email_alias("ana.perez@ejemplo.test") != acceso.email_alias("anaperez@ejemplo.test")
    assert acceso.email_alias("a.b@googlemail.com.ar") == "a.b@googlemail.com.ar"


@pytest.mark.parametrize(
    ("escrito", "esperado"),
    [
        ("+a@ejemplo.test", "+a@ejemplo.test"),  # sin nombre al descartar: se conserva el original
        ("+@ejemplo.test", "+@ejemplo.test"),
        ("..@gmail.com", "..@gmail.com"),
        ("+..@gmail.com", "+..@gmail.com"),
        ("a+@ejemplo.test", "a@ejemplo.test"),
        ("a++b+c@ejemplo.test", "a@ejemplo.test"),
        ("a.+b@gmail.com", "a@gmail.com"),
        ("sin-arroba", "sin-arroba"),
        ("", ""),
        ("a@b@gmail.com", "a@b@gmail.com"),
    ],
)
def test_casos_raros_no_fallan_ni_dejan_el_nombre_vacio(escrito, esperado):
    assert acceso.email_alias(escrito) == esperado


@pytest.mark.parametrize("escrito", ["juan+1@gmail.com", "J.U.A.N@googlemail.com", "+a@x.com", "x.y+z@otro.test", ""])
def test_el_alias_es_idempotente(escrito):
    una_vez = acceso.email_alias(escrito)
    assert acceso.email_alias(una_vez) == una_vez


def test_el_hash_de_identidad_no_cambia_y_el_del_alias_es_otro():
    tenant = TENANT_A
    h = acceso.hash_email(CLAVE_HMAC, tenant, "juan+1@gmail.com")
    assert h != acceso.hash_email(CLAVE_HMAC, tenant, JUAN)  # la identidad sigue siendo el email tal cual
    assert acceso.hash_alias(CLAVE_HMAC, tenant, "juan+1@gmail.com") == acceso.hash_alias(CLAVE_HMAC, tenant, JUAN)
    assert acceso.hash_alias(CLAVE_HMAC, tenant, JUAN) not in (
        acceso.hash_email(CLAVE_HMAC, tenant, JUAN),
        acceso.hash_email_global(CLAVE_HMAC, JUAN, acceso.periodo_de(acceso._ahora())),
    )
    assert acceso.hash_email_global(
        CLAVE_HMAC, "j.u.a.n@gmail.com", acceso.periodo_de(acceso._ahora())
    ) == acceso.hash_email_global(CLAVE_HMAC, JUAN, acceso.periodo_de(acceso._ahora()))


async def test_el_tope_de_cinco_por_hora_suma_los_alias_y_no_se_reinicia_cambiando_el_alias():
    app, pool = app_de_prueba()
    cliente = http(app)
    alias = ["juan+1@gmail.com", "j.u.a.n@gmail.com", "JUAN@googlemail.com", "juan+2@gmail.com", "Juan@gmail.com"]
    estados = [(await _pedir(cliente, email=e, ip=f"198.51.100.{n + 1}")).status_code for n, e in enumerate(alias)]
    assert estados == [202] * 5
    for escrito in ("juan+3@gmail.com", JUAN, "ju.an+x@googlemail.com"):
        respuesta = await _pedir(cliente, email=escrito, ip="198.51.100.99")
        assert respuesta.status_code == 429 and respuesta.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert len(pool.conn.acceso.codigos) == 5


async def test_el_email_se_guarda_y_se_usa_tal_como_lo_escribio_la_persona():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente, email="Juan+Tienda@Gmail.com")).status_code == 202
    assert app.state.cliente_email.enviados[0]["destino"] == "juan+tienda@gmail.com"
    fila = pool.conn.acceso.codigos[0]
    assert fila["email_hash"] == acceso.hash_email(CLAVE_HMAC, TENANT_A, "juan+tienda@gmail.com")
    assert fila["alias_hash"] == acceso.hash_alias(CLAVE_HMAC, TENANT_A, JUAN)


async def test_otros_buzones_no_se_ven_afectados_y_el_tope_en_el_borde():
    app, _ = app_de_prueba(config=config_prueba(limite_codigos_por_email=2))
    cliente = http(app)
    assert (await _pedir(cliente, email="ana.perez@ejemplo.test", ip="198.51.100.1")).status_code == 202
    assert (await _pedir(cliente, email="anaperez@ejemplo.test", ip="198.51.100.2")).status_code == 202  # otro buzón
    assert (await _pedir(cliente, email="ana.perez+x@ejemplo.test", ip="198.51.100.3")).status_code == 202  # 2.º
    assert (await _pedir(cliente, email="ana.perez+y@ejemplo.test", ip="198.51.100.4")).status_code == 429


async def test_los_pedidos_anteriores_sin_alias_siguen_contando_por_su_email_exacto():
    app, pool = app_de_prueba(config=config_prueba(limite_codigos_por_email=2))
    cliente = http(app)
    await _pedidos(cliente, 2, email=JUAN)
    for fila in pool.conn.acceso.codigos:
        fila["alias_hash"] = None  # como los de antes de la columna
    assert (await _pedir(cliente, email=JUAN, ip="198.51.100.77")).status_code == 429
    assert (await _pedir(cliente, email="otro@gmail.com", ip="198.51.100.78")).status_code == 202


async def test_el_tope_general_entre_negocios_tambien_junta_los_alias():
    app, pool = app_de_prueba(config=config_prueba(limite_codigos_por_email=2, limite_codigos_por_email_total=2))
    cliente = http(app)
    assert (await _pedir(cliente, email="juan+a@gmail.com", ip="198.51.100.1")).status_code == 202
    assert (await _pedir(cliente, email="j.u.a.n@googlemail.com", slug="luna", ip="198.51.100.2")).status_code == 202
    assert (await _pedir(cliente, email="JUAN@gmail.com", slug="luna", ip="198.51.100.3")).status_code == 429
    assert len(pool.conn.acceso.globales_de_email()) == 2
