"""Los eventos de seguridad del bot (ARCHITECTURE.md §6.3), sin FastAPI.

Cada función emite un evento del catálogo de `turnos_observabilidad` con los datos de este servicio. Nunca llevan el
mensaje de la persona, su id de chat, teléfono, nombre ni IP.

El `actor_id` es el seudónimo del **id de la ficha** (`end_customers.id`) de quien escribe, el mismo identificador
estable que usa el web-backend: nunca el id del chat de Telegram. Los eventos del webhook que no vienen de una persona
(la clave o el secreto equivocados) no tienen actor.

  acceso_denegado    el webhook rechazó el pedido: la clave no es de ningún negocio activo, o el secreto de la cabecera
                     no coincide (o la credencial de la integración no sirve)
  borrado_datos      una persona pidió por el chat que se borren sus datos y quedaron anonimizados
  fallo_integracion  la base no respondió

El bot no tiene otra puerta que rechace con 401 o 403: el webhook es su única ruta con ese tipo de rechazo (el resto
de las respuestas de error son 404, 405, 413 o 422, que no son un acceso denegado).

`login_ok`, `login_fallido`, `mfa_fallido`, `cambio_permisos`, `baja_staff`, `acceso_admin_negocio` y `ejecucion_job` no
ocurren en este servicio.
"""

import uuid
from typing import Any

from turnos_observabilidad import (
    ActorEvento,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    emitir_evento_seguridad,
)

RECURSO_WEBHOOK = "webhook"
RECURSO_DATOS_PROPIOS = "datos_propios"

MOTIVO_CLAVE_DESCONOCIDA = "clave_desconocida"
MOTIVO_SECRET_INVALIDO = "secret_invalido"  # noqa: S105 - código de un motivo, no un secreto
MOTIVO_CREDENCIAL_INVALIDA = "credencial_invalida"


def acceso_denegado(tenant_id: Any, motivo: str) -> None:
    emitir_evento_seguridad(
        TipoEvento.ACCESO_DENEGADO,
        resultado=Resultado.DENEGADO,
        recurso=RECURSO_WEBHOOK,
        tenant_id=tenant_id,
        motivo=motivo,
    )


def borrado_datos(tenant_id: uuid.UUID, ficha_id: uuid.UUID) -> None:
    emitir_evento_seguridad(
        TipoEvento.BORRADO_DATOS,
        resultado=Resultado.OK,
        recurso=RECURSO_DATOS_PROPIOS,
        actor=ActorEvento(TipoIdentidad.FICHA_CLIENTE, ficha_id),
        tenant_id=tenant_id,
        motivo="anonimizacion",
    )


def fallo_integracion(tenant_id: Any, integracion: str, motivo: str) -> None:
    """`integracion`: `base_de_datos`."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )
