"""Qué hace la limpieza diaria con un evento anotado de un turno: la regla de `calendar_scrub_debe_limpiarse`, en
Python. La usan la prueba de traspasos encadenados (sin base) y la de integración que la compara con la función real,
para que no se separen.

La decisión sale del turno como está hoy, no de lo que digan las anotaciones (motivo, persona u orden).
"""

from turnos_negocio.calendario import id_evento_de_turno


def ids_vigentes(turno_id, guardado, traspaso):
    """`calendar_ids_vigentes`."""
    if guardado is None:
        return (traspaso or turno_id.hex,)
    return (guardado, id_evento_de_turno(turno_id, guardado))


def accion(*, turno_id, estado, guardado, traspaso, evento, conexion, conexion_actual, anonimizada=False):
    """`conexion` es la de la limpieza; se le pasa `None` si no hay o si ya no existe."""
    vigente = (
        estado in ("confirmed", "completed")
        and evento in ids_vigentes(turno_id, guardado, traspaso)
        and (conexion is None or conexion == conexion_actual)
    )
    if not vigente:
        return "borrar"
    return "anonimizar" if anonimizada else "vigente"
