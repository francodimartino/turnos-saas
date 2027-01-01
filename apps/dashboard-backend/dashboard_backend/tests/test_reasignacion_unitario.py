"""Pasar turnos en el panel: qué se saltea, qué se encola y qué se retira del calendario (sin base)."""

import asyncio
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from turnos_dominio import reasignar
from turnos_negocio.calendario import id_evento_de_turno

from dashboard_backend import gestion_turnos as g
from dashboard_backend import reasignacion as r
from dashboard_backend import turnos as t
from dashboard_backend.esquemas_reasignacion import PasarTurnos

TENANT, ANTERIOR, DESTINO, OTRO = (uuid.UUID(int=n) for n in range(1, 5))
INTEGRACION = uuid.UUID(int=55)
NUEVO_ID = "f" * 32  # el que `SQL_PASAR` guarda en el turno
DERIVADO = id_evento_de_turno(uuid.UUID(int=101), "evento-viejo")  # el que lo reemplaza si se había borrado a mano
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
    def __init__(self, turnos, existe=True, hoy=0, integracion=INTEGRACION):
        self.hoy = hoy
        self.integracion = integracion
        self.turnos = {f["id"]: f for f in turnos}
        self.existe = existe

    async def fetchrow(self, sql, tenant, ident):
        assert tenant == TENANT
        if sql == r.SQL_PROFESIONAL:
            return {"id": ident} if self.existe else None
        assert sql == t.SQL_TURNO
        return self.turnos.get(ident)

    async def fetchval(self, sql, *args):
        if sql == r.SQL_TRASPASOS_DE_HOY:
            return self.hoy
        if sql == r.SQL_INTEGRACION:
            return self.integracion
        return 7


@pytest.fixture
def dobles(monkeypatch):
    hecho = {"pasados": [], "avisos": [], "auditoria": [], "limpiezas": []}

    async def pasar_turno(conn, *, tenant_id, turno, destino):
        hecho["pasados"].append(turno["id"])
        if destino == OTRO:
            return "ocupado", ()
        nuevo = {"professional_id": destino, "google_calendar_event_id": None, "calendar_id_traspaso": NUEVO_ID}
        conn.turnos[turno["id"]] = {**turno, **nuevo}
        return None, ()

    async def aviso(conn, fila, anterior):
        hecho["avisos"].append((fila["id"], anterior))
        return "encolado"

    async def registrar(conn, accion, *args):
        if accion == "calendar_scrub_pending":
            hecho["limpiezas"].append(args[2])
        else:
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
    assert hecho.eventos_anteriores == ("evento-viejo", DERIVADO)
    assert hecho.evento_guardado == "evento-viejo"
    assert hecho.cambio.plantilla is None  # el aviso no sale en el momento: lo manda el enviador


def test_un_profesional_de_otro_negocio_no_existe(dobles):
    with pytest.raises(r.ProfesionalNoEncontrado):
        asyncio.run(r.pasar(Conn([], existe=False), Sesion(), ANTERIOR, []))


@pytest.mark.parametrize(
    ("turno", "eventos"),
    [
        (fila(1), ("evento-viejo", DERIVADO)),
        (fila(1, google_calendar_event_id=None), (id_evento_de_turno(uuid.UUID(int=101)),)),  # creación en vuelo
        (fila(1, google_calendar_event_id=None, calendar_id_traspaso="a" * 32), ("a" * 32,)),  # ya se había pasado
        (fila(1, google_calendar_event_id=None, status="pending"), ()),
    ],
)
def test_el_evento_anterior_queda_anotado_en_la_transaccion_del_traspaso(dobles, turno, eventos):
    pasados, _, _ = asyncio.run(r.pasar(Conn([turno]), Sesion(), ANTERIOR, [(turno["id"], DESTINO)]))

    assert pasados[0].eventos_anteriores == eventos
    esperado = [
        {
            "event_id": evento,
            "integration_id": str(uuid.UUID(int=55)),
            "professional_id": str(ANTERIOR),
            "booking_id": str(turno["id"]),
            "motivo": "traspaso",
        }
        for evento in eventos
    ]
    assert dobles["limpiezas"] == esperado


@pytest.mark.parametrize(("estado", "encola"), [("confirmed", True), ("pending", False)])
def test_solo_un_turno_confirmado_encola_la_sincronizacion_de_la_persona_nueva(dobles, monkeypatch, estado, encola):
    encoladas = []

    async def encolar(conn, **datos):
        encoladas.append(datos)

    monkeypatch.setattr(r, "encolar_sincronizacion_calendario", encolar)
    turno = fila(1, status=estado)

    asyncio.run(r.pasar(Conn([turno]), Sesion(), ANTERIOR, [(turno["id"], DESTINO)]))

    pedido = {
        "booking_id": turno["id"],
        "primer_intento_en_segundos": 60,
        "profesional_id": DESTINO,
        "evento_id": NUEVO_ID,
    }
    assert encoladas == ([pedido] if encola else [])


def test_sin_calendario_conectado_no_hay_nada_que_anotar(dobles):
    asyncio.run(r.pasar(Conn([fila(1)], integracion=None), Sesion(), ANTERIOR, [(fila(1)["id"], DESTINO)]))

    assert dobles["limpiezas"] == []


