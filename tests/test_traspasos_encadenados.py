"""Traspasos encadenados contra un Google en memoria: al final queda un solo evento, y en la agenda correcta.

Corre el código real del traspaso (`reasignacion.pasar`, el retiro y la creación inmediata del panel) y del enviador
sobre una base y un Google de mentira, y recorre todas las combinaciones de: A→B, A→B→C y A→B→A; cómo le va a cada
creación (bien, respuesta perdida, proceso cortado antes de guardar, Google caído o pedido todavía en vuelo); si la
fila encolada se procesa antes o después del traspaso siguiente, y cómo le va; y una cancelación en el medio. La
limpieza diaria se modela acá con la regla de `calendar_scrub_debe_limpiarse` (la real es SQL).

Aparte, con cada persona sin Calendar (nunca lo tuvo, o lo desconectó en el medio), ninguna limpieza queda anotada a
nombre de quien nunca lo tuvo.

También recorre el retiro del momento del traspaso con Google andando o caído, y que el enviador vuelva a anotar
después, con otro motivo, lo de la persona anterior.

Como Google: un id borrado no se vuelve a crear, y borrar uno que no existe no hace nada.
"""

import asyncio
import itertools
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from dashboard_backend import cierre_turnos, reasignacion
from dashboard_backend import turnos as turnos_panel
from enviador_app import calendario as enviador
from jobs_purga.tests.modelo_limpieza import accion
from platform_calendar import AccionSync, ErrorApiCalendar, ErrorRedCalendar, ResultadoSync
from turnos_dominio import reasignar, repasar_evento_sin_guardar

UTC = timezone.utc  # noqa: UP017
TENANT, TURNO = uuid.UUID(int=1), uuid.UUID(int=2)
A, B, C = (uuid.UUID(int=n) for n in (10, 11, 12))
INICIO = datetime.now(UTC) + timedelta(days=30)
SESION = SimpleNamespace(tenant_id=TENANT, user_id=uuid.UUID(int=3))

CADENAS = {"a_b": (B,), "a_b_c": (B, C), "a_b_a": (B, A)}
CREACIONES = ("bien", "perdida", "cortado", "caido", "en_vuelo")
FILAS = ("despues", "bien", "perdida", "cortado")  # cuándo se procesa la fila encolada y cómo le va
RETIROS = ("bien", "caido")  # cómo le va al retiro del momento del traspaso


class Corte(BaseException):
    """El proceso murió: nadie lo atrapa ni guarda nada."""


class Mundo:
    def __init__(self):
        self.turno = {"professional_id": A, "status": "confirmed", "google_calendar_event_id": None}
        self.turno["calendar_id_traspaso"] = None
        self.agendas: dict = {p: {} for p in (A, B, C)}
        self.en_vuelo: list = []
        self.filas: list = []
        self.conectados_al_encolar: dict = {}
        self.anotadas: list = []
        self.servicio = Servicio(self, "bien")
        self.conectados = {A, B, C}  # quienes tienen Google Calendar conectado ahora
        self.nunca: set = set()  # quienes no lo tuvieron nunca: nada puede quedar anotado a su nombre

    def fila_del_turno(self):
        return {
            **self.turno,
            "id": TURNO,
            "start_at": INICIO,
            "end_at": INICIO + timedelta(minutes=30),
            "vencido": False,
            "service_name": "Corte",
            "customer_name": "Ana Prueba",
            "customer_deleted_at": None,
            "end_customer_id": uuid.UUID(int=4),
        }

    def leido_por_el_enviador(self):
        t = self.turno
        return {
            "booking_id": TURNO,
            "estado": t["status"],
            "profesional_id": t["professional_id"],
            "evento_id": t["google_calendar_event_id"],
            "inicio": INICIO,
            "fin": INICIO + timedelta(minutes=30),
            "servicio": "Corte",
            "cliente": "Ana Prueba",
            "cliente_anonimizado": False,
            "a_limpiar": t["status"] == "cancelled",
            "id_traspaso": t["calendar_id_traspaso"],
        }

    def aterrizar(self):
        """Los pedidos que seguían en vuelo llegan a Google."""
        for profesional, evento in self.en_vuelo:
            self.agendas[profesional].setdefault(evento, "vivo")
        self.en_vuelo = []

    def vivos(self):
        return [(p, e) for p, agenda in self.agendas.items() for e, estado in agenda.items() if estado == "vivo"]


def _conexion_de(profesional):
    return uuid.uuid5(TENANT, str(profesional))


