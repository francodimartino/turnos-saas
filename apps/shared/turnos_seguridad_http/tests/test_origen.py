"""Origen exclusivo de Cloudflare: configuración por entorno y middleware de la cabecera secreta."""

import asyncio
import logging
import secrets

import httpx
import pytest
from fastapi import FastAPI, Request
from turnos_config import ConfigInvalida

from turnos_seguridad_http import ConfigOrigen, MiddlewareHeadersSeguridad, MiddlewareOrigenVerificado

NOMBRE = "X-Origen-Verificado"
SECRETO = secrets.token_urlsafe(32)


def _entorno(**extra):
    return {"ORIGEN_CABECERA_NOMBRE": NOMBRE, "ORIGEN_CABECERA_SECRETO": SECRETO, **extra}


# --- configuración ---------------------------------------------------------------------------------------------


def test_config_activa_con_nombre_y_secreto():
    config = ConfigOrigen.desde_entorno(_entorno())
    assert config.activo is True
    assert config.nombre == NOMBRE.lower()
    assert config.secreto == SECRETO


def test_el_secreto_no_aparece_en_repr_ni_str():
    config = ConfigOrigen.desde_entorno(_entorno())
    assert SECRETO not in repr(config)
    assert SECRETO not in str(config)


@pytest.mark.parametrize("entorno", [{}, {"RENDER": "true"}, {"CALENDAR_OAUTH_ENTORNO": "produccion"}])
def test_sin_variables_y_sin_excepcion_no_arranca(entorno):
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA"):
        ConfigOrigen.desde_entorno(entorno)


@pytest.mark.parametrize("faltante", ["ORIGEN_CABECERA_NOMBRE", "ORIGEN_CABECERA_SECRETO"])
def test_falta_una_de_las_dos_no_arranca(faltante):
    entorno = _entorno()
    del entorno[faltante]
    with pytest.raises(ConfigInvalida, match=faltante):
        ConfigOrigen.desde_entorno(entorno)


@pytest.mark.parametrize(
    "secreto", ["", "   ", "corto", "a" * 31, "con espacio " + "x" * 30, "ñ" * 40, "x" * 31 + "\n"]
)
def test_secreto_vacio_corto_o_con_caracteres_invalidos_no_arranca(secreto):
    with pytest.raises(ConfigInvalida) as e:
        ConfigOrigen.desde_entorno(_entorno(ORIGEN_CABECERA_SECRETO=secreto))
    assert secreto.strip() not in str(e.value) or not secreto.strip()


@pytest.mark.parametrize("nombre", ["", "con espacio", "x:y", "ñ", "a\nb", "Host", "Content-Length", "Authorization"])
def test_nombre_de_cabecera_invalido_o_reservado_no_arranca(nombre):
    with pytest.raises(ConfigInvalida, match="ORIGEN_CABECERA_NOMBRE"):
        ConfigOrigen.desde_entorno(_entorno(ORIGEN_CABECERA_NOMBRE=nombre))


def test_excepcion_de_desarrollo_desactiva_la_verificacion():
    config = ConfigOrigen.desde_entorno({"ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1"})
    assert config.activo is False


@pytest.mark.parametrize("entorno", [{"RENDER": "true"}, {"CALENDAR_OAUTH_ENTORNO": "produccion"}])
def test_la_excepcion_de_desarrollo_se_rechaza_en_produccion(entorno):
    with pytest.raises(ConfigInvalida, match="ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"):
        ConfigOrigen.desde_entorno({"ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1", **entorno, **_entorno()})


@pytest.mark.parametrize("valor", ["0", "true", "si", " 1 x", ""])
def test_la_excepcion_solo_vale_con_uno_exacto(valor):
    with pytest.raises(ConfigInvalida):
        ConfigOrigen.desde_entorno({"ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": valor})


def test_con_variables_y_excepcion_en_desarrollo_gana_la_excepcion_explicita():
    assert ConfigOrigen.desde_entorno(_entorno(ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO="1")).activo is False


def test_para_sentry_entrega_nombre_y_secreto_solo_si_esta_activa():
    assert ConfigOrigen.desde_entorno(_entorno()).para_sentry == (NOMBRE.lower(), SECRETO)
    assert ConfigOrigen.desde_entorno({"ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1"}).para_sentry is None
    assert ConfigOrigen().para_sentry is None


# --- middleware ------------------------------------------------------------------------------------------------


def _app(config=None, exentas=("/health",)):
    app = FastAPI()

    @app.get("/health")
    async def health():
        return {"estado": "ok"}

    @app.get("/x")
    async def x(request: Request):
        return {
            "verificado": bool(getattr(request.state, "origen_verificado", False)),
            "cabeceras": sorted(request.headers.keys()),
        }

    @app.post("/y")
    async def y():
        return {"ok": True}

    app.add_middleware(
        MiddlewareOrigenVerificado,
        config=config or ConfigOrigen.desde_entorno(_entorno()),
        rutas_exentas=exentas,
    )
    app.add_middleware(MiddlewareHeadersSeguridad)
    return app


def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_sin_cabecera_403():
    async with _cliente(_app()) as c:
        r = await c.get("/x")
    assert r.status_code == 403
    assert r.json() == {"detail": {"codigo": "origen_no_permitido", "mensaje": "Acceso no permitido."}}


async def test_cabecera_incorrecta_403_y_no_filtra():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={NOMBRE: SECRETO[:-1] + "!"})
    assert r.status_code == 403
    assert SECRETO not in r.text and NOMBRE.lower() not in r.text.lower()
    assert "x-origen" not in {k.lower() for k in r.headers}


async def test_cabecera_correcta_pasa_y_marca_origen_verificado():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={NOMBRE: SECRETO})
    assert r.status_code == 200
    assert r.json()["verificado"] is True


