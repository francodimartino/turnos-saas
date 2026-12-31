"""Ninguna ruta de la web de reservas que recibe una fecha o una hora responde 500 ante un año o un desfase extremo.

El doble de la base hace con cada instante lo mismo que el controlador (pasarlo a UTC): así un valor que allá no se
puede codificar falla acá también.
"""

from datetime import datetime, timezone

import pytest

from web_backend.tests.soporte import PROFESIONAL_1, SERVICIO_1, http
from web_backend.tests.test_cambios_unitario import _con_turno, _enc
from web_backend.tests.test_enlace_turno_unitario import _con_enlace
from web_backend.tests.test_reservas_unitario import _cuerpo, _encabezados, _entrar, _escenario

INSTANTES = [
    "0001-01-01T00:00:00+14:00",
    "0001-01-01T00:00:00Z",
    "9999-12-31T23:59:59-12:00",
    "9999-12-31T23:59:59-03:00",
    "9999-12-31T23:59:59Z",
    "9999-12-31T23:59:59+14:00",
]
DIAS = ["0001-01-01", "9999-12-31"]


def _como_el_controlador(pool):
    """Envuelve el doble para que codifique los instantes como lo haría el controlador de la base."""
    for nombre in ("fetch", "fetchrow", "fetchval", "execute"):
        original = getattr(pool.conn, nombre)

        async def codificado(sql, *args, _original=original):
            for valor in args:
                for x in valor if isinstance(valor, list) else [valor]:
                    if isinstance(x, datetime) and x.tzinfo is not None:
                        x.astimezone(timezone.utc)  # noqa: UP017 - datetime.UTC no existe en Python 3.10
            return await _original(sql, *args)

        setattr(pool.conn, nombre, codificado)


async def _huecos(dia):
    app, pool = _escenario()
    _como_el_controlador(pool)
    params = {"servicio_id": str(SERVICIO_1), "profesional_id": str(PROFESIONAL_1), "desde": dia, "hasta": dia}
    return await http(app).get("/negocios/sol/huecos", params=params)


async def _horarios_para_mover(dia):
    app, pool, cookie, turno = await _con_turno()
    _como_el_controlador(pool)
    return await http(app).get(
        f"/negocios/sol/reservas/{turno}/huecos", params={"desde": dia, "hasta": dia}, headers=cookie
    )


async def _horarios_del_enlace(dia):
    app, pool, _, token = _con_enlace()
    _como_el_controlador(pool)
    return await http(app).post(
        "/negocios/sol/enlace-turno/horarios",
        json={"token": token, "desde": dia, "hasta": dia},
        headers=_encabezados(),
    )


async def _lista_de_espera(dia):
    app, pool = _escenario()
    cookie = await _entrar(app)
    _como_el_controlador(pool)
    cuerpo = {**_cuerpo(), "dia": dia, "franja": "manana"}
    del cuerpo["inicio"]
    return await http(app).post("/negocios/sol/lista-espera", json=cuerpo, headers={**_encabezados(), **cookie})


async def _reservar(inicio):
    app, pool = _escenario()
    cookie = await _entrar(app)
    _como_el_controlador(pool)
    return await http(app).post(
        "/negocios/sol/reservas", json=_cuerpo(inicio=inicio), headers={**_encabezados(), **cookie}
    )


async def _mover(inicio):
    app, pool, cookie, turno = await _con_turno()
    _como_el_controlador(pool)
    return await http(app).post(f"/negocios/sol/reservas/{turno}/mover", json={"inicio": inicio}, headers=_enc(cookie))


async def _mover_por_enlace(inicio):
    app, pool, _, token = _con_enlace()
    _como_el_controlador(pool)
    return await http(app).post(
        "/negocios/sol/enlace-turno/mover", json={"token": token, "inicio": inicio}, headers=_encabezados()
    )


HORARIOS = [_huecos, _horarios_para_mover, _horarios_del_enlace]


@pytest.mark.parametrize(("ruta", "dia"), [(r, "0001-01-01") for r in HORARIOS] + [(_lista_de_espera, d) for d in DIAS])
async def test_un_dia_que_no_se_puede_usar_es_422(ruta, dia):
    r = await ruta(dia)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "fecha_fuera_de_rango"), r.text


@pytest.mark.parametrize("ruta", HORARIOS)
async def test_los_horarios_de_un_dia_remoto_vienen_vacios(ruta):
    r = await ruta("9999-12-31")

    assert r.status_code == 200, r.text
    assert r.json()["huecos"] == [] and r.json()["limite_alcanzado"] is True


@pytest.mark.parametrize("inicio", INSTANTES)
@pytest.mark.parametrize("ruta", [_reservar, _mover, _mover_por_enlace])
async def test_un_horario_extremo_es_4xx(ruta, inicio):
    r = await ruta(inicio)

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] in ("inicio_invalido", "fecha_fuera_de_rango"), r.text