class Servicio:
    def __init__(self, mundo, suerte):
        self.m, self.suerte = mundo, suerte

    async def sincronizar_evento(self, profesional, evento):
        if profesional not in self.m.conectados:
            return ResultadoSync(AccionSync.SIN_CONEXION, None)
        agenda = self.m.agendas[profesional]
        if self.suerte == "caido":
            raise ErrorRedCalendar("sin red")
        ident = evento.id_externo or evento.id_a_crear
        if agenda.get(ident) == "borrado" or (evento.id_externo and ident not in agenda):
            raise ErrorApiCalendar(410)
        if self.suerte == "en_vuelo":
            self.m.en_vuelo.append((profesional, ident))
            raise ErrorRedCalendar("sin respuesta")
        agenda[ident] = "vivo"
        if self.suerte == "perdida":
            raise ErrorRedCalendar("sin respuesta")
        if self.suerte == "cortado":
            raise Corte
        return ResultadoSync(AccionSync.ACTUALIZADO if evento.id_externo else AccionSync.CREADO, ident)

    async def retirar_evento(self, profesional, ident):
        if not ident:
            return ResultadoSync(AccionSync.IGNORADO, None)
        if profesional not in self.m.conectados:
            return ResultadoSync(AccionSync.SIN_CONEXION, None)
        if self.suerte == "caido":
            raise ErrorRedCalendar("sin red")
        if self.m.agendas[profesional].get(ident) == "vivo":
            self.m.agendas[profesional][ident] = "borrado"
        return ResultadoSync(AccionSync.BORRADO, None)


class Conexion:
    def __init__(self, mundo):
        self.m = mundo

    async def execute(self, sql, *args):
        if sql == turnos_panel.SQL_GUARDAR_EVENTO:
            _, _, nuevo, previo, persona = args
            return self._guardar(nuevo, previo, persona)
        raise AssertionError(sql)

    def _guardar(self, nuevo, previo, persona):
        t = self.m.turno
        if t["professional_id"] != persona or t["google_calendar_event_id"] != previo:
            return "UPDATE 0"
        t["google_calendar_event_id"] = nuevo
        return "UPDATE 1"

    async def fetchrow(self, sql, *args):
        if sql == turnos_panel.SQL_TURNO:
            return self.m.fila_del_turno()
        if sql == enviador._SQL_LEER:
            return self.m.leido_por_el_enviador()
        if sql == enviador._SQL_RECLAMO_VIGENTE:
            return {"vigente": True, **self.m.leido_por_el_enviador()}
        return {"id": args[-1]}  # la persona del traspaso existe

    async def fetchval(self, sql, *args):
        t = self.m.turno
        if "encolar_aviso_negocio" in sql:
            params = args[1] if isinstance(args[1], str) else json.dumps(args[1])
            fila = {"tenant_id": TENANT, "id": uuid.uuid4(), "attempts": 0, "params": params}
            self.m.filas.append(fila)
            self.m.conectados_al_encolar[fila["id"]] = set(self.m.conectados)
            return self.m.filas[-1]["id"]
        if "write_audit_log" in sql:
            accion, datos = args[0], json.loads(args[3])
            if accion == "calendar_scrub_pending":
                self.m.anotadas.append(datos)
            elif accion == "calendar_scrub_resolved":
                self.m.anotadas = [
                    a
                    for a in self.m.anotadas
                    if (a["event_id"], a.get("integration_id")) != (datos["event_id"], datos.get("integration_id"))
                ]
            return uuid.uuid4()
        if "find_integration" in sql:
            return _conexion_de(args[0]) if args[0] in self.m.conectados else None
        if sql == enviador._SQL_GUARDAR:
            _, _, nuevo, previo, persona = args
            return self._guardar(nuevo, previo, persona) == "UPDATE 1"
        if sql == enviador._SQL_SOBRANTE:
            outbox, evento, motivo, persona = args
            persona = persona or t["professional_id"]
            # como `registrar_sobrante_calendar`: el de un traspaso no se anota de quien no pudo crear el evento
            antes = self.m.conectados_al_encolar.get(outbox, set())
            if motivo == "traspaso" and persona not in self.m.conectados | antes:
                return True
            anotada = {"event_id": evento, "professional_id": str(persona), "motivo": motivo}
            self.m.anotadas.append({**anotada, "integration_id": str(_conexion_de(persona))})
            return True
        if "professional_id" in sql and sql.startswith("select professional_id"):
            return t["professional_id"]
        if sql.startswith("select google_calendar_event_id"):
            return t["google_calendar_event_id"]
        return 0  # traspasos de hoy y turnos que quedan


