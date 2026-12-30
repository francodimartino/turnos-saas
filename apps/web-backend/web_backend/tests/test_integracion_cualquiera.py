"""Reservar sin elegir profesional y los horarios cercanos, contra Postgres real con el rol `web_reservas`: la agenda de
varios profesionales, la carga del día en la zona del negocio y los pedidos simultáneos con conexiones distintas."""

import uuid
from datetime import timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http  # noqa: E402
from web_backend.tests.test_integracion import _hora  # noqa: E402
from web_backend.tests.test_integracion_cambios import _mover, _reservar_turno  # noqa: E402
from web_backend.tests.test_integracion_carreras import CANTIDAD, _ip, _juntos, _sesiones  # noqa: E402
from web_backend.tests.test_integracion_reservas import (  # noqa: E402
    _apps_concurrentes,
    _inicio,
    _proximo_lunes,
    _reservar,
    _segundo_profesional,
    _sesion,
)

escenario = _res.escenario
servicio = _res.servicio

SQL_REPARTO = """
select p.name, count(*) as turnos
from public.bookings b join public.professionals p on p.id = b.professional_id
where b.tenant_id = $1 and b.status <> 'cancelled'
group by p.name
"""


async def _reparto(db, escenario) -> dict[str, int]:
    return {f["name"]: f["turnos"] for f in await db.fetch(SQL_REPARTO, escenario["a"])}


async def _turno_directo(db, escenario, profesional, inicio, *, status="confirmed"):
    cliente = await db.fetchval("insert into public.end_customers (tenant_id) values ($1) returning id", escenario["a"])
    await db.execute(
        "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, tstzrange($5, $6), $7)",
        escenario["a"],
        cliente,
        escenario["servicio_a"],
        profesional,
        inicio,
        inicio + timedelta(minutes=30),
        status,
    )


async def _bloquear(db, escenario, profesional, desde: str, hasta: str):
    await db.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, $2, tstzrange($3, $4))",
        escenario["a"],
        profesional,
        _hora(_proximo_lunes(), desde),
        _hora(_proximo_lunes(), hasta),
    )


async def _horas_libres(app, escenario, **params) -> list[str]:
    r = await http(app).get(
        f"/negocios/{escenario['slug_a']}/huecos",
        params={
            "servicio_id": str(escenario["servicio_a"]),
            "desde": _proximo_lunes(),
            "hasta": _proximo_lunes(),
            **params,
        },
    )
    assert r.status_code == 200, r.text
    return [h["inicio"][11:16] for h in r.json()["huecos"]]


def _ofrecidas(respuesta) -> list[tuple[str, str]]:
    assert respuesta.status_code == 409, respuesta.text
    detalle = respuesta.json()["detail"]
    assert detalle["codigo"] == "horario_ocupado"
    return [(a["inicio"][11:16], a["profesional"]) for a in detalle["alternativas"]]


async def test_los_horarios_sin_profesional_unen_las_agendas_con_sus_turnos_y_bloqueos(
    servicio, escenario, db_superuser
):
    bruno = await _segundo_profesional(db_superuser, escenario)
    await _turno_directo(db_superuser, escenario, escenario["profesional_a"], _hora(_proximo_lunes(), "09:00"))
    await _turno_directo(db_superuser, escenario, bruno, _hora(_proximo_lunes(), "10:00"))
    await _bloquear(db_superuser, escenario, bruno, "09:00", "09:30")
    await _bloquear(db_superuser, escenario, None, "11:00", "12:00")  # de todo el local: vale para los dos
    horas = await _horas_libres(servicio, escenario)
    assert "09:00" not in horas and "10:00" in horas and "09:30" in horas
    assert not [h for h in horas if h >= "10:45"]
    de_ana = await _horas_libres(servicio, escenario, profesional_id=str(escenario["profesional_a"]))
    assert "09:00" not in de_ana and "09:30" in de_ana


async def test_la_carga_es_la_del_dia_del_negocio_y_no_cuenta_los_cancelados(servicio, escenario, db_superuser):
    bruno = await _segundo_profesional(db_superuser, escenario)
    ana = escenario["profesional_a"]
    lunes = _proximo_lunes()
    # Ana: un turno el lunes. Bruno: dos el domingo a la noche (ya es lunes en UTC) y dos cancelados el lunes.
    await _turno_directo(db_superuser, escenario, ana, _hora(lunes, "09:00"))
    for hora in ("22:00", "23:00"):
        await _turno_directo(db_superuser, escenario, bruno, _hora(lunes, hora) - timedelta(days=1))
    for hora in ("09:00", "09:30"):
        await _turno_directo(db_superuser, escenario, bruno, _hora(lunes, hora), status="cancelled")
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token, profesional_id=...)
    assert r.status_code == 201, r.text
    assert r.json()["profesional"] == "Bruno"


