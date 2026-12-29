"""Cliente del proxy de Supabase Auth (GoTrue) compartido por dashboard-backend y admin-backend.

El navegador nunca habla con Supabase (ARCHITECTURE.md §3.1.5): cada backend usa este cliente, con la anon key.
"""

from turnos_supabase_proxy.cliente import (
    AuthNoDisponible,
    ClienteSupabaseAuth,
    CodigoMFAInvalido,
    ContrasenaDebil,
    CredencialesInvalidas,
    EnlaceDeRecuperacionInvalido,
    EnrolamientoTOTP,
    ErrorSupabaseAuth,
    InvitacionInvalida,
    LimiteExcedido,
    MFAYaConfigurada,
    MismaContrasena,
    SesionesNoCerradas,
    SesionExpirada,
    SolicitudRechazada,
    TokensSesion,
    para_gotrue,
)

__all__ = [
    "AuthNoDisponible",
    "ClienteSupabaseAuth",
    "CodigoMFAInvalido",
    "ContrasenaDebil",
    "CredencialesInvalidas",
    "EnlaceDeRecuperacionInvalido",
    "EnrolamientoTOTP",
    "ErrorSupabaseAuth",
    "InvitacionInvalida",
    "LimiteExcedido",
    "MFAYaConfigurada",
    "MismaContrasena",
    "SesionExpirada",
    "SesionesNoCerradas",
    "SolicitudRechazada",
    "TokensSesion",
    "para_gotrue",
]