@pytest.fixture
def armar(monkeypatch):
    mundo: dict = {}

    @asynccontextmanager
    async def tx(*_):
        yield Conexion(mundo["m"])

    async def leer_bloqueado(conn, tenant, turno):
        return conn.m.fila_del_turno()

    async def pasar_turno(conn, *, tenant_id, turno, destino):
        conn.m.turno.update(professional_id=destino, google_calendar_event_id=None)
        if "calendar_id_traspaso" in reasignar.SQL_PASAR:
            conn.m.turno["calendar_id_traspaso"] = uuid.uuid4().hex
        return None, []

    async def nada(*_, **__):
        return []

    class Almacen:
        async def buscar(self, tipo, profesional):
            return _conexion_de(profesional) if profesional in mundo["m"].conectados else None

    monkeypatch.setattr(reasignacion.t, "leer_bloqueado", leer_bloqueado)
    monkeypatch.setattr(reasignacion, "pasar_turno", pasar_turno)
    monkeypatch.setattr(reasignacion, "_encolar_aviso", nada)
    monkeypatch.setattr(reasignacion, "encolar_avisos_liberados", nada)
    monkeypatch.setattr(reasignacion, "abrir_tx", tx)
    monkeypatch.setattr(cierre_turnos, "abrir_tx", tx)
    monkeypatch.setattr(enviador, "tenant_tx", tx)
    monkeypatch.setattr(enviador, "crear_almacen", lambda base: Almacen())
    monkeypatch.setattr(enviador, "crear_calendario", lambda *a, **k: mundo["m"].servicio)
    logging.disable(logging.CRITICAL)

    def _armar():
        mundo["m"] = Mundo()
        return mundo["m"]

    yield _armar
    logging.disable(logging.NOTSET)


@asynccontextmanager
async def _fabrica_de(conn):
    yield _fabrica_de.mundo.servicio


async def _panel_sincroniza(m, suerte):
    """La sincronización que el panel hace después del COMMIT."""
    fila = m.fila_del_turno()
    cambio = cierre_turnos.CambioConfirmado(
        fila, fila["status"], fila["start_at"], fila["end_at"], sincronizar=True, plantilla=None
    )
    m.servicio = Servicio(m, suerte)
    try:
        await cierre_turnos.sincronizar_calendario(None, SESION, _fabrica_de, cambio)
    except Corte:
        pass
    finally:
        m.servicio = Servicio(m, "bien")


async def _procesar(m, sincronizador, fila, suerte="bien"):
    fila["attempts"] += 1
    m.servicio = Servicio(m, suerte)
    try:
        await sincronizador.sincronizar(fila)
        m.filas.remove(fila)
    except (enviador.FalloCalendario, Corte):
        pass  # se reintenta
    finally:
        m.servicio = Servicio(m, "bien")


def _limpiar(m):
    """La limpieza diaria: una decisión por evento y conexión, con el turno como está."""
    t = m.turno
    de_quien = {str(_conexion_de(p)): p for p in m.agendas}
    assert not [a for a in m.anotadas if uuid.UUID(a["professional_id"]) in m.nunca], m.anotadas
    for evento, conexion in {(a["event_id"], a.get("integration_id")) for a in m.anotadas}:
        persona = de_quien.get(conexion)
        if persona not in m.conectados:
            continue  # sin conexión no hay con qué borrar: de lo desconectado se ocupa el retiro
        que = accion(
            turno_id=TURNO,
            estado=t["status"],
            guardado=t["google_calendar_event_id"],
            traspaso=t["calendar_id_traspaso"],
            evento=evento,
            conexion=conexion,
            conexion_actual=str(_conexion_de(t["professional_id"])),
        )
        if que == "borrar" and m.agendas[persona].get(evento) == "vivo":
            m.agendas[persona][evento] = "borrado"
    m.anotadas = []


async def _anotar_tarde(m, sincronizador, antes):
    """El enviador, que seguía con el turno de antes, no logra retirar de la agenda anterior y lo anota de nuevo, con
    motivo `reclamo_perdido`: la anotación más nueva de esos eventos deja de ser la del traspaso."""
    turno = enviador.TurnoDeCalendario.desde_fila(antes)
    for evento in reasignacion._eventos_posibles({**m.fila_del_turno(), **m.previo}):
        m.servicio = Servicio(m, "caido")
        await sincronizador._retirar_del_anterior(Conexion(m), uuid.uuid4(), turno, evento)
        m.servicio = Servicio(m, "bien")


async def _correr(m, destinos, creaciones, filas, retiros, tarde, cancela_tras, desconecta=None):
    _fabrica_de.mundo = m
    sincronizador = enviador.SincronizadorCalendario(None, google=object(), cliente_http=None)
    await _panel_sincroniza(m, creaciones[0])
    for i, destino in enumerate(destinos):
        anterior = m.turno["professional_id"]
        antes, m.previo = m.leido_por_el_enviador(), dict(m.turno)
        pasados, no_pasados, _ = await reasignacion.pasar(Conexion(m), SESION, anterior, [(TURNO, destino)])
        assert no_pasados == []
        m.servicio = Servicio(m, retiros[i])
        await reasignacion._retirar_evento_anterior(None, SESION, _fabrica_de, pasados[0])
        if tarde:
            await _anotar_tarde(m, sincronizador, antes)
        m.aterrizar()  # lo que seguía en vuelo llega después de que se retiró
        if desconecta is not None and desconecta[1] == i:
            m.conectados.discard(desconecta[0])
        await _panel_sincroniza(m, creaciones[i + 1])
        if filas[i] != "despues":
            for fila in list(m.filas):
                await _procesar(m, sincronizador, fila, filas[i])
        if cancela_tras == i:
            m.turno["status"] = "cancelled"
            if m.turno["google_calendar_event_id"]:
                await _panel_sincroniza(m, "bien")
            break
    m.aterrizar()
    for _ in range(2):
        for fila in list(m.filas):
            await _procesar(m, sincronizador, fila)
        _limpiar(m)
    assert m.filas == []


