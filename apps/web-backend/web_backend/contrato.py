"""El contrato OpenAPI del servicio: lo que FastAPI genera de las rutas más los cuerpos que se leen a mano.

Las rutas que validan el cuerpo después de la sesión no lo declaran como parámetro (FastAPI lo validaría antes y
respondería 422 a quien no tiene sesión). Su `openapi_extra` (ver `peticion.cuerpo_json`) apunta a un esquema que acá se
suma a los componentes. El contrato solo se arma en proceso (`app.openapi()`): el servicio no lo publica.
"""

from typing import Any

from fastapi import FastAPI

from web_backend.peticion import CUERPOS_LEIDOS_A_MANO

PLANTILLA_REF = "#/components/schemas/{model}"


def declarar_cuerpos(app: FastAPI) -> None:
    """Hace que `app.openapi()` incluya los esquemas de los cuerpos que las rutas leen a mano."""
    generar = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            esquema = generar()
            componentes = esquema.setdefault("components", {}).setdefault("schemas", {})
            for nombre, modelo in CUERPOS_LEIDOS_A_MANO.items():
                propio = modelo.model_json_schema(ref_template=PLANTILLA_REF)
                componentes.update(propio.pop("$defs", {}))
                componentes[nombre] = propio
        return app.openapi_schema or {}

    app.openapi = openapi  # type: ignore[method-assign]
