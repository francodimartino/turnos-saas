"""Motivo obligatorio para ver datos personales de un negocio (impersonación de solo lectura).

Todo acceso del admin a los turnos, clientes, servicios, profesionales o packs de un negocio declara por qué: sin
motivo la vista no se abre y no se escribe nada. El motivo (1 a 500 caracteres, sin datos personales) queda en la
metadata de la fila de `audit_log` que cada vista deja antes de leer. Sin FastAPI: lanza `MotivoInvalido`
(422 `motivo_invalido`, `errores.py`) y nunca repite el valor recibido.
"""

from typing import Any

from platform_admin import MotivoInvalido

MOTIVO_MAXIMO = 500


def validar_motivo_de_acceso(motivo: Any) -> str:
    if not isinstance(motivo, str) or not motivo.strip():
        raise MotivoInvalido("motivo: es obligatorio y no puede estar vacío")
    limpio = motivo.strip()
    if len(limpio) > MOTIVO_MAXIMO:
        raise MotivoInvalido(f"motivo: máximo {MOTIVO_MAXIMO} caracteres")
    return limpio
