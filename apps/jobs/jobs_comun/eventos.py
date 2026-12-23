"""Los eventos de seguridad de los Cron Jobs (ARCHITECTURE.md §6.3), con el formato fijo de `turnos_observabilidad`.

Un job no tiene a una persona que actúe: sus eventos no llevan `actor_id` ni IP, así que no necesitan la clave de los
seudónimos. Nunca llevan datos personales: el negocio por su id y un motivo corto.

  ejecucion_job      cada corrida de un job, una vez (recurso: el nombre del job; motivo: cómo terminó si no fue limpia)
  borrado_datos      la purga de un negocio vencido (recurso `negocio`; motivo `purga`, o el paso que falló)
  fallo_integracion  lo que no respondió durante la purga (Auth Admin API, Google Calendar, almacenamiento, base)

`login_ok`, `login_fallido`, `mfa_fallido`, `acceso_denegado`, `cambio_permisos`, `baja_staff` y `acceso_admin_negocio`
no ocurren en un job.

En particular, un job nunca emite `acceso_denegado`: no escucha pedidos de nadie (ninguna puerta de entrada que rechace
a un tercero). Lo dispara el planificador de la plataforma, y entra a la base con su propia credencial; si esa
credencial o la base fallan, el hecho es `fallo_integracion` o una corrida fallida (`ejecucion_job`), no un acceso
denegado. Un test recorre los módulos de los jobs y comprueba que ninguno emite ese evento.
"""

import uuid
from typing import Any

from turnos_observabilidad import Resultado, TipoEvento, emitir_evento_seguridad

RECURSO_NEGOCIO = "negocio"
MOTIVO_OMITIDO = "otra_instancia_en_curso"
MOTIVO_CON_FALLOS = "con_fallos"
MOTIVO_CAIDO = "caido"


def ejecucion_job(job: str, *, ok: bool, motivo: str | None = None) -> None:
    """`job`: `purga` o `vencimiento`. `motivo`: `None` si la corrida fue limpia; si no, por qué no."""
    emitir_evento_seguridad(
        TipoEvento.EJECUCION_JOB,
        resultado=Resultado.OK if ok else Resultado.FALLIDO,
        recurso=job,
        motivo=motivo,
    )


def borrado_datos(tenant_id: uuid.UUID, *, hecho: bool, motivo: str = "purga") -> None:
    emitir_evento_seguridad(
        TipoEvento.BORRADO_DATOS,
        resultado=Resultado.OK if hecho else Resultado.FALLIDO,
        recurso=RECURSO_NEGOCIO,
        recurso_id=tenant_id,
        tenant_id=tenant_id,
        motivo=motivo,
    )


def fallo_integracion(tenant_id: Any, integracion: str, motivo: str) -> None:
    """`integracion`: `supabase_auth`, `google_calendar`, `almacenamiento` o `base_de_datos`."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )
