"""Pasar turnos en el panel: qué se saltea, qué se encola y qué se retira del calendario (sin base)."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest

from dashboard_backend import gestion_turnos as g
from dashboard_backend import reasignacion as r
from dashboard_backend import rutas_reasignacion as rutas
from dashboard_backend import turnos as t

TENANT, ANTERIOR, DESTINO, OTRO = (uuid.UUID(int=n) for n in range(1, 5))
FUTURO = datetime(2038, 1, 5, 18, tzinfo=timezone.utc)  # noqa: UP017


class Sesion:
    tenant_id = TENANT


def fila(n, **cambios):
    return {
        "id": uuid.UUID(int=100 + n),
        "professional_id": ANTERIOR,
        "end_customer_id": uuid.UUID(int=300),
        "status": "confirmed",
        "vencido": False,
        "start_at": FUTURO,
        "end_at": FUTURO + timedelta(minutes=30),
        "google_calendar_event_id": "evento-viejo",
        **cambios,
    }


class Conn:
    def __init__(self, turnos, existe=True):
        self.turnos = {f["id"]: f for f in turnos}
        self.existe = existe

    async def fetchrow(self, sql, tenant, ident):
        assert tenant == TENANT
        if sql == r.SQL_PROFESIONAL:
            return {"id": ident} if self.existe else None
        assert sql == t.SQL_TURNO
        return self.turnos.get(ident)

    async def fetchval(self, sql, *args):
        return 7


@pytest.fixture
def dobles(monkeypatch):
    hecho = {"pasados": [], "avisos": [], "auditoria": []}

    async def pasar_turno(conn, *, tenant_id, turno, destino):
        hecho["pasados"].append(turno["id"])
        if destino == OTRO:
            return "ocupado", ()
        conn.turnos[turno["id"]] = {**turno, "professional_id": destino, "google_calendar_event_id": None}
        return None, ()

    async def aviso(conn, fila, anterior):
        hecho["avisos"].append((fila["id"], anterior))
        return "encolado"

    async def registrar(conn, accion, *args):
        hecho["auditoria"].append(accion)

    async def liberados(conn, filas, *, origen):
        return ()

    monkeypatch.setattr(r, "pasar_turno", pasar_turno)
    monkeypatch.setattr(r, "_encolar_aviso", aviso)
    monkeypatch.setattr(r, "registrar", registrar)
    monkeypatch.setattr(r, "encolar_avisos_liberados", liberados)
    return hecho


def test_pasa_los_que_puede_y_explica_los_demas_sin_cancelar(dobles):
    turnos = [
        fila(1),
        fila(2),
        fila(3, professional_id=DESTINO),
        fila(4, professional_id=OTRO),
        fila(5, status="cancelled"),
        fila(6, vencido=True, status="pending"),
        fila(7),
        fila(8, start_at=datetime(2000, 1, 1, tzinfo=timezone.utc)),  # noqa: UP017
    ]
    pedido = [(f["id"], OTRO if f["id"] == uuid.UUID(int=102) else DESTINO) for f in turnos]
    pedido[6] = (uuid.UUID(int=107), ANTERIOR)
    pedido.append((uuid.UUID(int=999), DESTINO))  # de otro negocio o inexistente

    pasados, no_pasados, restantes = asyncio.run(r.pasar(Conn(turnos), Sesion(), ANTERIOR, pedido))

    assert [p.cambio.fila["id"].int for p in pasados] == [101]
    assert {n["turno_id"].int: n["motivo"] for n in no_pasados} == {
        102: "ocupado",
        103: "ya_es_de_esa_persona",
        104: "ya_no_es_suyo",
        105: "turno_no_vigente",
        106: "turno_no_vigente",
        107: "es_la_misma_persona",
        108: "turno_no_vigente",
        999: "turno_no_encontrado",
    }
    assert restantes == 7
    assert dobles["avisos"] == [(uuid.UUID(int=101), ANTERIOR)]
    assert dobles["auditoria"] == ["booking_reassigned"]
    hecho = pasados[0]
    assert hecho.evento_anterior == "evento-viejo"
    assert hecho.cambio.fila["evento_reemplazado"] == "evento-viejo"
    assert hecho.cambio.plantilla is None  # el aviso no sale en el momento: lo manda el enviador


def test_un_profesional_de_otro_negocio_no_existe(dobles):
    with pytest.raises(r.ProfesionalNoEncontrado):
        asyncio.run(r.pasar(Conn([], existe=False), Sesion(), ANTERIOR, []))


@pytest.mark.parametrize("falla", [True, False])
def test_retira_el_evento_del_calendario_anterior_y_anota_si_falla(monkeypatch, falla):
    anotado, retirados = [], []

    class Resultado:
        class accion:
            value = "borrado"

    class Servicio:
        async def retirar_evento(self, profesional, evento):
            if falla:
                raise RuntimeError("google caído")
            retirados.append((profesional, evento))
            return Resultado

    class ConnIntegracion:
        async def fetchval(self, sql, profesional):
            return uuid.UUID(int=55)

    @asynccontextmanager
    async def tx(pool, sesion):
        yield ConnIntegracion()

    @asynccontextmanager
    async def fabrica(conn):
        yield Servicio()

    async def auditar(pool, sesion, accion, turno, meta):
        anotado.append((accion, meta["event_id"], meta["integration_id"]))

    monkeypatch.setattr(r, "abrir_tx", tx)
    monkeypatch.setattr(r, "auditar_aparte", auditar)
    cambio = r.CambioConfirmado(fila(1), "confirmed", FUTURO, FUTURO, sincronizar=True, plantilla=None)
    pasado = r.Pasado(cambio, ANTERIOR, "evento-viejo", DESTINO, "encolado")

    estado = asyncio.run(r._retirar_evento_anterior(None, Sesion(), fabrica, pasado))

    assert estado == ("error" if falla else "borrado")
    assert retirados == ([] if falla else [(ANTERIOR, "evento-viejo")])
    assert anotado == ([("calendar_scrub_failed", "evento-viejo", str(uuid.UUID(int=55)))] if falla else [])


def test_el_pedido_tiene_tope():
    una = {"turno_id": str(uuid.uuid4()), "profesional_id": str(uuid.uuid4())}
    rutas.PasarTurnos(asignaciones=[una] * r.TOPE_POR_PEDIDO)
    for cantidad in (0, r.TOPE_POR_PEDIDO + 1):
        with pytest.raises(ValueError):
            rutas.PasarTurnos(asignaciones=[una] * cantidad)


@pytest.mark.parametrize(("evento", "retiros"), [(None, []), ("evento-viejo", ["evento-viejo"])])
def test_solo_retira_del_calendario_anterior_si_el_turno_todavia_tiene_evento(monkeypatch, evento, retiros):
    """Con la baja ya hecha, la base retiró el evento y el turno llega sin id: solo se crea el de la persona nueva. Si
    la persona sigue activa, el turno llega con su evento y hay que retirarlo."""
    retirados, creados = [], []

    class Resultado:
        class accion:
            value = "borrado"

    class Servicio:
        async def retirar_evento(self, profesional, evento_id):
            retirados.append(evento_id)
            return Resultado

    class ConnIntegracion:
        async def fetchval(self, sql, profesional):
            return uuid.UUID(int=55)

    @asynccontextmanager
    async def tx(pool, sesion):
        yield ConnIntegracion()

    @asynccontextmanager
    async def fabrica(conn):
        yield Servicio()

    async def cerrar(pool, sesion, tareas, opciones, fabrica, cambio):
        creados.append((cambio.fila["professional_id"], cambio.sincronizar))
        return {"calendario": {"estado": "creado"}}

    monkeypatch.setattr(r, "abrir_tx", tx)
    monkeypatch.setattr(r, "cerrar", cerrar)
    nueva = fila(1, professional_id=DESTINO, professional_name="Pedro", google_calendar_event_id=None)
    cambio = r.CambioConfirmado(nueva, "confirmed", FUTURO, FUTURO, sincronizar=True, plantilla=None)

    hechos = asyncio.run(
        r.cerrar_pasados(None, Sesion(), None, None, fabrica, [r.Pasado(cambio, ANTERIOR, evento, DESTINO, "x")])
    )

    assert retirados == retiros
    assert creados == [(DESTINO, True)]
    assert hechos[0]["calendario"] == {"estado": "creado"}


class ConnQueCambiaBajoElCandado:
    """La primera lectura con candado no devuelve nada (otro pedido cambió a la persona mientras se esperaba, y el
    join ya no calza); la siguiente ve el turno como quedó."""

    def __init__(self, fila_vigente):
        self.lecturas = [None, fila_vigente]

    async def fetchrow(self, sql, tenant, ident):
        if sql == r.SQL_PROFESIONAL:
            return {"id": ident}
        assert sql == t.SQL_TURNO
        return self.lecturas.pop(0)

    async def fetchval(self, sql, *args):
        return 0


def test_si_cambio_de_persona_mientras_se_esperaba_el_candado_ya_no_es_suyo(dobles):
    movido = fila(1, professional_id=OTRO)

    pasados, no_pasados, _ = asyncio.run(
        r.pasar(ConnQueCambiaBajoElCandado(movido), Sesion(), ANTERIOR, [(movido["id"], DESTINO)])
    )

    assert pasados == [] and dobles["pasados"] == []
    assert no_pasados == [{"turno_id": movido["id"], "motivo": "ya_no_es_suyo"}]


def test_cancelar_o_mover_a_la_vez_que_un_traspaso_lee_el_turno_vigente(monkeypatch):
    """Cancelar, mover, aprobar, rechazar y completar leen por acá: el turno existe, no es un 404."""

    async def con_permiso(*args):
        return None

    monkeypatch.setattr(g, "verificar_permiso", con_permiso)
    movido = fila(1, professional_id=OTRO)

    leido = asyncio.run(
        g.autorizar_y_cargar(ConnQueCambiaBajoElCandado(movido), Sesion(), movido["id"], profesional_vinculado=False)
    )

    assert leido == movido
