"""GET /clientes/{id}/unir sin base real: la regla del email y los rechazos.

Que la regla coincida con la unión real lo prueba `test_clientes_integracion`.
"""

import uuid

import pytest

from dashboard_backend import clientes as c
from dashboard_backend import gestion_clientes as g

QUEDA, OTRA, TENANT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


@pytest.mark.parametrize(
    ("queda", "otra", "verificados", "esperado"),
    [
        ("q@c.com", "o@c.com", [], "q@c.com"),
        (None, "o@c.com", [], "o@c.com"),
        (None, None, [], None),
        # El verificado manda aunque sea de la que se va.
        ("q@c.com", "o@c.com", ["o@c.com"], "o@c.com"),
        # Entre varios, el que ya es el de la que queda; si no, el primero.
        ("Q@c.com", None, ["v@c.com", "q@c.com"], "q@c.com"),
        ("q@c.com", None, ["v@c.com", "w@c.com"], "v@c.com"),
    ],
)
def test_email_tras_unir(queda, otra, verificados, esperado):
    assert c.email_tras_unir(queda, otra, verificados) == esperado


class _Conn:
    def __init__(self, fichas, canales=(), tercera=None):
        self.fichas, self.canales, self.tercera = fichas, list(canales), tercera

    async def fetch(self, sql, *args):
        return {c.SQL_FICHAS_PARA_UNIR: self.fichas, c.SQL_CANALES_VERIFICADOS: self.canales}[sql]

    async def fetchval(self, sql, *args):
        assert sql == c.SQL_EMAIL_DE_UNA_TERCERA
        return self.tercera


def _ficha(ficha_id, email=None, deleted_at=None):
    return {"id": ficha_id, "email": email, "deleted_at": deleted_at}


def _canal(ficha_id, identificador, canal="email"):
    return {"end_customer_id": ficha_id, "canal": canal, "identificador": identificador}


async def _anticipar(conn, queda=QUEDA, otra=OTRA):
    return await g.anticipar_union(conn, TENANT, queda, otra)


DOS = [_ficha(QUEDA, "q@c.com"), _ficha(OTRA, "o@c.com")]


@pytest.mark.parametrize("canal", ["email", "telegram"])
async def test_dos_identificadores_verificados_del_mismo_canal_no_se_pueden_unir(canal):
    conn = _Conn(DOS, [_canal(QUEDA, "uno", canal), _canal(OTRA, "dos", canal)])
    assert await _anticipar(conn) == {"email": None, "en_conflicto": True}


async def test_el_email_de_una_tercera_ficha_tambien_es_conflicto():
    assert await _anticipar(_Conn(DOS, tercera=1)) == {"email": None, "en_conflicto": True}


async def test_un_canal_de_chat_no_cambia_el_email():
    conn = _Conn(DOS, [_canal(OTRA, "tg-1", "telegram")])
    assert await _anticipar(conn) == {"email": "q@c.com", "en_conflicto": False}


@pytest.mark.parametrize(
    ("conn", "otra", "error"),
    [
        (_Conn(DOS), QUEDA, g.ErrorUnionMismaFicha),
        (_Conn([_ficha(QUEDA)]), OTRA, g.ErrorClienteInexistente),
        (_Conn([_ficha(QUEDA), _ficha(OTRA, deleted_at="ayer")]), OTRA, g.ErrorUnionClienteAnonimizado),
    ],
)
async def test_rechazos(conn, otra, error):
    with pytest.raises(error):
        await _anticipar(conn, otra=otra)
