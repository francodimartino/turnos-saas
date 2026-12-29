"""El nombre de la cookie de sesión no revela el negocio; el servidor verifica el negocio con la sesión."""

import asyncio
import secrets
import uuid

from starlette.responses import Response

from web_backend import cookie_sesion
from web_backend.tests.soporte import TENANT_A, TENANT_B, http
from web_backend.tests.test_reservas_unitario import (
    _encabezados,
    _entrar,
    _escenario,
    _reservar,
)


def test_el_nombre_no_contiene_el_id_ni_el_slug_del_negocio():
    for tenant in (TENANT_A, TENANT_B, uuid.UUID(int=0), uuid.UUID(int=(1 << 128) - 1)):
        nombre = cookie_sesion.nombre(tenant)
        assert tenant.hex not in nombre and str(tenant) not in nombre
        assert nombre.startswith(cookie_sesion.PREFIJO)
        assert nombre.isascii() and nombre.replace("_", "").replace("-", "").isalnum()


def test_el_nombre_es_estable_y_distinto_por_negocio():
    assert cookie_sesion.nombre(TENANT_A) == cookie_sesion.nombre(TENANT_A)
    assert cookie_sesion.nombre(TENANT_A) != cookie_sesion.nombre(TENANT_B)


def test_se_mantienen_httponly_secure_y_samesite_strict():
    respuesta = Response()
    cookie_sesion.poner(respuesta, TENANT_A, secrets.token_urlsafe(32), 3600)
    encabezado = respuesta.headers["set-cookie"]
    assert encabezado.startswith(cookie_sesion.nombre(TENANT_A) + "=")
    for atributo in ("HttpOnly", "Secure", "SameSite=strict", "Path=/", "Max-Age=3600"):
        assert atributo.lower() in encabezado.lower()
    assert "domain" not in encabezado.lower()


def test_la_cookie_usa_el_prefijo_host_y_cumple_sus_reglas_al_fijarse_y_al_borrarse():
    """`__Host-`: el navegador solo la acepta con `Secure`, `Path=/` y sin `Domain`."""
    fijada, borrada = Response(), Response()
    cookie_sesion.poner(fijada, TENANT_A, secrets.token_urlsafe(32), 3600)
    cookie_sesion.borrar(borrada, TENANT_A)
    for encabezado in (fijada.headers["set-cookie"], borrada.headers["set-cookie"]):
        assert encabezado.startswith("__Host-web_sesion_")
        assert "Secure" in encabezado and "Path=/;" in encabezado and "domain" not in encabezado.lower()


def test_el_borrado_usa_el_mismo_nombre_y_vence_la_cookie():
    encabezado = cookie_sesion.encabezado_de_borrado(TENANT_A)
    assert encabezado.startswith(cookie_sesion.nombre(TENANT_A) + "=")
    assert "Max-Age=0" in encabezado and "HttpOnly" in encabezado and "Secure" in encabezado


def test_la_sesion_se_abre_con_la_cookie_nueva_y_no_aparece_el_id_del_negocio():
    async def caso():
        app, _ = _escenario()
        cookie = await _entrar(app)
        nombre = cookie["Cookie"].split("=", 1)[0]
        assert TENANT_A.hex not in nombre
        assert (await _reservar(app, cookie)).status_code != 401

    asyncio.run(caso())


def test_la_cookie_con_el_nombre_anterior_se_ignora_sin_500():
    async def caso():
        app, pool = _escenario()
        cookie = await _entrar(app)
        token = cookie["Cookie"].split("=", 1)[1]
        vieja = {"Cookie": f"web_sesion_{TENANT_A.hex}={token}"}
        for ruta in ("/negocios/sol/mis-turnos",):
            r = await http(app).get(ruta, headers=vieja)
            assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
        r = await _reservar(app, vieja)
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
        assert pool.conn.reservas.bookings == []

    asyncio.run(caso())


def test_la_cookie_de_un_negocio_presentada_en_otro_da_401():
    async def caso():
        app, _ = _escenario()
        cookie_a = await _entrar(app)
        nombre_a, token_a = cookie_a["Cookie"].split("=", 1)
        # Con su propio nombre, en el negocio B: B no la lee.
        r = await http(app).get("/negocios/luna/mis-turnos", headers=cookie_a)
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
        # Con el nombre de B pero el token de A: el servidor lo busca en B y no existe.
        ajena = {"Cookie": f"{cookie_sesion.nombre(TENANT_B)}={token_a}"}
        r = await http(app).get("/negocios/luna/mis-turnos", headers=ajena)
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
        assert nombre_a != cookie_sesion.nombre(TENANT_B)

    asyncio.run(caso())


def test_valores_raros_de_la_cookie_dan_401_y_nunca_500():
    async def caso():
        app, _ = _escenario()
        nombre = cookie_sesion.nombre(TENANT_A)
        casos = [
            f"{nombre}=",
            f"{nombre}={'a' * 5000}",
            f"{nombre}=a; {nombre}=b",
            f"{nombre}=%00%ff",
            "web_sesion=",
            "web_sesion_=x",
            "=x",
            ";;;",
        ]
        for valor in casos:
            r = await http(app).get("/negocios/sol/mis-turnos", headers={"Cookie": valor, **_encabezados()})
            assert r.status_code == 401, valor
            assert r.json()["detail"]["codigo"] == "sesion_invalida"

    asyncio.run(caso())


def test_pedidos_concurrentes_con_la_cookie_vieja_y_la_nueva():
    async def caso():
        app, _ = _escenario()
        cookie = await _entrar(app)
        token = cookie["Cookie"].split("=", 1)[1]
        vieja = {"Cookie": f"web_sesion_{TENANT_A.hex}={token}"}
        pedidos = [http(app).get("/negocios/sol/mis-turnos", headers=h) for h in (cookie, vieja) * 5]
        respuestas = await asyncio.gather(*pedidos)
        assert [r.status_code for r in respuestas[0::2]] == [200] * 5
        assert [r.status_code for r in respuestas[1::2]] == [401] * 5

    asyncio.run(caso())
