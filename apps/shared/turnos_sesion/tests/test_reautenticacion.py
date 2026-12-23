"""La regla compartida de la reautenticación con TOTP reciente: ventana inclusiva, sin marca y reloj desfasado."""

import uuid

import pytest
from platform_auth import IdentidadJWT

from turnos_sesion.reautenticacion import (
    REAUTENTICACION_TOTP_DEFECTO_SEG,
    TOLERANCIA_RELOJ_SEG,
    ReautenticacionRequerida,
    exigir_totp_reciente,
)

VENTANA = 120


def _identidad(totp_en):
    return IdentidadJWT(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        is_owner=True,
        is_platform_admin=False,
        aal="aal2",
        totp_en=totp_en,
    )


def test_la_ventana_por_defecto_es_de_cinco_minutos():
    assert REAUTENTICACION_TOTP_DEFECTO_SEG == 300


def test_el_borde_de_la_ventana_es_inclusivo():
    exigir_totp_reciente(_identidad(1000.0), ahora=1000.0 + VENTANA, ventana_seg=VENTANA)
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(1000.0), ahora=1000.0 + VENTANA + 0.001, ventana_seg=VENTANA)


def test_sin_marca_se_pide_siempre():
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(None), ahora=1000.0, ventana_seg=VENTANA)


def test_una_marca_en_el_futuro_se_tolera_poco():
    exigir_totp_reciente(_identidad(1000.0 + TOLERANCIA_RELOJ_SEG), ahora=1000.0, ventana_seg=VENTANA)
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(1000.0 + TOLERANCIA_RELOJ_SEG + 1), ahora=1000.0, ventana_seg=VENTANA)


def test_el_mensaje_no_lleva_datos():
    with pytest.raises(ReautenticacionRequerida) as e:
        exigir_totp_reciente(_identidad(None), ahora=1000.0, ventana_seg=VENTANA)
    assert "@" not in str(e.value) and str(_identidad(None).user_id) not in str(e.value)
