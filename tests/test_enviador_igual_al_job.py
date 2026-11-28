"""La política de reintentos del enviador es la del reescaneo del job de vencimiento: mismas variables y valores."""

import re
from pathlib import Path

from enviador_app.config import Config
from jobs_vencimiento.proceso import (
    ARRIENDO_OUTBOX_POR_DEFECTO,
    LOTE_OUTBOX_POR_DEFECTO,
    MAX_INTENTOS_OUTBOX_POR_DEFECTO,
)
from platform_notifications import BACKOFF_POR_DEFECTO

RAIZ = Path(__file__).resolve().parent.parent
ENTORNO = {
    "ENVIADOR_DATABASE_URL": "postgresql://enviador:x@h/postgres",
    "RESEND_API_KEY": "re_x",
    "EMAIL_REMITENTE": "avisos@agendemos.ar",
}


def test_los_valores_por_defecto_de_reintentos_y_dead_letter_son_los_del_job():
    c = Config.desde_entorno(ENTORNO)
    assert c.arriendo_seg == ARRIENDO_OUTBOX_POR_DEFECTO  # espera de una fila reprogramada y arriendo del reclamo
    assert c.max_intentos == MAX_INTENTOS_OUTBOX_POR_DEFECTO
    assert BACKOFF_POR_DEFECTO == (1, 5, 25)
    assert LOTE_OUTBOX_POR_DEFECTO >= 1


def test_las_dos_apps_leen_las_mismas_variables_y_el_enviador_no_agrega_otra_espera_de_reintento():
    job = (RAIZ / "apps/jobs/jobs_vencimiento/__main__.py").read_text(encoding="utf-8")
    enviador = (RAIZ / "apps/enviador/enviador_app/config.py").read_text(encoding="utf-8")
    for variable in ("OUTBOX_ARRIENDO_SEG", "OUTBOX_MAX_INTENTOS"):
        assert variable in job and variable in enviador
    assert not re.search(r"OUTBOX_REINTENTO", enviador)


async def test_una_fila_reprogramada_espera_lo_mismo_en_el_enviador_y_en_el_job():
    """Los dos le piden a la base `pending` con el arriendo como espera (`complete_notification_outbox`)."""
    job = (RAIZ / "apps/jobs/jobs_vencimiento/proceso.py").read_text(encoding="utf-8")
    assert "max_intentos,\n                arriendo," in job or "max_intentos, arriendo" in re.sub(r"\s+", " ", job)
    app = (RAIZ / "apps/enviador/enviador_app/app.py").read_text(encoding="utf-8")
    assert "reintento_seg=config.arriendo_seg" in app
