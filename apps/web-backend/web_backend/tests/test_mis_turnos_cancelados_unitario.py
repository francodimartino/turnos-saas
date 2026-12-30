"""Los turnos propios que no salieron: rechazado (con motivo), vencido sin respuesta y cancelado."""

import uuid
from datetime import timedelta

from web_backend.tests.soporte import (
    AHORA,
    PROFESIONAL_1,
    PROFESIONAL_2,
    SERVICIO_1,
    SERVICIO_2,
    TENANT_A,
    TENANT_B,
    http,
)
from web_backend.tests.test_reservas_unitario import OTRO_EMAIL, _entrar, _escenario


def _cancelado(pool, ficha, cierre, motivo=None, dias=2, tenant=TENANT_A):
    profesional, servicio = (PROFESIONAL_1, SERVICIO_1) if tenant == TENANT_A else (PROFESIONAL_2, SERVICIO_2)
    inicio = AHORA + timedelta(days=dias)
    turno = {
        "id": uuid.uuid4(),
        "tenant_id": tenant,
        "end_customer_id": ficha,
        "service_id": servicio,
        "professional_id": profesional,
        "inicio": inicio,
        "fin": inicio + timedelta(minutes=30),
        "status": "cancelled",
        "cierre": cierre,
        "motivo_rechazo": motivo,
    }
    pool.conn.reservas.bookings.append(turno)
    return turno


def _ficha(pool, tenant=TENANT_A):
    """La ficha de la sesión abierta en ese negocio."""
    return next(s["end_customer_id"] for s in pool.conn.acceso.sesiones if s["tenant_id"] == tenant)


async def _mis_turnos(app, cookie, slug="sol"):
    r = await http(app).get(f"/negocios/{slug}/mis-turnos", headers=cookie)
    assert r.status_code == 200, r.text
    return r.json()


async def test_distingue_rechazado_vencido_y_cancelado():
    app, pool = _escenario()
    cookie = await _entrar(app)
    ficha = _ficha(pool)
    rechazado = _cancelado(pool, ficha, "rechazado", "No atendemos ese día", dias=3)
    sin_motivo = _cancelado(pool, ficha, "rechazado", dias=4)
    vencido = _cancelado(pool, ficha, "vencido", dias=2)
    cancelado = _cancelado(pool, ficha, None, dias=1)  # también los anteriores a la marca
    cuerpo = await _mis_turnos(app, cookie)
    assert cuerpo["turnos"] == []  # los vigentes no cambian
    vistos = {t["id"]: (t["desenlace"], t["motivo"]) for t in cuerpo["cancelados"]}
    assert vistos == {
        str(rechazado["id"]): ("rechazado", "No atendemos ese día"),
        str(sin_motivo["id"]): ("rechazado", None),
        str(vencido["id"]): ("vencido", None),
        str(cancelado["id"]): ("cancelado", None),
    }
    assert set(cuerpo["cancelados"][0]) == {"id", "servicio", "profesional", "inicio", "fin", "desenlace", "motivo"}


async def test_un_turno_viejo_deja_de_mostrarse():
    app, pool = _escenario()
    cookie = await _entrar(app)
    ficha = _ficha(pool)
    _cancelado(pool, ficha, "vencido", dias=-8)
    reciente = _cancelado(pool, ficha, "vencido", dias=-6)
    assert [t["id"] for t in (await _mis_turnos(app, cookie))["cancelados"]] == [str(reciente["id"])]


async def test_no_se_ven_los_de_otra_persona_ni_los_de_otro_negocio():
    app, pool = _escenario()
    cookie_a = await _entrar(app)
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    propio = _cancelado(pool, _ficha(pool), "rechazado", "motivo de A")
    _cancelado(pool, uuid.uuid4(), "rechazado", "de otra persona")
    ajeno = _cancelado(pool, _ficha(pool, TENANT_B), "rechazado", "motivo de B", tenant=TENANT_B)
    assert [t["id"] for t in (await _mis_turnos(app, cookie_a))["cancelados"]] == [str(propio["id"])]
    assert [t["id"] for t in (await _mis_turnos(app, cookie_b, "luna"))["cancelados"]] == [str(ajeno["id"])]
