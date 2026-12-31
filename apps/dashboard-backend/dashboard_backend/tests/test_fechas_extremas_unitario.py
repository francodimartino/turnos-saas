"""Ninguna ruta del panel que recibe una fecha o una hora responde 500 ante un año o un desfase extremo.

La conexión falsa hace con cada instante lo mismo que el controlador de la base (pasarlo a UTC): así un valor que allá
no se puede codificar falla acá también.
"""

import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

import pytest

from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import ConnAgenda, armar

EXTREMOS = [
    "0001-01-01T00:00:00+14:00",
    "0001-01-01T00:00:00Z",
    "9999-12-31T23:59:59-12:00",
    "9999-12-31T23:59:59+14:00",
    "0001-01-01T00:00:00+12:00",
    "0001-01-01T00:00:00-12:00",
    "9999-12-31T23:59:59+12:00",
    "9999-12-31T23:59:59-14:00",
]
DIAS_EXTREMOS = ["0001-01-01", "9999-12-31"]
NORMAL = "2030-03-04T10:00:00-03:00"
ID = str(uuid.uuid4())


class ConnQueCodifica(ConnAgenda):
    """Anota los instantes que llegan a la base."""

    def __init__(self):
        super().__init__()
        self.instantes: list[datetime] = []

    def _codificar(self, args):
        for valor in args:
            if isinstance(valor, datetime) and valor.tzinfo is not None:
                valor.astimezone(timezone.utc)  # noqa: UP017 - datetime.UTC no existe en Python 3.10
                self.instantes.append(valor)

    async def fetch(self, sql, *args):
        self._codificar(args)
        return await super().fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        self._codificar(args)
        return await super().fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        self._codificar(args)
        return await super().fetchval(sql, *args)

    async def execute(self, sql, *args):
        self._codificar(args)
        return await super().execute(sql, *args)


def _rango(campo, valor):
    return "?" + urlencode({"desde": NORMAL, "hasta": NORMAL, campo: valor})


# (nombre, método, ruta con el valor extremo, cuerpo con el valor extremo)
RUTAS = [
    ("turnos-desde", "GET", lambda v: "/turnos" + _rango("desde", v), None),
    ("turnos-hasta", "GET", lambda v: "/turnos" + _rango("hasta", v), None),
    (
        "turnos-alta",
        "POST",
        lambda v: "/turnos",
        lambda v: {"end_customer_id": ID, "service_id": ID, "professional_id": ID, "start_at": v},
    ),
    ("turnos-mover", "POST", lambda v: f"/turnos/{ID}/mover", lambda v: {"start_at": v}),
    ("bloqueos-desde", "GET", lambda v: "/bloqueos-disponibilidad" + _rango("desde", v), None),
    ("bloqueos-hasta", "GET", lambda v: "/bloqueos-disponibilidad" + _rango("hasta", v), None),
    ("bloqueos-alta-inicio", "POST", lambda v: "/bloqueos-disponibilidad", lambda v: {"start_at": v, "end_at": NORMAL}),
    ("bloqueos-alta-fin", "POST", lambda v: "/bloqueos-disponibilidad", lambda v: {"start_at": NORMAL, "end_at": v}),
    ("bloqueos-cambio-inicio", "PATCH", lambda v: f"/bloqueos-disponibilidad/{ID}", lambda v: {"start_at": v}),
    ("bloqueos-cambio-fin", "PATCH", lambda v: f"/bloqueos-disponibilidad/{ID}", lambda v: {"end_at": v}),
    (
        "packs-alta",
        "POST",
        lambda v: "/packs",
        lambda v: {"end_customer_id": ID, "service_id": ID, "total_sessions": 2, "expires_at": v},
    ),
    (
        "hueco-inicio",
        "POST",
        lambda v: "/mensajes/borradores/hueco",
        lambda v: {"professional_id": ID, "start_at": v, "end_at": NORMAL},
    ),
    (
        "hueco-fin",
        "POST",
        lambda v: "/mensajes/borradores/hueco",
        lambda v: {"professional_id": ID, "start_at": NORMAL, "end_at": v},
    ),
]


async def _pedir(metodo, ruta, cuerpo):
    conn = ConnQueCodifica()
    app, headers = armar(conn, owner=True)
    r = await http(app, raise_app_exceptions=False).request(metodo, ruta, json=cuerpo, headers=headers)
    return conn, r


@pytest.mark.parametrize("valor", EXTREMOS)
@pytest.mark.parametrize(("nombre", "metodo", "ruta", "cuerpo"), RUTAS, ids=[r[0] for r in RUTAS])
async def test_un_instante_extremo_es_422(nombre, metodo, ruta, cuerpo, valor):
    conn, r = await _pedir(metodo, ruta(valor), None if cuerpo is None else cuerpo(valor))

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert conn.instantes == []


@pytest.mark.parametrize("dia", DIAS_EXTREMOS)
@pytest.mark.parametrize("ruta", ["/agenda", "/lista-espera"])
async def test_un_dia_extremo_es_422(ruta, dia):
    _, r = await _pedir("GET", f"{ruta}?dia={dia}", None)

    assert r.status_code == 422, r.text


@pytest.mark.parametrize("hora", ["00:00:00+14:00", "23:59:59-12:00"])
@pytest.mark.parametrize(
    ("metodo", "ruta", "base"),
    [
        ("POST", "/reglas-disponibilidad", {"professional_id": ID, "day_of_week": 1, "end_time": "18:00"}),
        ("PATCH", f"/reglas-disponibilidad/{ID}", {"end_time": "18:00"}),
    ],
)
async def test_una_hora_de_regla_con_zona_es_422(metodo, ruta, base, hora):
    _, r = await _pedir(metodo, ruta, {**base, "start_time": hora})

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "parametros_invalidos"


def _turnos_entre(desde, hasta):
    return _pedir("GET", "/turnos?" + urlencode({"desde": desde, "hasta": hasta}), None)


@pytest.mark.parametrize(
    ("desde", "hasta"),
    [
        ("2000-01-01T00:00:00+14:00", "2000-01-02T00:00:00+14:00"),
        ("2100-12-30T23:59:59-12:00", "2100-12-31T23:59:59-12:00"),
    ],
)
async def test_los_bordes_del_rango_se_aceptan(desde, hasta):
    _, r = await _turnos_entre(desde, hasta)

    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    ("desde", "hasta"),
    [
        ("1999-12-31T23:59:59-03:00", "2000-01-02T00:00:00-03:00"),
        ("2100-12-31T00:00:00-03:00", "2101-01-01T00:00:00-03:00"),
    ],
)
async def test_los_anios_pegados_al_rango_se_rechazan(desde, hasta):
    conn, r = await _turnos_entre(desde, hasta)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "parametros_invalidos"), r.text
    assert conn.instantes == []