def _combinaciones(destinos):
    pasos = len(destinos)
    return itertools.product(
        itertools.product(CREACIONES, repeat=pasos + 1),
        itertools.product(FILAS, repeat=pasos),
        itertools.product(RETIROS, repeat=pasos),
        (False, True),  # si después de cada traspaso el enviador vuelve a anotar lo de la persona anterior
        (None, *range(pasos)),
    )


@pytest.mark.parametrize("cadena", list(CADENAS))
def test_al_final_queda_un_solo_evento_en_la_agenda_de_quien_tiene_el_turno(armar, cadena):
    destinos = CADENAS[cadena]

    async def recorrer():
        malos, total = [], 0
        for creaciones, filas, retiros, tarde, cancela_tras in _combinaciones(destinos):
            m = armar()
            await _correr(m, destinos, creaciones, filas, retiros, tarde, cancela_tras)
            total += 1
            esperado = [] if m.turno["status"] == "cancelled" else [m.turno["professional_id"]]
            if [p for p, _ in m.vivos()] != esperado:
                malos.append((creaciones, filas, retiros, tarde, cancela_tras, m.vivos()))
        return malos, total

    malos, total = asyncio.run(recorrer())
    assert total == len(list(_combinaciones(destinos)))
    assert malos == [], f"{len(malos)} de {total} combinaciones, por ejemplo {malos[:3]}"


def _sin_calendario(destinos):
    """Quién no tiene Calendar y desde cuándo: nunca lo tuvo, o lo desconectó después de un traspaso."""
    for persona in sorted({A, *destinos}):
        yield persona, None
        yield from ((persona, i) for i in range(len(destinos)))


@pytest.mark.parametrize("cadena", list(CADENAS))
def test_quien_no_tiene_calendario_no_queda_con_eventos_ni_con_limpiezas_imposibles(armar, cadena):
    destinos = CADENAS[cadena]
    pasos = len(destinos)

    async def recorrer():
        malos = []
        for (persona, desde), creaciones, filas, cancela_tras in itertools.product(
            _sin_calendario(destinos),
            itertools.product(CREACIONES, repeat=pasos + 1),
            itertools.product(FILAS, repeat=pasos),
            (None, *range(pasos)),
        ):
            m = armar()
            if desde is None:
                m.conectados.discard(persona)
                m.nunca = {persona}
            desconecta = None if desde is None else (persona, desde)
            retiros = ("bien",) * pasos
            await _correr(m, destinos, creaciones, filas, retiros, False, cancela_tras, desconecta)
            actual = m.turno["professional_id"]
            esperado = [actual] if m.turno["status"] == "confirmed" and actual in m.conectados else []
            # lo de la agenda desconectada lo borra el retiro, que acá no se modela
            vivos = [p for p, _ in m.vivos() if p in m.conectados]
            if vivos != esperado:
                malos.append((persona, desde, creaciones, filas, cancela_tras, m.vivos()))
        return malos

    malos = asyncio.run(recorrer())
    assert malos == [], f"{len(malos)} combinaciones, por ejemplo {malos[:3]}"


@pytest.mark.parametrize("creacion", ["en_vuelo", "cortado", "perdida"])
def test_cancelar_mientras_se_crea_el_evento_no_deja_ninguno(armar, creacion):
    """Sin traspaso y sin id guardado, quien cancela encola el repaso que borra el evento por su id fijo."""

    async def recorrer():
        m = armar()
        _fabrica_de.mundo = m
        await _panel_sincroniza(m, creacion)
        assert m.turno["google_calendar_event_id"] is None
        m.turno["status"] = "cancelled"
        await repasar_evento_sin_guardar(Conexion(m), booking_id=TURNO, evento_id=None)
        m.aterrizar()  # lo que seguía en vuelo llega antes de que venza la demora
        sincronizador = enviador.SincronizadorCalendario(None, google=object(), cliente_http=None)
        for fila in list(m.filas):
            await _procesar(m, sincronizador, fila)
        assert m.filas == [] and m.vivos() == []

    asyncio.run(recorrer())
