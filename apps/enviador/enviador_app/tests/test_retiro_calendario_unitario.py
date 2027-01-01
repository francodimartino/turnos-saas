"""Retiro del Calendar de quien dejó de atender: orden, reintentos, tope y revocación (con la base y Google dobles).

Las reglas de la base (qué entra al retiro, aislamiento, privilegios) están en `supabase/tests/turnos_126_*.sql`.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from platform_calendar import ConfigGoogle

from enviador_app import retiro_calendario as modulo

TENANT = uuid.uuid4()
RETIRO = uuid.uuid4()
SECRETO = json.dumps({"refresh_token": "refresco-de-prueba"})


class Base:
    """El retiro como lo ven las funciones de la base."""

    def __init__(self, eventos, *, agotado=False, secreto=SECRETO, en_uso=False, hay=True):
        self.eventos = list(eventos)
        self.agotado, self.secreto, self.en_uso, self.hay = agotado, secreto, en_uso, hay
        self.cerrado_con = None
        self.sin_revocar = None
        self.reprogramado = 0
        self.abiertas = 0
        self.diario = []

    async def fetchrow(self, sql, *args):
        assert sql == modulo._SQL_RECLAMAR
        if not self.hay:
            return None
        return {
            "id": RETIRO,
            "tenant_id": TENANT,
            "cuenta": None,
            "intentos": 1,
            "agotado": self.agotado,
            "secreto": self.secreto,
        }

    async def fetch(self, sql, *args):
        assert sql == modulo._SQL_EVENTOS and args == (RETIRO, 1)
        return [{"evento_id": e} for e in self.eventos]

    async def fetchval(self, sql, *args):
        assert args[:2] == (RETIRO, 1)
        if sql == modulo._SQL_CERRAR:
            self.sin_revocar = args[2]
        if sql == modulo._SQL_MARCAR:
            self.eventos.remove(args[2])
            return True
        if sql == modulo._SQL_EN_USO:
            return self.en_uso
        if sql == modulo._SQL_REPROGRAMAR:
            self.reprogramado += 1
            return True
        assert sql == modulo._SQL_CERRAR
        self.cerrado_con = len(self.eventos)
        self.diario.append("cerrar")
        return self.cerrado_con

    @asynccontextmanager
    async def acquire(self):
        yield self


@pytest.fixture(autouse=True)
def transaccion_doble(monkeypatch):
    @asynccontextmanager
    async def tx(pool, tenant):
        assert tenant == TENANT
        pool.abiertas += 1
        try:
            yield pool
        finally:
            pool.abiertas -= 1

    monkeypatch.setattr(modulo, "tenant_tx", tx)


class Google:
    def __init__(self, base, *, borrar=lambda evento: 204, revocar=200, token=200):
        self.base, self.borrar, self.revocar, self.token = base, borrar, revocar, token

    def __call__(self, pedido):
        assert self.base.abiertas == 0, "una llamada a Google dentro de una transacción"
        ruta = pedido.url.path
        if ruta == "/token":
            cuerpo = {"access_token": "acceso", "expires_in": 3600} if self.token == 200 else {}
            return httpx.Response(self.token, json=cuerpo)
        if ruta == "/revoke":
            self.base.diario.append("revocar")
            return httpx.Response(self.revocar)
        assert pedido.method == "DELETE"
        evento = ruta.rsplit("/", 1)[1]
        estado = self.borrar(evento)
        self.base.diario.append(f"borrar:{evento}:{estado}")
        return httpx.Response(estado)


def atender(base, *, google=True, opciones=None, demora=0.0, **respuestas):
    doble = Google(base, **respuestas)

    async def responder(pedido):
        if pedido.method == "DELETE":
            await asyncio.sleep(demora)
        return doble(pedido)

    async def correr():
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as http:
            config = ConfigGoogle(client_id="c", client_secret="s", redirect_uri="https://x.test/cb", state_secret=None)
            retirador = modulo.RetiradorCalendario(
                base, google=config if google else None, cliente_http=http, **(opciones or {})
            )
            return await retirador.atender_uno()

    return asyncio.run(correr())


def test_borra_los_eventos_despues_revoca_y_recien_despues_cierra():
    base = Base(["aaa", "bbb"])
    assert atender(base) is True
    assert base.diario == ["borrar:aaa:204", "borrar:bbb:204", "revocar", "cerrar"]
    assert base.cerrado_con == 0


@pytest.mark.parametrize("estado", [404, 410])
def test_un_evento_que_google_ya_no_tiene_cuenta_como_borrado(estado):
    base = Base(["aaa"])
    base_google = lambda evento: estado  # noqa: E731
    atender(base, borrar=base_google)
    assert base.cerrado_con == 0


@pytest.mark.parametrize("estado", [500, 429, 403])
def test_si_google_falla_se_reprograma_sin_revocar_ni_borrar_la_credencial(estado):
    base = Base(["aaa"])
    atender(base, borrar=lambda evento: estado)
    assert base.reprogramado == 1 and base.cerrado_con is None
    assert "revocar" not in base.diario


def test_un_evento_rechazado_no_frena_a_los_demas_y_un_google_caido_si():
    base = Base(["aaa", "bbb"])
    atender(base, borrar=lambda e: 403 if e == "aaa" else 204)
    assert base.eventos == ["aaa"]
    caido = Base(["aaa", "bbb"])
    atender(caido, borrar=lambda e: 503)
    assert caido.diario == ["borrar:aaa:503"]


def test_al_reintentar_solo_se_borra_lo_que_falto():
    base = Base(["aaa", "bbb"])
    atender(base, borrar=lambda e: 500 if e == "bbb" else 204)
    base.diario.clear()
    atender(base)
    assert base.diario == ["borrar:bbb:204", "revocar", "cerrar"]


def test_agotado_se_cierra_igual_y_queda_cuantos_pudieron_quedar():
    base = Base(["aaa", "bbb"], agotado=True)
    atender(base, borrar=lambda e: 500)
    assert base.cerrado_con == 2 and base.reprogramado == 0
    assert base.diario[-2:] == ["revocar", "cerrar"]


def test_con_el_permiso_vencido_no_se_reintenta():
    base = Base(["aaa"])
    atender(base, token=400)
    assert base.cerrado_con == 1 and base.reprogramado == 0


@pytest.mark.parametrize("secreto", [None, "no es json", "{}"])
def test_sin_credencial_legible_se_cierra_y_se_cuenta(secreto):
    base = Base(["aaa"], secreto=secreto)
    atender(base)
    assert base.cerrado_con == 1


def test_sin_google_configurado_espera_y_al_agotarse_cierra():
    base = Base(["aaa"])
    atender(base, google=False)
    assert base.reprogramado == 1 and base.cerrado_con is None
    agotado = Base(["aaa"], agotado=True)
    atender(agotado, google=False)
    assert agotado.cerrado_con == 1


def test_con_otra_conexion_en_la_cuenta_no_revoca():
    base = Base(["aaa"], en_uso=True)
    atender(base)
    assert "revocar" not in base.diario and base.cerrado_con == 0


def test_una_revocacion_fallida_se_reintenta_y_una_ya_revocada_no():
    base = Base([])
    atender(base, revocar=503)
    assert base.reprogramado == 1 and base.cerrado_con is None
    revocado = Base([])
    atender(revocado, revocar=400)
    assert revocado.cerrado_con == 0


def test_un_evento_sumado_mientras_se_borraba_no_deja_cerrar():
    base = Base(["aaa"])

    def borrar(evento):
        if evento == "aaa":
            base.eventos.append("tardio")
        return 204

    atender(base, borrar=borrar)
    assert base.cerrado_con is None and base.reprogramado == 1


def test_si_el_proceso_muere_no_se_revoca_ni_se_cierra():
    base = Base(["aaa", "bbb"])

    def borrar(evento):
        if evento == "bbb":
            raise asyncio.CancelledError
        return 204

    with pytest.raises(asyncio.CancelledError):
        atender(base, borrar=borrar)
    assert base.eventos == ["bbb"] and base.cerrado_con is None and "revocar" not in base.diario


def test_sin_retiros_no_hace_nada():
    assert atender(Base([], hay=False)) is False


def test_un_google_que_no_contesta_se_corta_por_plazo_y_se_reintenta():
    base = Base(["aaa"])
    atender(base, demora=5, opciones={"plazo_llamada_seg": 0.01})
    assert base.reprogramado == 1 and base.eventos == ["aaa"]


def test_una_pasada_no_borra_mas_alla_de_la_mitad_del_arriendo():
    base = Base(["aaa", "bbb"])
    reloj = iter([0.0, 0.0, 301.0])
    atender(base, opciones={"reloj": lambda: next(reloj)})
    assert base.eventos == ["bbb"] and base.reprogramado == 1


def test_si_google_nunca_responde_al_agotarse_la_credencial_se_borra_igual_y_se_avisa():
    avisos = []
    base = Base(["aaa"], agotado=True)
    opciones = {"plazo_llamada_seg": 0.01, "reportar": lambda descripcion, **etiquetas: avisos.append(etiquetas)}
    atender(base, demora=5, opciones=opciones)
    assert base.cerrado_con == 1 and base.diario[-1] == "cerrar"
    assert avisos == [{"tenant_id": TENANT}]


def test_un_retiro_completo_no_avisa():
    avisos = []
    atender(Base(["aaa"]), opciones={"reportar": lambda descripcion, **etiquetas: avisos.append(etiquetas)})
    assert avisos == []


def _avisos():
    avisos = []
    return avisos, {"reportar": lambda descripcion, **etiquetas: avisos.append((descripcion, etiquetas))}


@pytest.mark.parametrize("estado", [503, 403])
def test_una_revocacion_que_google_nunca_acepta_cierra_marcada_y_avisa(estado):
    avisos, opciones = _avisos()
    base = Base(["aaa"], agotado=True)
    atender(base, revocar=estado, opciones=opciones)
    assert base.cerrado_con == 0 and base.sin_revocar is True
    assert base.diario.count("revocar") == 1 and base.diario[-1] == "cerrar"  # la credencial se borra igual
    assert avisos == [("no se pudo revocar el permiso de Google Calendar tras un retiro", {"tenant_id": TENANT})]


@pytest.mark.parametrize("secreto", [None, "no es json"])
def test_sin_credencial_legible_queda_sin_revocar(secreto):
    base = Base([], secreto=secreto)
    atender(base)
    assert base.sin_revocar is True


def test_sin_google_configurado_al_agotarse_queda_sin_revocar():
    base = Base([], agotado=True)
    atender(base, google=False)
    assert base.sin_revocar is True


@pytest.mark.parametrize(
    "opciones_base, respuestas",
    [
        ({}, {}),
        ({}, {"revocar": 400}),  # ya estaba revocado
        ({"en_uso": True}, {"revocar": 503}),  # otra conexión usa el permiso: no se revoca a propósito
        ({}, {"token": 400}),  # Google ya no acepta el permiso
        ({"agotado": True}, {"borrar": lambda evento: 500}),  # quedan eventos, pero se revocó
    ],
)
def test_lo_que_no_es_una_revocacion_fallida_no_la_marca(opciones_base, respuestas):
    base = Base(["aaa"], **opciones_base)
    atender(base, **respuestas)
    assert base.sin_revocar is False