@pytest.mark.parametrize(("hoy", "pasa"), [(4, True), (5, False)])
def test_un_turno_se_pasa_a_lo_sumo_cinco_veces_por_dia(dobles, hoy, pasa):
    pasados, no_pasados, _ = asyncio.run(
        r.pasar(Conn([fila(1)], hoy=hoy), Sesion(), ANTERIOR, [(fila(1)["id"], DESTINO)])
    )

    assert len(pasados) == (1 if pasa else 0)
    assert [n["motivo"] for n in no_pasados] == ([] if pasa else ["tope_diario_de_traspasos"])
    if not pasa:
        assert dobles["pasados"] == [] and dobles["avisos"] == [] and dobles["limpiezas"] == []


@pytest.mark.parametrize(
    ("respuesta", "estado", "accion"),
    [
        ("borrado", "borrado", "calendar_scrub_resolved"),
        (RuntimeError("google caído"), "error", "calendar_scrub_failed"),
        ("sin_conexion", "sin_conexion", None),  # no se borró nada: lo anotado queda pendiente
    ],
)
def test_el_retiro_inmediato_cierra_lo_anotado_solo_si_borro(monkeypatch, respuesta, estado, accion):
    anotado, retirados = [], []

    class Servicio:
        async def retirar_evento(self, profesional, evento):
            if isinstance(respuesta, Exception):
                raise respuesta
            retirados.append((profesional, evento))
            return SimpleNamespace(accion=SimpleNamespace(value=respuesta))

    @asynccontextmanager
    async def fabrica(conn):
        yield Servicio()

    async def auditar(pool, sesion, accion, turno, meta):
        anotado.append((accion, meta["event_id"], meta["professional_id"], meta["motivo"]))

    monkeypatch.setattr(r, "auditar_aparte", auditar)
    cambio = r.CambioConfirmado(fila(1), "confirmed", FUTURO, FUTURO, sincronizar=True, plantilla=None)
    pasado = r.Pasado(cambio, ANTERIOR, ("evento-viejo",), INTEGRACION, DESTINO, "encolado", "evento-viejo")

    assert asyncio.run(r._retirar_evento_anterior(None, Sesion(), fabrica, pasado)) == estado

    assert retirados == ([] if isinstance(respuesta, Exception) else [(ANTERIOR, "evento-viejo")])
    assert anotado == ([(accion, "evento-viejo", str(ANTERIOR), "traspaso")] if accion else [])


def test_el_pedido_tiene_tope():
    una = {"turno_id": str(uuid.uuid4()), "profesional_id": str(uuid.uuid4())}
    PasarTurnos(asignaciones=[una] * r.TOPE_POR_PEDIDO)
    for cantidad in (0, r.TOPE_POR_PEDIDO + 1):
        with pytest.raises(ValueError):
            PasarTurnos(asignaciones=[una] * cantidad)


def test_lo_que_puede_estar_creandose_se_borra_pero_queda_anotado(monkeypatch):
    auditado, retirados = [], []

    class Servicio:
        async def retirar_evento(self, profesional, evento):
            retirados.append(evento)
            return SimpleNamespace(accion=SimpleNamespace(value="borrado"))

    @asynccontextmanager
    async def fabrica(conn):
        yield Servicio()

    async def auditar(pool, sesion, accion, turno, meta):
        auditado.append((accion, meta["event_id"]))

    monkeypatch.setattr(r, "auditar_aparte", auditar)
    cambio = r.CambioConfirmado(fila(1), "confirmed", FUTURO, FUTURO, sincronizar=True, plantilla=None)
    pasado = r.Pasado(cambio, ANTERIOR, ("evento-viejo", DERIVADO), INTEGRACION, DESTINO, "x", "evento-viejo")

    assert asyncio.run(r._retirar_evento_anterior(None, Sesion(), fabrica, pasado)) == "borrado"

    assert retirados == ["evento-viejo", DERIVADO]
    assert auditado == [("calendar_scrub_resolved", "evento-viejo")]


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

    async def auditar(pool, sesion, accion, turno, meta):
        return None

    async def cerrar(pool, sesion, tareas, opciones, fabrica, cambio):
        creados.append((cambio.fila["professional_id"], cambio.sincronizar))
        return {"calendario": {"estado": "creado"}}

    monkeypatch.setattr(r, "abrir_tx", tx)
    monkeypatch.setattr(r, "cerrar", cerrar)
    monkeypatch.setattr(r, "auditar_aparte", auditar)
    nueva = fila(1, professional_id=DESTINO, professional_name="Pedro", google_calendar_event_id=None)
    cambio = r.CambioConfirmado(nueva, "confirmed", FUTURO, FUTURO, sincronizar=True, plantilla=None)

    hechos = asyncio.run(
        r.cerrar_pasados(
            None,
            Sesion(),
            None,
            None,
            fabrica,
            [r.Pasado(cambio, ANTERIOR, (evento,) if evento else (), INTEGRACION, DESTINO, "x", evento)],
        )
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


def test_pasar_un_turno_no_toca_lo_que_cuida_sus_recordatorios():
    """La confirmación del cliente y los enlaces enviados solo se tocan si cambia el horario, el estado o el cliente
    (disparador `bookings_cuidar_enlaces`): el traspaso escribe la persona, quién atendía y los ids del evento."""
    asignado = reasignar.SQL_PASAR.split(" set ")[1].split("\nwhere b.tenant_id")[0]
    assert re.findall(r"(?:^|,)\s*(\w+)\s*=", asignado) == [
        "professional_id",
        "google_calendar_event_id",
        "calendar_id_traspaso",
        "professional_anterior_id",
    ]
