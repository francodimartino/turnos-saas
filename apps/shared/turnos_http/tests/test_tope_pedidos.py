"""Tope de pedidos por sesión (`turnos_http.tope_pedidos`)."""

import logging
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from turnos_http.tope_pedidos import LIMITE_SESION_DEFECTO, VENTANA_SEG, TopePorSesion, clave_de_sesion

_log = logging.getLogger("prueba.tope_pedidos")


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


def _identidad(*, session_id=None, user_id=None):
    return SimpleNamespace(session_id=session_id, user_id=user_id or uuid.uuid4())


def test_el_tope_por_defecto_es_de_300_pedidos_por_minuto():
    assert (LIMITE_SESION_DEFECTO, VENTANA_SEG) == (300, 60)


def test_pasado_el_cupo_responde_429_con_retry_after_hasta_que_pasa_la_ventana():
    reloj = Reloj()
    tope = TopePorSesion(2, log=_log, reloj=reloj)
    sesion = _identidad(session_id=uuid.uuid4())
    tope.contar_sesion(sesion)
    tope.contar_sesion(sesion)
    reloj.ahora += 19.5
    with pytest.raises(HTTPException) as error:
        tope.contar_sesion(sesion)
    assert error.value.status_code == 429
    assert error.value.detail == {
        "codigo": "demasiados_pedidos",
        "mensaje": "Hiciste demasiados pedidos seguidos. Esperá un momento y volvé a probar.",
    }
    assert error.value.headers == {"Retry-After": "41"}
    tope.contar_sesion(_identidad(session_id=uuid.uuid4(), user_id=sesion.user_id))  # otra sesión, otro cupo
    reloj.ahora += 41
    tope.contar_sesion(sesion)


def test_sin_session_id_cuenta_por_cuenta_y_la_clave_no_la_expone():
    cuenta, sesion = uuid.uuid4(), uuid.uuid4()
    assert clave_de_sesion(_identidad(user_id=cuenta)) == clave_de_sesion(_identidad(user_id=cuenta))
    clave = clave_de_sesion(_identidad(session_id=sesion, user_id=cuenta))
    assert clave != clave_de_sesion(_identidad(user_id=cuenta))
    assert str(sesion) not in clave and str(cuenta) not in clave


def test_el_aviso_sale_en_el_log_del_backend_sin_la_sesion(caplog):
    tope = TopePorSesion(1, log=_log)
    sesion = _identidad(session_id=uuid.uuid4())
    tope.contar_sesion(sesion)
    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException):
        tope.contar_sesion(sesion)
    [aviso] = [r for r in caplog.records if r.getMessage() == "tope_de_pedidos"]
    assert (aviso.name, aviso.motivo, aviso.codigo_error) == (_log.name, "sesion", "demasiados_pedidos")
    assert not hasattr(aviso, "tenant_id")
    assert str(sesion.session_id) not in str(vars(aviso))