async def test_veinte_reservas_simultaneas_sin_profesional_ocupan_a_cada_uno_una_sola_vez(
    conectar_como, escenario, db_superuser
):
    await _segundo_profesional(db_superuser, escenario)
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    tokens = await _sesiones(apps, escenario, "cualquiera")
    respuestas = await _juntos(
        *[
            _reservar(app, escenario, token, ip=_ip(n), profesional_id=..., telefono=f"11 5555-02{n:02d}")
            for n, (app, token) in enumerate(zip(apps, tokens, strict=True))
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [201] * 2 + [409] * (CANTIDAD - 2)
    assert {r.json()["profesional"] for r in respuestas if r.status_code == 201} == {"Ana", "Bruno"}
    assert await _reparto(db_superuser, escenario) == {"Ana": 1, "Bruno": 1}


async def test_las_reservas_simultaneas_de_horarios_distintos_se_reparten_parejo(
    conectar_como, escenario, db_superuser
):
    await _segundo_profesional(db_superuser, escenario)
    horas = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    apps = await _apps_concurrentes(conectar_como, len(horas))
    tokens = await _sesiones(apps, escenario, "reparto")
    respuestas = await _juntos(
        *[
            _reservar(app, escenario, token, ip=_ip(n), profesional_id=..., inicio=_inicio(hora))
            for n, (app, token, hora) in enumerate(zip(apps, tokens, horas, strict=True))
        ]
    )
    assert [r.status_code for r in respuestas] == [201] * len(horas)
    assert await _reparto(db_superuser, escenario) == {"Ana": 3, "Bruno": 3}


async def test_con_y_sin_profesional_a_la_vez_por_el_mismo_horario_nunca_se_reserva_dos_veces(
    conectar_como, escenario, db_superuser
):
    await _segundo_profesional(db_superuser, escenario)
    apps = await _apps_concurrentes(conectar_como, CANTIDAD)
    tokens = await _sesiones(apps, escenario, "mezcla")
    respuestas = await _juntos(
        *[
            _reservar(app, escenario, token, ip=_ip(n), **({"profesional_id": ...} if n % 2 else {}))
            for n, (app, token) in enumerate(zip(apps, tokens, strict=True))
        ]
    )
    assert {r.status_code for r in respuestas} == {201, 409}
    assert sum(r.status_code == 201 for r in respuestas) == 2
    assert await _reparto(db_superuser, escenario) == {"Ana": 1, "Bruno": 1}


async def test_el_horario_ocupado_ofrece_tres_cercanos_al_reservar_y_al_mover(servicio, escenario):
    token = await _sesion(servicio, escenario)
    await _reservar_turno(servicio, escenario, token, "10:00")
    otra = await _sesion(servicio, escenario, "otra.persona@ejemplo.test")
    r = await _reservar(servicio, escenario, otra)
    assert _ofrecidas(r) == [("09:30", "Ana"), ("10:30", "Ana"), ("09:15", "Ana")]
    assert r.json()["detail"]["alternativas"][0]["profesional_id"] == str(escenario["profesional_a"])
    propio = await _reservar_turno(servicio, escenario, otra, "11:00")
    movido = await _mover(servicio, escenario, otra, propio, "10:00")
    # El turno que se mueve no cuenta como ocupado y su horario actual no se ofrece.
    assert _ofrecidas(movido) == [("09:30", "Ana"), ("10:30", "Ana"), ("09:15", "Ana")]


async def test_el_profesional_elegido_se_respeta_y_solo_sin_lugar_se_ofrecen_otros(servicio, escenario, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = settings || '{\"booking_max_advance_days\": 14}'::jsonb where id = $1",
        escenario["a"],
    )
    await _segundo_profesional(db_superuser, escenario)
    await _turno_directo(db_superuser, escenario, escenario["profesional_a"], _hora(_proximo_lunes(), "10:00"))
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token)
    assert _ofrecidas(r) == [("09:30", "Ana"), ("10:30", "Ana"), ("09:15", "Ana")]
    assert r.json()["detail"]["de_otros_profesionales"] is False
    await db_superuser.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, $2, tstzrange(now(), now() + interval '30 days'))",
        escenario["a"],
        escenario["profesional_a"],
    )
    r = await _reservar(servicio, escenario, token)
    assert _ofrecidas(r) == [("10:00", "Bruno"), ("09:45", "Bruno"), ("10:15", "Bruno")]
    assert r.json()["detail"]["de_otros_profesionales"] is True
    assert await _reparto(db_superuser, escenario) == {"Ana": 1}  # con Bruno no se reservó nada


async def test_sin_ningun_horario_libre_las_alternativas_vienen_vacias(servicio, escenario, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = settings || '{\"booking_max_advance_days\": 14}'::jsonb where id = $1",
        escenario["a"],
    )
    await db_superuser.execute(
        "insert into public.availability_blocks (tenant_id, professional_id, time_range) "
        "values ($1, null, tstzrange(now(), now() + interval '30 days'))",
        escenario["a"],
    )
    token = await _sesion(servicio, escenario, f"sin.lugar.{uuid.uuid4().hex[:6]}@ejemplo.test")
    assert _ofrecidas(await _reservar(servicio, escenario, token)) == []
