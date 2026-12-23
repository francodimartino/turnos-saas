"""El 422 de validación es un error de dominio fijo, el contrato lo declara así y nada de lo recibido se repite."""

import logging

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel, Field

from turnos_http import instalar_validacion

ERROR_FIJO = {"detail": {"codigo": "parametros_invalidos", "mensaje": "Los parámetros del pedido no son válidos."}}
VALOR_SECRETO = "valor-que-no-debe-volver-" + "x" * 20


class Entrada(BaseModel):
    nombre: str = Field(min_length=1, max_length=10)
    cantidad: int = Field(ge=0, le=5)


def _app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    instalar_validacion(app)

    @app.post("/cosas")
    async def crear(entrada: Entrada):
        return {"nombre": entrada.nombre}

    @app.get("/cosas")
    async def listar(limite: int = 10):
        return {"limite": limite}

    @app.get("/sin-parametros")
    async def sin_parametros():
        return {}

    return app


def _cliente(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://prueba")


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"nombre": "", "cantidad": 1},  # vacío
        {"nombre": VALOR_SECRETO, "cantidad": 1},  # pasa el largo máximo
        {"nombre": "a", "cantidad": 6},  # borde superior
        {"nombre": "a", "cantidad": -1},  # borde inferior
        {"nombre": "a", "cantidad": VALOR_SECRETO},
        {"nombre": ["a"], "cantidad": 1},
        {"nombre": None, "cantidad": None},
        [],
        "texto",
    ],
)
async def test_un_cuerpo_invalido_es_422_de_dominio_sin_lo_recibido(cuerpo, caplog):
    caplog.set_level(logging.DEBUG)
    async with _cliente(_app()) as c:
        r = await c.post("/cosas", json=cuerpo)
    assert r.status_code == 422
    assert r.json() == ERROR_FIJO
    assert VALOR_SECRETO not in r.text + caplog.text


async def test_json_roto_y_parametro_de_consulta_invalido_son_422_de_dominio():
    async with _cliente(_app()) as c:
        roto = await c.post("/cosas", content=b'{"nombre": ', headers={"Content-Type": "application/json"})
        consulta = await c.get("/cosas", params={"limite": VALOR_SECRETO})
    assert roto.status_code == consulta.status_code == 422
    assert roto.json() == consulta.json() == ERROR_FIJO
    assert VALOR_SECRETO not in consulta.text


async def test_el_error_no_tiene_loc_type_msg_ni_input():
    async with _cliente(_app()) as c:
        r = await c.post("/cosas", json={"nombre": VALOR_SECRETO, "cantidad": VALOR_SECRETO})
    assert set(r.json()["detail"]) == {"codigo", "mensaje"}
    for prohibida in ("loc", "msg", "input", "type", "ctx", "nombre", "cantidad"):
        assert prohibida not in r.text


async def test_un_pedido_valido_sigue_funcionando():
    async with _cliente(_app()) as c:
        r = await c.post("/cosas", json={"nombre": "ok", "cantidad": 5})
    assert r.status_code == 200 and r.json() == {"nombre": "ok"}


async def test_pedidos_concurrentes_invalidos_dan_todos_el_mismo_error():
    import asyncio

    async with _cliente(_app()) as c:
        respuestas = await asyncio.gather(*(c.post("/cosas", json={"nombre": i}) for i in range(20)))
    assert {r.status_code for r in respuestas} == {422}
    assert all(r.json() == ERROR_FIJO for r in respuestas)


def test_el_contrato_declara_el_422_como_error_de_dominio_y_no_como_httpvalidationerror():
    esquema = _app().openapi()
    componentes = esquema["components"]["schemas"]
    assert "HTTPValidationError" not in componentes and "ValidationError" not in componentes
    assert "HTTPValidationError" not in str(esquema)
    for operacion in (esquema["paths"]["/cosas"]["post"], esquema["paths"]["/cosas"]["get"]):
        ref = operacion["responses"]["422"]["content"]["application/json"]["schema"]["$ref"]
        assert ref == "#/components/schemas/ErrorOut"
    assert "422" not in esquema["paths"]["/sin-parametros"]["get"]["responses"]
    assert set(componentes["DetalleErrorOut"]["properties"]) == {"codigo", "mensaje"}
    assert componentes["ErrorOut"]["properties"]["detail"]["$ref"] == "#/components/schemas/DetalleErrorOut"


def test_el_contrato_es_estable_al_pedirlo_dos_veces():
    app = _app()
    assert app.openapi() == app.openapi()


def test_sin_rutas_con_422_no_agrega_los_esquemas_de_error():
    app = FastAPI()
    instalar_validacion(app)

    @app.get("/x")
    async def x():
        return {}

    assert "ErrorOut" not in app.openapi().get("components", {}).get("schemas", {})
