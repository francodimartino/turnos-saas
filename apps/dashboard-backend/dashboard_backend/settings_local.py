"""Dominio de los settings del local (`tenants.settings`, ARCHITECTURE.md §2.10, §3.2): sin FastAPI.

Las reglas y la orquestación de la lectura y la mezcla de settings viven acá; `rutas_settings` solo traduce HTTP y
los errores de dominio de este módulo (`ErrorLocalInexistente`, `ErrorSettingsDemasiadoGrandes`) a respuestas.

La mezcla es de primer nivel: cada clave enviada reemplaza a la existente y `None` la elimina; lo que no se menciona
queda como está. La escritura es solo `UPDATE tenants SET settings` sobre la fila del tenant de la sesión (único grant
de escritura de `dashboard_service` sobre `tenants`). El tope de `MAX_BYTES_SETTINGS` se aplica sobre el resultado de
la mezcla, no solo sobre el parche: sin eso, parches chicos repetidos lo inflarían.
"""

import json
from typing import Any
from uuid import UUID

from platform_audit import registrar
from turnos_dominio.limites import ANTICIPACION_MAXIMA_DIAS, interpretar_de_json
from turnos_dominio.settings_tenant import (
    CLAVE_ANTICIPACION_MAXIMA,
    MAX_BYTES_SETTINGS,
    SettingInvalido,
    validar_valor_de_setting,
)
from turnos_dominio.texto_publico import ErrorTextoPublico, validar_textos_publicos

CODIGO_SETTINGS_INVALIDOS = "settings_invalidos"

# `for update` serializa dos PATCH simultáneos del mismo tenant: la mezcla no pierde cambios.
SQL_LEER = "select settings from public.tenants where id = $1"
SQL_LEER_PARA_ACTUALIZAR = SQL_LEER + " for update"
SQL_ESCRIBIR = "update public.tenants set settings = $2::jsonb where id = $1 returning settings"

__all__ = [
    "MAX_BYTES_SETTINGS",
    "SQL_ESCRIBIR",
    "SQL_LEER",
    "SQL_LEER_PARA_ACTUALIZAR",
    "CODIGO_SETTINGS_INVALIDOS",
    "ErrorLocalInexistente",
    "ErrorSettingInvalido",
    "ErrorSettingsDemasiadoGrandes",
    "ErrorTextoPublicoInvalido",
    "con_anticipacion_efectiva",
    "leer_settings",
    "mezclar",
    "modificar_settings",
]


class ErrorLocalInexistente(Exception):
    """La fila del tenant no existe (o la sesión no la ve)."""


class ErrorSettingsDemasiadoGrandes(Exception):
    """El resultado de la mezcla superaría `MAX_BYTES_SETTINGS`."""


class ErrorSettingInvalido(Exception):
    """Una clave con regla propia (el logo, la anticipación máxima) no la cumple; el mensaje nombra la clave, nunca el
    valor. `codigo` es el código estable de la regla (`settings_invalidos` si la regla no tiene uno propio)."""

    def __init__(self, mensaje: str, codigo: str = CODIGO_SETTINGS_INVALIDOS) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


class ErrorTextoPublicoInvalido(Exception):
    """Un texto que ve el público (la dirección) lleva HTML o un link; el mensaje nombra la clave, nunca el valor."""


def con_anticipacion_efectiva(settings: dict[str, Any]) -> dict[str, Any]:
    """Copia de `settings` con `booking_max_advance_days` siempre presente: el valor del negocio o el default (90).

    Es lo que el panel muestra; en la base el default no se guarda. Mismo criterio que la lectura única del dominio
    (`anticipacion_maxima_dias`): un valor guardado que no es un entero válido en rango rige como el default.
    """
    return {
        **settings,
        CLAVE_ANTICIPACION_MAXIMA: interpretar_de_json(
            settings.get(CLAVE_ANTICIPACION_MAXIMA), ANTICIPACION_MAXIMA_DIAS
        ),
    }


def como_dict(valor: Any) -> dict[str, Any]:
    """asyncpg devuelve jsonb como texto salvo que se registre un codec; se acepta de las dos formas."""
    return json.loads(valor) if isinstance(valor, str) else dict(valor)


def mezclar(actuales: dict[str, Any], cambios: dict[str, Any]) -> dict[str, Any]:
    """Settings resultantes de aplicar `cambios` sobre `actuales` (no modifica los argumentos)."""
    nuevos = dict(actuales)
    for clave, valor in cambios.items():
        if valor is None:
            nuevos.pop(clave, None)
        else:
            nuevos[clave] = valor
    if len(json.dumps(nuevos)) > MAX_BYTES_SETTINGS:
        raise ErrorSettingsDemasiadoGrandes
    return nuevos


async def leer_settings(conn: Any, tenant_id: UUID) -> dict[str, Any]:
    fila = await conn.fetchrow(SQL_LEER, tenant_id)
    if fila is None:
        raise ErrorLocalInexistente
    return como_dict(fila["settings"])


async def modificar_settings(conn: Any, tenant_id: UUID, cambios: dict[str, Any]) -> dict[str, Any]:
    """Aplica la mezcla y la audita en la misma transacción: si el audit falla, el cambio se revierte.

    El registro lleva solo las claves tocadas, nunca los valores.
    """
    fila = await conn.fetchrow(SQL_LEER_PARA_ACTUALIZAR, tenant_id)
    if fila is None:
        raise ErrorLocalInexistente
    # Reglas que dependen del tenant de la sesión (el logo tiene que ser el propio): se rechazan antes de la base.
    for clave, valor in cambios.items():
        try:
            validar_valor_de_setting(clave, valor, tenant_id)
        except SettingInvalido as e:
            raise ErrorSettingInvalido(str(e), e.codigo) from None
        except ValueError as e:
            raise ErrorSettingInvalido(str(e)) from None
    try:
        validar_textos_publicos(cambios)
    except ErrorTextoPublico as e:
        raise ErrorTextoPublicoInvalido(str(e)) from None
    nuevos = mezclar(como_dict(fila["settings"]), cambios)
    escrita = await conn.fetchrow(SQL_ESCRIBIR, tenant_id, json.dumps(nuevos))
    await registrar(conn, "settings_updated", "tenants", tenant_id, {"claves": sorted(cambios)})
    return como_dict(escrita["settings"])
