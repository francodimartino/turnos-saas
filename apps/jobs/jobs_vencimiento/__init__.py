"""Job de vencimiento de turnos y cambios de horario, y poda de sesiones y outbox, cada 15 minutos
(ARCHITECTURE.md §5.4.1).

Corre con el rol `scheduler_job`: `python -m jobs_vencimiento`. Vence y encola los avisos; no envía nada (los envía el
servicio enviador).
"""

from jobs_vencimiento.proceso import Resultado, ejecutar, ejecutar_unico, reportar_a_sentry

__all__ = ["Resultado", "ejecutar", "ejecutar_unico", "reportar_a_sentry"]
