"""Punto de entrada de producción: `uvicorn admin_backend.main:crear_app_desde_entorno --factory`."""

import os

import httpx
from fastapi import FastAPI
from platform_auth import SupabaseAuthAdmin, VerificadorJWT
from turnos_email import ClienteEmail
from turnos_seguridad_http import transporte_seguro_para

from admin_backend.app import crear_app
from admin_backend.config import Config

TIMEOUT_AUTH_ADMIN_SEG = 10.0


def crear_app_desde_entorno() -> FastAPI:
    """Lee y valida el entorno (falla al arrancar si algo falta o es inseguro) y arma la app.

    La `service_role` (`SUPABASE_SERVICE_ROLE_KEY`) la toma `SupabaseAuthAdmin`, el único cliente de la Auth Admin API,
    que se crea acá una sola vez.
    """
    config = Config.desde_entorno(os.environ)
    verificador = VerificadorJWT.desde_entorno(
        os.environ, transporte=transporte_seguro_para(os.environ.get("SUPABASE_JWKS_URL") or "")
    )
    # El cliente HTTP sale por `TransporteSeguro` con el host de `SUPABASE_URL`; vive lo que el proceso.
    http_auth_admin = httpx.AsyncClient(
        timeout=TIMEOUT_AUTH_ADMIN_SEG, transport=transporte_seguro_para(os.environ.get("SUPABASE_URL") or "")
    )
    cliente_auth_admin = SupabaseAuthAdmin.desde_entorno(os.environ, http=http_auth_admin)
    cliente_email = ClienteEmail(config.email) if config.email is not None else None
    return crear_app(
        config,
        verificador=verificador,
        cliente_auth_admin=cliente_auth_admin,
        clientes_http=(http_auth_admin,),
        cliente_email=cliente_email,
    )
