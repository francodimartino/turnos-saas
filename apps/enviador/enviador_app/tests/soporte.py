"""Dobles de prueba del enviador: una base falsa que responde lo mismo que las funciones reales y canales simulados.

Lo que depende de SQL (qué devuelve `resolve_outbox_delivery`, el reclamo con SKIP LOCKED, el aislamiento entre tenants)
se prueba contra Postgres en los tests de integración: acá las respuestas de la base se fijan a mano, con las columnas y
los tipos que devuelven las funciones.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
from platform_tenancy.testing import TransaccionPorExecute
from turnos_email import ErrorEmail

from enviador_app import espera

UTC = timezone.utc  # noqa: UP017
# Solo para que una prueba rota no se cuelgue: ninguna aserción depende de cuánto tarda la máquina.
CORTE_SI_SE_CUELGA_SEG = 60
INICIO = datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
CHAT = "5491155550077"
EMAIL_CLIENTE = "ana.perez@ejemplo.test"
EMAIL_NEGOCIO = "duenia@negocio.test"
TOKEN = f"123456:{uuid.uuid4().hex}"


async def hasta(condicion):
    """Cede el control hasta que lo que la prueba espera se puede observar."""

    async def mirar():
        while not condicion():  # noqa: ASYNC110 - los simuladores no tienen un evento al que esperar
            await asyncio.sleep(0)

    await asyncio.wait_for(mirar(), CORTE_SI_SE_CUELGA_SEG)


def observar_semaforos(monkeypatch) -> list:
    """Los semáforos que se creen de acá en adelante, para poder mirar quién quedó esperando su cupo."""
    creados = []

    class Observado(asyncio.Semaphore):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            creados.append(self)

    monkeypatch.setattr(asyncio, "Semaphore", Observado)
    return creados


def esperan(*semaforos) -> int:
    """Cuántos esperan un cupo. `asyncio` no lo expone: se mira la cola interna."""
    return sum(not turno.done() for s in semaforos for turno in (s._waiters or ()))


class RondasDelCorte:
    """Observa que un corte llegó a quien no se suelta (`esperar_hasta_el_final`). Cada vez que alguien empieza a
    esperar un cierre suma una ronda, y cada corte que recibe mientras espera suma otra."""

    def __init__(self, monkeypatch):
        self.rondas = 0

        async def wait(tareas):
            self.rondas += 1
            return await asyncio.wait(tareas)

        doble = SimpleNamespace(wait=wait, CancelledError=asyncio.CancelledError)
        monkeypatch.setattr(espera, "asyncio", doble)


# Valor de `plazo_fila_seg` que no vence por reloj sino cuando la prueba lo dice (`PlazoDeFila`).
PLAZO_QUE_VENCE_LA_PRUEBA = 10**6


class PlazoDeFila:
    """El plazo de la fila vence recién cuando la prueba ya observó lo que tenía que pasar antes. Reemplaza, solo para
    `PLAZO_QUE_VENCE_LA_PRUEBA`, la espera con la que el procesador aplica ese plazo."""

    def __init__(self, monkeypatch):
        self.vencido = asyncio.Event()
        real = asyncio.wait

        # La misma firma que `asyncio.wait`, a la que reemplaza.
        async def wait(tareas, *, timeout=None, return_when=asyncio.ALL_COMPLETED):  # noqa: ASYNC109
            if timeout != PLAZO_QUE_VENCE_LA_PRUEBA:
                return await real(tareas, timeout=timeout, return_when=return_when)
            aviso = asyncio.ensure_future(self.vencido.wait())
            pendientes = set(tareas)
            while pendientes and not aviso.done():
                hechas, _ = await real(pendientes | {aviso}, return_when=asyncio.FIRST_COMPLETED)
                pendientes -= hechas
            aviso.cancel()
            return set(tareas) - pendientes, pendientes

        monkeypatch.setattr(asyncio, "wait", wait)

    async def vencer_tras(self, procesando, paso):
        """Lanza `procesando`, espera a que `paso` se cumpla, vence el plazo y devuelve la salida."""
        tarea = asyncio.ensure_future(procesando)
        await hasta(paso)
        self.vencido.set()
        return await asyncio.wait_for(tarea, CORTE_SI_SE_CUELGA_SEG)


def fila(tenant, template="turno_confirmado", intentos=1, *, negocio=False):
    """Una fila de `claim_notification_outbox` (las del negocio no tienen ficha ni canal de origen)."""
    return {
        "id": uuid.uuid4(),
        "tenant_id": tenant,
        "end_customer_id": None if negocio else uuid.uuid4(),
        "channel": None if negocio else "telegram",
        "template": template,
        "params": json.dumps({"booking_id": str(uuid.uuid4()), "inicio": INICIO.isoformat()}),
        "attempts": intentos,
    }


def destino(canal, identificador, *, clave=None, entregado=False, destino_fila="cliente", **cambios):
    """Una fila de `resolve_outbox_delivery`."""
    base = {
        "channel": canal,
        "channel_user_id": identificador,
        "tenant_active": True,
        "booking_status": "confirmed",
        "service_name": "Corte de pelo",
        "professional_name": "Ana",
        "starts_at": INICIO,
        "pending_expires_at": None,
        "destino": destino_fila,
        "clave": clave or f"cc:{canal}",
        "entregado": entregado,
        "anonimizada": False,
        "negocio_nombre": "Peluquería Sol",
    }
    return {**base, **cambios}


def telegram(**cambios):
    return destino("telegram", CHAT, clave="cc:tg", **cambios)


def email(**cambios):
    return destino("email", EMAIL_CLIENTE, clave="cc:mail", **cambios)


def destino_de_calendario(**cambios):
    """El único destino de una fila `sincronizacion_calendar`, como lo devuelve `resolve_outbox_delivery`."""
    return destino("calendar", None, clave="calendar", destino_fila="negocio", **cambios)


def turno_de_calendario(**cambios):
    """Una fila de `leer_turno_calendar`: el estado vigente del turno al que apunta la fila."""
    base = {
        "booking_id": uuid.uuid4(),
        "estado": "confirmed",
        "profesional_id": uuid.uuid4(),
        "evento_id": None,
        "inicio": INICIO,
        "fin": INICIO + timedelta(minutes=30),
        "servicio": "Corte de pelo",
        "cliente": "Ana Perez",
        "cliente_anonimizado": False,
        "tenant_activo": True,
        "id_traspaso": None,  # el id que el traspaso guardó en el turno
    }
    return {**base, **cambios}


def sin_canal(**cambios):
    """Lo que devuelve la función cuando no hay a quién enviar: una fila con canal e identificador nulos."""
    return destino(None, None, clave=None, **cambios)


class Mundo:
    """Estado de la base falsa: lo que cada función recibió, con el contexto de tenant de la transacción."""

    def __init__(self):
        self.destinos = {}  # id de la fila -> filas de resolve_outbox_delivery
        self.entregas = {}  # (id, clave) -> (estado, error): lo registrado, que resolve devuelve como `entregado`
        self.cierres = []  # (id, status, error, retry, tenant del contexto)
        self.registros = []  # (tenant del contexto, end_customer_id, channel, template, status)
        self.integraciones = {}  # tenant -> secret (json) o None
        self.cierres_perdidos = set()  # ids de filas que otro proceso ya cerró
        self.falla_resolver = False
        self.motivos = {}  # id de la fila -> lo que devuelve `motivo_rechazo_outbox`
        self.reasignaciones = {}  # id de la fila -> lo que devuelve `reasignacion_de_outbox`
        self.huellas_de_enlace = []
        self.lecturas_de_motivo = []  # (contexto de tenant, id de la fila)
        self.falla_registrar_entrega = None
        self.registro_rechazado = False  # la base devuelve `false` al registrar: la fila ya no es de esta instancia
        self.reclamos_usados = []  # el token del reclamo (`attempts`) con que se cerró o se registró cada vez
        self.falla_registro_envio = None
        self.falla_cierre = None
        self.entregas_llamadas = []  # (tenant del contexto, id, clave, estado, error)
        self.colgar_sent_una_vez = False  # la primera escritura de `sent` en el log no vuelve (la cancelan ahí)
        self.demora_entrega = 0.0  # lo que tarda `registrar_entrega_outbox` (3600 = no vuelve)
        self.entregas_en_vuelo = 0
        self.entregas_empezadas = 0
        self.sostener_entrega = None  # asyncio.Event: la escritura de la entrega no termina hasta que se abra
        self.entregas_a_la_vez = 0  # el máximo de escrituras de entrega que coincidieron
        self.colgar_lectura_token = False
        self.lecturas_colgadas = 0
        self.falla_lectura_token = None  # la base falla al leer el token del bot (no que el negocio no tenga bot)
        self.rol = "enviador"  # lo que responde la base sobre el rol de la conexión
        self.falla_fetchrow = None
        self.lecturas_de_secret = []  # tenant del contexto de cada lectura del token del bot
        self.cola = []  # filas pendientes que `claim_notification_outbox` entrega, en orden
        self.reclamos = []  # argumentos de cada reclamo
        self.falla_reclamo = []  # excepciones que lanzan los próximos reclamos (una por reclamo)
        self.tx_abiertas = 0  # transacciones abiertas en este momento (BEGIN sin su COMMIT/ROLLBACK)
        self.http_con_tx = []  # cuántas transacciones había abiertas en cada llamada externa (tiene que ser 0)
        # Calendar: el turno de cada fila `sincronizacion_calendar` (id de la fila -> id del turno), los turnos y lo que
        # la base respondió o recibió de las tres funciones del enviador.
        self.turno_de_fila = {}
        self.turnos = {}  # id del turno -> dict como `turno_de_calendario` (lo que se guarda y se vuelve a leer)
        self.calendario_conectado = set()  # profesionales con integración de Google Calendar
        self.refresh_tokens = {}  # id de integración -> secret (json) con el refresh token
        self.guardados = []  # (tenant del contexto, id de la fila, id del evento, id previo) de cada guardado
        self.reclamo_de_fila = {}  # id de fila -> `attempts` vigente en la base (otra instancia la reclamó si difiere)
        self.filas_cerradas = set()  # ids de filas que ya no están `pending` (la base real no las lee ni las escribe)
        self.reclamos_calendario = []  # el token del reclamo con que se guardó o se registró un fallo, cada vez
        self.fallos_calendario = []  # (tenant del contexto, id de la fila, motivo, id del evento) de cada fallo
        self.falla_guardar_evento = None
        self.falla_reclamo_vigente = None
        self.cambios_al_estado = []  # cambian el turno tras la próxima lectura del reclamo
        self.calendarios_de_sobrantes = []  # de quién era el calendario de cada sobrante (None: la persona del turno)
        self.sobrante_rechazado = False  # `registrar_sobrante_calendar` devuelve false
        self.sobrantes = []  # (tenant, fila, evento, motivo) de cada `registrar_sobrante_calendar`
        self.antes_de_guardar = []  # corutinas (una por guardado) que corren justo antes de que la base responda
        self.falla_registrar_fallo = None  # `registrar_fallo_calendar` falla: la fila no se cierra
        self.demora_registrar_fallo = 0.0
        self.inferidos = []  # el `p_inferir_evento` de cada fallo registrado
        self.falla_leer_turno = None
        self.falla_find_integration = None
        self.falla_leer_turno_siempre_desde = None  # tras esta cantidad de lecturas, `leer_turno_calendar` falla
        self.lecturas = []  # (contexto de tenant, id de la fila) de cada lectura de destinatarios o de turno
        self.calendario_desconectado = set()  # quienes lo tuvieron y lo desconectaron con la fila ya encolada
        self.cambios_al_leer = []  # funciones que cambian los turnos tras la próxima lectura (una por lectura)

    def poner(self, fila_, destinos):
        self.destinos[fila_["id"]] = [] if destinos is None else destinos if isinstance(destinos, list) else [destinos]

    def con_turno(self, fila_, turno=None, **cambios):
        """Deja la fila `sincronizacion_calendar` apuntando a un turno (el estado que la base devolverá) y con su
        destino `calendar` para `resolve_outbox_delivery`."""
        turno = turno or turno_de_calendario(**cambios)
        self.turno_de_fila[fila_["id"]] = turno["booking_id"]
        self.turnos[turno["booking_id"]] = turno
        self.poner(fila_, [destino_de_calendario()])
        return turno

    def con_calendario(self, turno, token="refresh-de-prueba"):  # noqa: S107 - valor de prueba
        """El profesional del turno conectó Google Calendar."""
        self.calendario_conectado.add(turno["profesional_id"])
        self.refresh_tokens[turno["profesional_id"]] = json.dumps({"refresh_token": token})

    def con_bot(self, tenant, token=TOKEN):
        self.integraciones[str(tenant)] = json.dumps({"bot_token": token})

    @asynccontextmanager
    async def acquire(self):
        yield Conexion(self)

    async def fetchrow(self, sql, *args):
        """`select current_user, session_user` del pool (la comprobación del rol)."""
        if self.falla_fetchrow is not None:
            raise self.falla_fetchrow
        return {"actual": self.rol, "sesion": self.rol}


class Conexion(TransaccionPorExecute):
    def __init__(self, mundo):
        self.m = mundo
        self.contexto = None

    async def execute(self, sql, *args):
        if sql.startswith("BEGIN"):
            self.m.tx_abiertas += 1
        elif sql in ("COMMIT", "ROLLBACK"):
            self.m.tx_abiertas -= 1
        if "set_config('app.current_tenant_id'" in sql:
            self.contexto = args[0]

    async def fetchrow(self, sql, *args):
        if "reasignacion_de_outbox" in sql:
            self.m.huellas_de_enlace.append(args[1])
            return self.m.reasignaciones.get(args[0])
        filas = await self.fetch(sql, *args)
        return filas[0] if filas else None

    async def fetch(self, sql, *args):
        if "calendar_reclamo_vigente" in sql:
            if self.m.falla_reclamo_vigente is not None:
                raise self.m.falla_reclamo_vigente
            id_, reclamo = args
            vigente = id_ not in self.m.filas_cerradas and self.m.reclamo_de_fila.get(id_, reclamo) == reclamo
            turno = self.m.turnos.get(self.m.turno_de_fila.get(id_))  # el turno se lee aunque la fila esté cerrada
            leida = dict(turno) if turno is not None else None
            if self.m.cambios_al_estado:
                self.m.cambios_al_estado.pop(0)(self.m)  # cambian el turno después de esta lectura
            turno = leida
            if turno is None:
                vacio = {k: None for k in ("booking_id", "estado", "profesional_id", "evento_id", "inicio", "fin")}
                return [
                    {
                        **vacio,
                        "vigente": vigente,
                        "servicio": None,
                        "cliente": None,
                        "cliente_anonimizado": False,
                        "a_limpiar": True,
                    }
                ]
            return [
                {
                    **turno,
                    "vigente": vigente,
                    "a_limpiar": turno["estado"] == "cancelled" or turno["cliente_anonimizado"],
                }
            ]
        if "claim_notification_outbox" in sql:
            self.m.reclamos.append(args)
            if self.m.falla_reclamo:
                raise self.m.falla_reclamo.pop(0)
            entregadas, self.m.cola = self.m.cola[: args[0]], self.m.cola[args[0] :]
            return entregadas
        if "consultar_entregas_outbox" in sql:
            assert self.contexto is not None, "consultar_entregas_outbox exige el contexto de tenant"
            return [
                {"clave": clave, "estado": estado, "error": error}
                for (id_, clave), (estado, error) in self.m.entregas.items()
                if id_ == args[0]
            ]
        if "leer_turno_calendar" in sql:
            assert self.contexto is not None, "leer_turno_calendar exige el contexto de tenant"
            self.m.lecturas.append((self.contexto, args[0]))
            if self.m.falla_leer_turno is not None:
                raise self.m.falla_leer_turno
            turno = None if args[0] in self.m.filas_cerradas else self.m.turnos.get(self.m.turno_de_fila.get(args[0]))
            # `a_limpiar` es la regla de la base: turno cancelado o ficha anonimizada, en cualquier estado
            leido = (
                []
                if turno is None
                else [{**turno, "a_limpiar": turno["estado"] == "cancelled" or turno["cliente_anonimizado"]}]
            )
            if self.m.cambios_al_leer:
                self.m.cambios_al_leer.pop(0)(self.m)
            return leido
        assert "resolve_outbox_delivery" in sql, sql
        assert self.contexto is not None, "resolve_outbox_delivery exige el contexto de tenant"
        self.m.lecturas.append((self.contexto, args[0]))
        if self.m.falla_resolver:
            raise RuntimeError("base caída")
        salida = []
        for d in self.m.destinos.get(args[0], []):
            entrega = self.m.entregas.get((args[0], d["clave"]))
            salida.append({**d, "entregado": d["entregado"] or (entrega is not None and entrega[0] == "sent")})
        return salida

    async def fetchval(self, sql, *args):
        assert self.contexto is not None, f"sin contexto de tenant: {sql}"
        if "motivo_rechazo_outbox" in sql:
            self.m.lecturas_de_motivo.append((str(self.contexto), args[0]))
            return self.m.motivos.get(args[0])
        if "registrar_entrega_reclamada" in sql:
            self.m.entregas_en_vuelo += 1
            self.m.entregas_empezadas += 1
            self.m.entregas_a_la_vez = max(self.m.entregas_a_la_vez, self.m.entregas_en_vuelo)
            try:
                if self.m.demora_entrega:
                    await asyncio.sleep(self.m.demora_entrega)
                if self.m.sostener_entrega is not None:
                    await self.m.sostener_entrega.wait()
            finally:
                self.m.entregas_en_vuelo -= 1
            self.m.entregas_llamadas.append((self.contexto, args[0], *args[2:]))
            if self.m.falla_registrar_entrega is not None:
                raise self.m.falla_registrar_entrega
            id_, reclamo, clave, estado, error = args
            self.m.reclamos_usados.append(reclamo)
            if self.m.registro_rechazado:
                return False
            previo = self.m.entregas.get((id_, clave))
            if previo is not None and previo[0] == "sent":
                return False
            self.m.entregas[(id_, clave)] = (estado, error)
            return True
        if "cerrar_outbox_reclamado" in sql:
            if self.m.falla_cierre is not None:
                raise self.m.falla_cierre
            self.m.reclamos_usados.append(args[1])
            if args[0] in self.m.filas_cerradas or self.m.reclamo_de_fila.get(args[0], args[1]) != args[1]:
                return False  # la base solo cierra una fila `pending` con el reclamo de quien la cierra
            self.m.cierres.append((args[0], *args[2:], self.contexto))
            if args[2] in ("sent", "failed") and args[0] not in self.m.cierres_perdidos:
                self.m.filas_cerradas.add(args[0])
            return args[0] not in self.m.cierres_perdidos
        if "find_integration" in sql:
            if self.m.falla_find_integration is not None:
                raise self.m.falla_find_integration
            if args[0] == "google_calendar":
                return (
                    args[1] if args[1] in self.m.calendario_conectado else None
                )  # el id de la integración es el del profesional
            return uuid.uuid4() if self.m.integraciones.get(self.contexto) is not None else None
        if "registrar_sobrante_calendar" in sql:
            if self.m.sobrante_rechazado or args[0] not in self.m.turno_de_fila:
                return False  # la base solo registra sobre filas de Calendar del negocio del contexto
            # como la base: quien no pudo crear el evento de un traspaso (nunca tuvo Calendar) no deja limpieza
            if args[2] == "traspaso" and args[3] not in self.m.calendario_conectado | self.m.calendario_desconectado:
                return True
            self.m.sobrantes.append((self.contexto, *args[:3]))
            self.m.calendarios_de_sobrantes.append(args[3])
            return True
        if "guardar_evento_calendar" in sql:
            if self.m.antes_de_guardar:
                await self.m.antes_de_guardar.pop(0)()
            if self.m.falla_guardar_evento is not None:
                raise self.m.falla_guardar_evento
            id_, reclamo, evento, previo, profesional = args
            self.m.reclamos_calendario.append(reclamo)
            if id_ in self.m.filas_cerradas:
                return False  # la base real solo escribe filas `pending`
            if id_ in self.m.reclamo_de_fila and self.m.reclamo_de_fila[id_] != reclamo:
                return False  # otra instancia reclamó la fila: la base no escribe
            self.m.guardados.append((self.contexto, id_, evento, previo))
            turno = self.m.turnos.get(self.m.turno_de_fila.get(id_))
            if turno is None or turno["profesional_id"] != profesional:
                return False  # ya no es de la persona en cuyo calendario se creó
            if turno["evento_id"] != previo or turno["evento_id"] == evento:
                return False
            turno["evento_id"] = evento
            return True
        if "registrar_fallo_calendar" in sql:
            if self.m.demora_registrar_fallo:
                await asyncio.sleep(self.m.demora_registrar_fallo)
            if self.m.falla_registrar_fallo is not None:
                raise self.m.falla_registrar_fallo
            # la función de la base cierra la fila `failed` y deja el registro en la misma transacción
            id_, reclamo, motivo, evento, inferir = args
            self.m.reclamos_calendario.append(reclamo)
            if id_ in self.m.reclamo_de_fila and self.m.reclamo_de_fila[id_] != reclamo:
                return False  # otra instancia reclamó la fila: la base no cierra ni registra nada
            self.m.fallos_calendario.append((self.contexto, id_, motivo, evento))
            self.m.inferidos.append(inferir)
            self.m.cierres.append((id_, "failed", motivo, None, self.contexto))
            return id_ not in self.m.cierres_perdidos
        if "get_integration_secret" in sql:
            if args[0] in self.m.refresh_tokens:
                return self.m.refresh_tokens[args[0]]
            if self.m.colgar_lectura_token:
                self.m.lecturas_colgadas += 1
                await asyncio.sleep(3600)
            if self.m.falla_lectura_token is not None:
                raise self.m.falla_lectura_token
            self.m.lecturas_de_secret.append(self.contexto)
            return self.m.integraciones[self.contexto]
        if "record_notification_attempt" in sql:
            if args[3] == "sent" and self.m.colgar_sent_una_vez:
                self.m.colgar_sent_una_vez = False
                await asyncio.sleep(3600)
            if self.m.falla_registro_envio is not None:
                raise self.m.falla_registro_envio
            cliente, canal, plantilla, estado = args[:4]
            self.m.registros.append((self.contexto, cliente, canal, plantilla, estado))
            return uuid.uuid4()
        raise AssertionError(sql)


async def sin_espera(_):
    return None


class Esperas:
    """`esperar` que recuerda cuánto pidió esperar y no duerme."""

    def __init__(self):
        self.segundos = []

    async def __call__(self, segundos):
        self.segundos.append(segundos)


class Reportes:
    def __init__(self):
        self.items = []

    def __call__(self, descripcion, **etiquetas):
        self.items.append((descripcion, etiquetas))


class Telegram:
    """Bot API simulada: `estados` por chat (por defecto 200). Guarda cada pedido (token en la URL, cuerpo)."""

    def __init__(self, estados=None, error_de_red=None, mundo=None):
        self.estados = estados or {}
        self.error_de_red = error_de_red
        self.mundo = mundo
        self.pedidos = []
        self.cliente = httpx.AsyncClient(transport=httpx.MockTransport(self._responder))

    def _responder(self, req):
        if self.mundo is not None:
            self.mundo.http_con_tx.append(self.mundo.tx_abiertas)
        if self.error_de_red is not None:
            raise self.error_de_red
        cuerpo = json.loads(req.content)
        self.pedidos.append((str(req.url), cuerpo))
        estado = self.estados.get(cuerpo["chat_id"], 200)
        if estado == 200:
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(
            estado, json={"ok": False, "error_code": estado, "description": "descripcion del proveedor"}
        )

    @property
    def chats(self):
        return [c["chat_id"] for _, c in self.pedidos]


class CorreoSimulado:
    """Cliente de email que guarda lo enviado y falla con el `ErrorEmail` que se le indique por dirección."""

    def __init__(self, errores=None, mundo=None, error_siempre=None):
        self.errores = errores or {}
        self.error_siempre = error_siempre  # el mismo error para cualquier dirección
        self.mundo = mundo
        self.enviados = []
        self.claves = []  # la clave de idempotencia de cada envío, en el orden de `enviados`

    async def enviar(self, destino_, asunto, texto, html=None, *, clave_idempotencia=None):
        if self.mundo is not None:
            self.mundo.http_con_tx.append(self.mundo.tx_abiertas)
        self.enviados.append((destino_, asunto, texto))
        self.claves.append(clave_idempotencia)
        error = self.error_siempre or self.errores.get(destino_)
        if error is not None:
            raise error


class GoogleSimulado:
    """Google Calendar simulado (el endpoint de tokens y la API de eventos), con lo que `platform_calendar` espera.

    `eventos` es lo que hay en el calendario (id -> cuerpo). Crear con un id que ya existe da 409, reescribir uno que no
    existe da 404 (o 410 si estaba en `borrados`) y borrar uno que no existe da 404, igual que Google. Cada pedido queda
    en `pedidos` (método, id del evento, cuerpo) y, si se da el `mundo`, se anota cuántas transacciones había abiertas.
    """

    def __init__(self, mundo=None):
        self.mundo = mundo
        self.eventos = {}
        self.borrados = set()
        self.pedidos = []
        self.pedidos_de_token = 0
        self.refresh_usados = []  # el refresh token de cada pedido de token a Google, en orden
        self.token_valido = True  # False: el refresh token fue revocado (invalid_grant)
        self.errores = []  # estados HTTP que devuelven los próximos pedidos a la API de eventos (uno por pedido)
        self.error_de_red = None
        self.tras_crear = None  # corrutina que corre después de que Google creó el evento y antes de contestar
        self.tras_reescribir = None  # lo mismo, después de aplicar un PUT
        self.demora = 0.0  # lo que tarda en contestar un pedido de eventos (3600 = no contesta)
        self.entrados = 0  # pedidos de eventos que llegaron, aunque todavía no se hayan contestado
        self.retener = None  # asyncio.Event: los pedidos de eventos no se contestan hasta que se abra
        self.creados = 0
        self.cliente = httpx.AsyncClient(transport=httpx.MockTransport(self._responder_async))

    async def _responder_async(self, req):
        if self.mundo is not None:
            self.mundo.http_con_tx.append(self.mundo.tx_abiertas)
        if req.url.host == "oauth2.googleapis.com":
            self.pedidos_de_token += 1
            self.refresh_usados.append(parse_qs(req.content.decode()).get("refresh_token", [""])[0])
            if not self.token_valido or not self.refresh_usados[-1]:  # Google rechaza un refresh token vacío
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "acceso-de-prueba", "expires_in": 3600})
        if self.error_de_red is not None:
            raise self.error_de_red
        self.entrados += 1
        if self.demora:
            await asyncio.sleep(self.demora)
        if self.retener is not None:
            await self.retener.wait()
        evento = req.url.path.rsplit("/", 1)[-1]
        evento = None if evento == "events" else evento
        cuerpo = json.loads(req.content) if req.content else {}
        self.pedidos.append((req.method, evento, cuerpo))
        if self.errores:
            estado = self.errores.pop(0)
            if estado is not None:
                return httpx.Response(estado, json={"error": {"message": "descripcion del proveedor"}})
        if req.method == "POST":
            nuevo = cuerpo.get("id") or f"google-{uuid.uuid4().hex[:12]}"
            if nuevo in self.eventos or nuevo in self.borrados:
                return httpx.Response(409, json={"error": {"message": "ya existe"}})
            self.eventos[nuevo] = cuerpo
            self.creados += 1
            if self.tras_crear is not None:
                await self.tras_crear()
            return httpx.Response(200, json={"id": nuevo})
        if req.method == "PUT":
            if evento in self.eventos:
                self.eventos[evento] = cuerpo
                if self.tras_reescribir is not None:
                    await self.tras_reescribir()
                return httpx.Response(200, json={"id": evento})
            return httpx.Response(410 if evento in self.borrados else 404, json={"error": {"message": "no existe"}})
        if req.method == "PATCH":  # lo que hace `anonimizar_eventos`
            if evento in self.eventos:
                self.eventos[evento] = {**self.eventos[evento], **cuerpo}
                return httpx.Response(200, json={"id": evento})
            return httpx.Response(410 if evento in self.borrados else 404, json={"error": {"message": "no existe"}})
        if req.method == "DELETE":
            if evento in self.eventos:
                del self.eventos[evento]
                self.borrados.add(evento)
                return httpx.Response(204)
            return httpx.Response(410 if evento in self.borrados else 404, json={"error": {"message": "no existe"}})
        raise AssertionError(req.method)

    def metodos(self):
        return [m for m, _, _ in self.pedidos]


def error_email(estado=None):
    return ErrorEmail(estado_http=estado)
