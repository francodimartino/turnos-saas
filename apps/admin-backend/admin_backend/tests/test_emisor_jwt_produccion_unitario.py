"""Regresión a nivel servicio: con la configuración de producción, un JWT con emisor ajeno o sin emisor es 401."""

import jwt
import pytest
from platform_auth import VerificadorJWT

from admin_backend.app import crear_app
from admin_backend.tests.soporte import SECRETO, AuthAdminFalso, PoolFalso, config_prueba, http, token

EMISOR = "https://proyecto.supabase.co/auth/v1"
ENTORNO_PRODUCCION = {"RENDER": "true", "SUPABASE_JWT_SECRET": SECRETO, "SUPABASE_JWT_ISSUER": EMISOR}


def _app_de_produccion():
    return crear_app(
        config_prueba(),
        verificador=VerificadorJWT.desde_entorno(ENTORNO_PRODUCCION),
        pool=PoolFalso(),
        pool_readonly=PoolFalso(),
        cliente_auth_admin=AuthAdminFalso(),
        configurar_observabilidad=False,
    )


def _token_con(**claims_extra):
    """Token válido de soporte, con el `iss` indicado (`...` lo quita), firmado con el secreto del verificador."""
    claims = jwt.decode(token(), options={"verify_signature": False})
    claims.update(claims_extra)
    claims = {k: v for k, v in claims.items() if v is not ...}
    return jwt.encode(claims, SECRETO, algorithm="HS256")


async def _pedir(jwt_firmado):
    async with http(_app_de_produccion()) as c:
        return await c.get("/tenants", headers={"Authorization": f"Bearer {jwt_firmado}"})


@pytest.mark.parametrize("iss", ["https://atacante.example/auth/v1", ...])
async def test_token_con_emisor_ajeno_o_sin_emisor_es_401(iss):
    assert (await _pedir(_token_con(iss=iss))).status_code == 401


async def test_token_con_el_emisor_correcto_no_se_rechaza_por_emisor():
    assert (await _pedir(_token_con(iss=EMISOR))).status_code != 401
