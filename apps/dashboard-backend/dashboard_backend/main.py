"""Punto de entrada de producción: `uvicorn dashboard_backend.main:crear_app_desde_entorno --factory`."""

import os

import httpx
from fastapi import FastAPI
from platform_auth import SupabaseAuthAdmin, VerificadorJWT
from platform_notifications import base_url_api
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_email import ClienteEmail
from turnos_seguridad_http import transporte_seguro_para

from dashboard_backend.app import crear_app
from dashboard_backend.calendario import config_google_desde_entorno
from dashboard_backend.config import Config

BUCKET_LOGOS = "logos"
TIMEOUT_STORAGE_SEG = 10.0
TIMEOUT_AUTH_ADMIN_SEG = 10.0


def crear_app_desde_entorno() -> FastAPI:
    """Lee y valida el entorno (falla al arrancar si algo falta o es inseguro) y arma la app."""
    config = Config.desde_entorno(os.environ)
    verificador = VerificadorJWT.desde_entorno(
        os.environ, transporte=transporte_seguro_para(os.environ.get("SUPABASE_JWKS_URL") or "")
    )
    config_google = config_google_desde_entorno()  # falla al arrancar si quedó a medias o es insegura
    base_url_telegram = base_url_api(os.environ)  # solo http hacia una máquina local; otro valor impide arrancar
    # Cliente de la Auth Admin API (invitar al staff): se crea una vez; falla al arrancar si faltan las variables.
    # El cliente HTTP sale por `TransporteSeguro` con el host de `SUPABASE_URL`; vive lo que el proceso.
    http_auth_admin = httpx.AsyncClient(
        timeout=TIMEOUT_AUTH_ADMIN_SEG, transport=transporte_seguro_para(os.environ.get("SUPABASE_URL") or "")
    )
    cliente_admin = SupabaseAuthAdmin.desde_entorno(os.environ, http=http_auth_admin)
    # Cliente de Supabase Storage para el logo: URL y clave se validan acá, al arrancar, con timeout explícito.
    almacenamiento = ClienteAlmacenamiento(
        config.supabase_url, os.environ["SUPABASE_SERVICE_ROLE_KEY"], bucket=BUCKET_LOGOS, timeout=TIMEOUT_STORAGE_SEG
    )
    # Cliente de email de la cuenta (cambio de email): se crea una vez; sin config (solo desarrollo) no hay cliente.
    cliente_email = ClienteEmail(config.email) if config.email is not None else None
    return crear_app(
        config,
        verificador=verificador,
        cliente_admin=cliente_admin,
        almacenamiento=almacenamiento,
        cliente_email=cliente_email,
        config_google=config_google,
        base_url_telegram=base_url_telegram,
        clientes_http=(http_auth_admin,),
    )