async def test_el_nombre_de_cabecera_no_distingue_mayusculas():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={NOMBRE.upper(): SECRETO})
    assert r.status_code == 200


async def test_la_cabecera_secreta_no_llega_a_las_rutas():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={NOMBRE: SECRETO})
    assert NOMBRE.lower() not in r.json()["cabeceras"]


async def test_valor_vacio_o_con_espacios_403():
    async with _cliente(_app()) as c:
        assert (await c.get("/x", headers={NOMBRE: ""})).status_code == 403
        assert (await c.get("/x", headers={NOMBRE: " " + SECRETO})).status_code == 403
        assert (await c.get("/x", headers={NOMBRE: SECRETO + " "})).status_code == 403


async def test_cabecera_duplicada_403_aunque_una_sea_correcta():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers=[(NOMBRE, SECRETO), (NOMBRE, SECRETO)])
        r2 = await c.get("/x", headers=[(NOMBRE, "otra"), (NOMBRE, SECRETO)])
    assert r.status_code == 403
    assert r2.status_code == 403


async def test_valor_no_ascii_en_la_cabecera_403_y_no_500():
    app = _app()
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/x",
        "raw_path": b"/x",
        "query_string": b"",
        "headers": [(NOMBRE.lower().encode(), b"\xff\xfe" * 20), (b"host", b"t")],
        "server": ("t", 80),
        "client": ("1.2.3.4", 1),
        "scheme": "http",
    }
    enviados = []

    async def recibir():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def enviar(m):
        enviados.append(m)

    await app(scope, recibir, enviar)
    assert enviados[0]["status"] == 403


async def test_un_valor_enorme_403():
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={NOMBRE: "a" * 8000})
    assert r.status_code == 403


async def test_health_exento_sin_cabecera_pero_solo_get_o_head_y_ruta_exacta():
    async with _cliente(_app()) as c:
        assert (await c.get("/health")).status_code == 200
        assert (await c.head("/health")).status_code in (200, 405)
        assert (await c.post("/health")).status_code == 403
        assert (await c.get("/health/")).status_code == 403
        assert (await c.get("/health/../x")).status_code in (403, 404)
        assert (await c.get("/healthx")).status_code == 403
        assert (await c.get("/health?x=1")).status_code == 200


async def test_health_exento_no_marca_origen_verificado():
    app = FastAPI()

    @app.get("/health")
    async def health(request: Request):
        return {"verificado": bool(getattr(request.state, "origen_verificado", False))}

    app.add_middleware(
        MiddlewareOrigenVerificado, config=ConfigOrigen.desde_entorno(_entorno()), rutas_exentas=("/health",)
    )
    async with _cliente(app) as c:
        r = await c.get("/health")
    assert r.json() == {"verificado": False}


async def test_sin_exentas_health_tambien_se_rechaza():
    async with _cliente(_app(exentas=())) as c:
        assert (await c.get("/health")).status_code == 403


async def test_el_403_lleva_los_headers_de_seguridad():
    async with _cliente(_app()) as c:
        r = await c.get("/x")
    assert r.headers["x-frame-options"] == "DENY"


async def test_verificacion_desactivada_deja_pasar_sin_marcar():
    config = ConfigOrigen.desde_entorno({"ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO": "1"})
    async with _cliente(_app(config)) as c:
        r = await c.get("/x")
    assert r.status_code == 200
    assert r.json()["verificado"] is False


async def test_websocket_y_lifespan_no_se_tocan():
    llamadas = []

    async def interna(scope, receive, send):
        llamadas.append(scope["type"])

    mw = MiddlewareOrigenVerificado(interna, config=ConfigOrigen.desde_entorno(_entorno()))
    await mw({"type": "lifespan"}, None, None)
    assert llamadas == ["lifespan"]


async def test_websocket_sin_cabecera_se_rechaza():
    llamadas = []

    async def interna(scope, receive, send):
        llamadas.append(scope["type"])

    enviados = []

    async def enviar(m):
        enviados.append(m)

    mw = MiddlewareOrigenVerificado(interna, config=ConfigOrigen.desde_entorno(_entorno()))
    await mw({"type": "websocket", "path": "/ws", "headers": []}, None, enviar)
    assert llamadas == []
    assert enviados[0]["type"] == "websocket.close"


async def test_concurrencia_mezclada_no_cruza_el_estado():
    app = _app()
    async with _cliente(app) as c:
        pedidos = []
        for i in range(40):
            cabeceras = {NOMBRE: SECRETO} if i % 2 == 0 else {NOMBRE: "mal"}
            pedidos.append(c.get("/x", headers=cabeceras))
        respuestas = await asyncio.gather(*pedidos)
    assert [r.status_code for r in respuestas] == [200 if i % 2 == 0 else 403 for i in range(40)]


async def test_la_comparacion_es_en_tiempo_constante(monkeypatch):
    llamadas = []
    import turnos_seguridad_http.origen as modulo

    real = modulo.hmac.compare_digest

    def espia(a, b):
        llamadas.append((type(a), type(b)))
        return real(a, b)

    monkeypatch.setattr(modulo.hmac, "compare_digest", espia)
    async with _cliente(_app()) as c:
        await c.get("/x", headers={NOMBRE: "otra-cosa"})
    assert llamadas == [(bytes, bytes)]


async def test_el_secreto_no_se_loguea(caplog):
    caplog.set_level(logging.DEBUG)
    async with _cliente(_app()) as c:
        await c.get("/x", headers={NOMBRE: "intento-" + SECRETO})
        await c.get("/x", headers={NOMBRE: SECRETO})
    assert SECRETO not in caplog.text
