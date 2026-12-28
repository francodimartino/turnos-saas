"""Regresión a nivel servicio: con la configuración de producción, un JWT con emisor ajeno o sin emisor es 401."""

from typing import Annotated

import jwt
import pytest
from fastapi import Depends
from platform_auth import VerificadorJWT

from dashboard_backend.app import crear_app
from dashboard_backend.dependencias import Transaccion
from dashboard_backend.tests.soporte import (
    ORIGEN,
    SECRETO,
    PoolFalso,
    SupabaseSimulado,
    config_prueba,
    http,
    token,
)

EMISOR = "https://proyecto.supabase.co/auth/v1"
ENTORNO_PRODUCCION = {"RENDER": "true", "SUPABASE_JWT_SECRET": SECRETO, "SUPABASE_JWT_ISSUER": EMISOR}


def _app_de_produccion():
    verificador = VerificadorJWT.desde_entorno(ENTORNO_PRODUCCION)
    app = crear_app(
        config_prueba(),
        verificador=verificador,
        pool=PoolFalso(),
        cliente_auth=SupabaseSimulado().cliente(),
        configurar_observabilidad=False,
    )

    @app.get("/prueba/autenticado")
    async def autenticado(tx: Annotated[Transaccion, Depends(app.state.dependencias.tx)]):
        return {"ok": True}

    return app


def _token_con(**claims_extra):
    """Token válido de soporte, con el `iss` indicado (`...` lo quita), firmado con el secreto del verificador."""
    claims = jwt.decode(token(tenant_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"), options={"verify_signature": False})
    claims.update(claims_extra)
    claims = {k: v for k, v in claims.items() if v is not ...}
    return jwt.encode(claims, SECRETO, algorithm="HS256")


async def _pedir(app, jwt_firmado):
    async with http(app) as c:
        galleta = f"__Host-dash_acceso={jwt_firmado}"
        return await c.get("/prueba/autenticado", headers={"Origin": ORIGEN, "Cookie": galleta})


@pytest.mark.parametrize("iss", ["https://atacante.example/auth/v1", ...])
async def test_token_con_emisor_ajeno_o_sin_emisor_es_401(iss):
    r = await _pedir(_app_de_produccion(), _token_con(iss=iss))
    assert r.status_code == 401


async def test_token_con_el_emisor_correcto_no_se_rechaza_por_emisor():
    r = await _pedir(_app_de_produccion(), _token_con(iss=EMISOR))
    assert r.status_code == 200
