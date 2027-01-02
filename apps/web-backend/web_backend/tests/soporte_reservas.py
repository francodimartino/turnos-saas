"""Doble en memoria de lo que las reservas leen y escriben (catálogo, fichas, turnos, outbox y topes por IP).

Devuelve lo mismo que la base real para cada sentencia de `consultas_reservas` y de `turnos_dominio` que corre una
reserva (las claves son los alias del SQL; donde la base da null, `None`), aplica como la RLS el negocio de la
transacción abierta y deshace todo lo escrito ante un ROLLBACK (o un `rollback to savepoint`). La lógica del SQL
(solapes, conteos por hora, grants, triggers) no se prueba contra este doble sino en `test_integracion_reservas`,
contra Postgres con el rol `web_reservas`.
"""

import copy
import json
import math
import re
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import asyncpg
from turnos_dominio import alta, asignacion, avisos, cambios, consulta
from turnos_dominio.mover import SQL_TURNO_PARA_MOVER
from turnos_queries.bloqueo import SQL_BLOQUEAR_PROFESIONAL

from web_backend import consultas as sql_negocio
from web_backend import consultas_datos as sql_datos
from web_backend import consultas_reservas as sql
from web_backend.acceso import email_alias
from web_backend.tests.soporte_acceso import NO_MANEJADA, EstadoAcceso
from web_backend.tests.soporte_enlace import EnlaceEnMemoria
from web_backend.tests.soporte_espera import EsperaEnMemoria

UTC = timezone.utc  # noqa: UP017 - datetime.UTC no existe en Python 3.10
VENTANA_SEG = 3600
CONEXION_CAIDA = "caida"  # en `fallas`: en vez de un SQLSTATE, una conexión que se corta


class ErrorDeBase(Exception):
    """Un error de la base con su SQLSTATE (23P01 es el choque del exclusion constraint)."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


class EstadoReservas(EnlaceEnMemoria, EsperaEnMemoria):
    def __init__(self, acceso: EstadoAcceso, ahora: datetime) -> None:
        self.acceso = acceso
        self.ahora = ahora
        # id de ficha -> lo que la base guarda de ella (los datos de la ficha creada por el acceso se completan acá)
        self.fichas: dict[uuid.UUID, dict] = {}
        # (negocio, profesional, servicio) -> pareja que se puede reservar
        self.catalogo: dict[tuple[uuid.UUID, uuid.UUID, uuid.UUID], dict] = {}
        self.reglas: dict[uuid.UUID, list[tuple[int, time, time]]] = {}
        # Bloqueos de la agenda: (profesional o `None` si es de todo el local, desde, hasta).
        self.bloqueos: list[tuple[uuid.UUID | None, datetime, datetime]] = []
        self.settings: dict[uuid.UUID, dict[str, str]] = {}
        self.bookings: list[dict] = []
        self.reservas_ip: list[dict] = []
        self.outbox: list[dict] = []
        # (negocio, ficha, clave) -> huella y turno de la clave de idempotencia (la tabla `claves_reserva_web`)
        self.claves: dict[tuple, dict] = {}
        # Fuerza lo que responde `reclamar_clave_reserva_web` (por ejemplo `reintentar`), sin tocar la tabla.
        self.resultado_forzado_clave: str | None = None
        self.canales_extra: dict[uuid.UUID, list[str]] = {}  # canales verificados además del email del acceso
        self.pila_savepoints: list[tuple] = []
        # Fragmento de SQL -> SQLSTATE que la base levanta al correr una sentencia que lo contenga (deadlock, caída...).
        self.fallas: dict[str, str] = {}
        # Como `fallas`, pero falla una sola vez (un deadlock que el reintento supera).
        self.fallas_una_vez: dict[str, str] = {}
        self.plantillas_que_fallan: set[str] = set()  # encolar una de estas plantillas corta la conexión
        self.iniciar_espera()
        self.iniciar_enlaces()
        self.inicio_tx: tuple = self._estado()

    # -- datos de prueba ------------------------------------------------------------------------------------------

    def agregar_pareja(
        self, tenant, profesional, servicio, *, nombre_s="Corte", nombre_p="Ana", duracion=30, modo="auto", activo=True
    ) -> None:
        self.catalogo[(tenant, profesional, servicio)] = {
            "servicio": nombre_s,
            "profesional": nombre_p,
            "duracion": duracion,
            "modo": modo,
            "activo": activo,
        }
        # Agenda de los lunes de 9 a 18 (0 = domingo en la base).
        self.reglas.setdefault(profesional, []).append((1, time(9, 0), time(18, 0)))

    def agregar_turno(
        self, tenant, ficha_id, servicio, profesional, inicio, *, duracion=30, status="confirmed", vence=None
    ) -> dict:
        """Un turno ya guardado (de cualquier persona), sin pasar por la reserva: no deja avisos ni auditoría."""
        fila = {
            "id": uuid.uuid4(),
            "tenant_id": tenant,
            "end_customer_id": ficha_id,
            "service_id": servicio,
            "professional_id": profesional,
            "inicio": inicio,
            "fin": inicio + timedelta(minutes=duracion),
            "status": status,
            "pending_expires_at": vence,
            "created_at": self.ahora,
            "starts_at_propuesto": None,
            "ends_at_propuesto": None,
            "cambio_pendiente_expira_at": None,
            "codigo": "K7M4",
        }
        self.bookings.append(fila)
        return fila

    def ficha(self, ficha_id: uuid.UUID) -> dict | None:
        """La ficha con sus datos; las que creó el acceso por código nacen sin nombre, teléfono ni política."""
        if ficha_id not in self.fichas:
            for (tenant, email), existente in self.acceso.fichas.items():
                if existente == ficha_id:
                    self.fichas[ficha_id] = {
                        "tenant_id": tenant,
                        "email": email,
                        "name": None,
                        "phone": None,
                        "politica_version": None,
                        "politica_aceptada_at": None,
                        "deleted_at": None,
                    }
        return self.fichas.get(ficha_id)

    def crear_ficha_ajena(self, tenant, *, nombre, telefono, email=None) -> uuid.UUID:
        ficha_id = uuid.uuid4()
        self.fichas[ficha_id] = {
            "tenant_id": tenant,
            "email": email,
            "name": nombre,
            "phone": telefono,
            "politica_version": None,
            "politica_aceptada_at": None,
            "deleted_at": None,
        }
        return ficha_id

    # -- deshacer -------------------------------------------------------------------------------------------------

    def _estado(self) -> tuple:
        datos = (
            self.fichas,
            self.bookings,
            self.reservas_ip,
            self.outbox,
            self.claves,
            self.pedidos,
            self.avisos,
            self.enlaces,
            self.confirmaciones,
        )
        return copy.deepcopy(datos), len(self.acceso.auditoria)

    def _restaurar(self, instantanea: tuple) -> None:
        datos, auditoria = instantanea
        *previos, self.enlaces, self.confirmaciones = copy.deepcopy(datos)
        self.fichas, self.bookings, self.reservas_ip, self.outbox, self.claves, self.pedidos, self.avisos = previos
        del self.acceso.auditoria[auditoria:]

    def comenzar(self) -> None:
        self.inicio_tx = self._estado()

    def deshacer(self) -> None:
        self._restaurar(self.inicio_tx)

    def savepoint(self) -> None:
        self.pila_savepoints.append(self._estado())

    def volver_al_savepoint(self) -> None:
        # como Postgres: `rollback to` deja el savepoint vivo hasta que se lo libera
        self._restaurar(self.pila_savepoints[-1])

    def liberar_savepoint(self) -> None:
        self.pila_savepoints.pop()

    # -- sentencias -----------------------------------------------------------------------------------------------

    def _contexto(self) -> uuid.UUID | None:
        t = self.acceso.tenant_del_contexto
        return uuid.UUID(t) if t else None

    def _visible(self, tenant) -> bool:
        return tenant == self._contexto()

    def execute(self, consulta_sql: str, args: tuple) -> bool:
        """Locks y savepoints: no cambian datos. Devuelve si la sentencia era de las que maneja este doble."""
        if consulta_sql == alta.SQL_BLOQUEAR_BUZON:
            self.acceso.bloqueos.append("buzon:" + ":".join(str(a) for a in args))
            return True
        if consulta_sql == alta.SQL_BLOQUEAR_CLIENTE:
            self.acceso.bloqueos.append("cliente:" + ":".join(args))
            return True
        if consulta_sql == cambios.SQL_BLOQUEAR_MOVIMIENTOS_CLIENTE:
            self.acceso.bloqueos.append("movimientos_cliente:" + ":".join(args))
            return True
        if consulta_sql == cambios.SQL_CONTAR_MOVIMIENTO:
            self._falla(consulta_sql)
            tenant, booking_id = args
            b = self._turno(tenant, booking_id)
            if b is not None:
                b["movimientos_cliente"] = b.get("movimientos_cliente", 0) + 1
            return True
        if consulta_sql == SQL_BLOQUEAR_PROFESIONAL:
            self.acceso.bloqueos.append("profesional:" + ":".join(args))
            return True
        if consulta_sql.startswith("savepoint "):
            self.savepoint()
            return True
        if consulta_sql.startswith("rollback to savepoint "):
            self.volver_al_savepoint()
            return True
        if consulta_sql.startswith("release savepoint "):
            self.liberar_savepoint()
            return True
        if consulta_sql == cambios.SQL_ACORTAR_VENCIMIENTO:
            self._falla(consulta_sql)
            tenant, booking_id, limite = args
            for b in self.bookings:
                if b["tenant_id"] == tenant and b["id"] == booking_id and b["status"] == "pending":
                    b["pending_expires_at"] = min(b["pending_expires_at"], limite)
            return True
        return False

    @staticmethod
    def _error_de(falla) -> BaseException:
        """El error de una falla programada: una excepción ya armada, la conexión caída o un SQLSTATE."""
        if isinstance(falla, BaseException):
            return falla
        if falla == CONEXION_CAIDA:
            return asyncpg.InterfaceError("conexión caída")
        return ErrorDeBase(falla)

    def _falla(self, consulta_sql: str) -> None:
        for fragmento in list(self.fallas_una_vez):
            if fragmento in consulta_sql:
                raise self._error_de(self.fallas_una_vez.pop(fragmento))
        for fragmento, sqlstate in self.fallas.items():
            if fragmento in consulta_sql:
                raise self._error_de(sqlstate)

    def fetchrow(self, consulta_sql: str, args: tuple):
        self._falla(consulta_sql)
        if consulta_sql in (cambios.SQL_CARGAR_TURNO, cambios.SQL_CARGAR_TURNO_BLOQUEANDO):
            return self._cargar_turno(*args)
        if consulta_sql == cambios.SQL_CANCELAR:
            return self._cancelar(*args)
        if consulta_sql == cambios.SQL_PROPONER_CAMBIO:
            return self._proponer(*args)
        if consulta_sql == cambios.SQL_DESCARTAR_CAMBIO:
            return self._descartar(*args)
        if consulta_sql == alta.SQL_MOVER_TURNO:
            return self._mover(*args)
        if consulta_sql == SQL_TURNO_PARA_MOVER:
            return self._turno_para_mover(*args)
        if consulta_sql == sql.SQL_FICHA_DE_SESION:
            ficha = self.ficha(args[1])
            if ficha is None or not self._visible(args[0]) or ficha["tenant_id"] != args[0] or ficha["deleted_at"]:
                return None
            return {"name": ficha["name"], "phone": ficha["phone"], "politica_version": ficha["politica_version"]}
        if consulta_sql == sql.SQL_DATOS_RESERVA:
            return self._datos_reserva(*args)
        if consulta_sql == sql.SQL_LIMITES:
            if not self._visible(args[0]):
                return None
            s = self.settings.get(args[0], {})
            return {
                "activos": s.get("booking_max_active_per_customer"),
                "por_hora": s.get("booking_max_per_hour"),
                "aviso_minimo": s.get("booking_min_notice_minutes"),
            }
        if consulta_sql == sql.SQL_COMPLETAR_FICHA:
            return self._completar_ficha(*args)
        if consulta_sql == sql.SQL_ACEPTAR_POLITICA:
            return self._aceptar_politica(*args)
        if consulta_sql == sql.SQL_ESPERA_TOPE_IP:
            return self._espera_ip(*args)
        if consulta_sql == sql.SQL_REGISTRAR_RESERVA_IP:
            return self._registrar_ip(*args)
        if consulta_sql == alta.SQL_CONTAR_RESERVAS:
            return self._contar(*args)
        if consulta_sql == alta.SQL_CONTAR_RESERVAS_POR_BUZON:
            return self._contar_por_buzon(*args)
        if consulta_sql == alta.SQL_INSERTAR_TURNO:
            return self._insertar_turno(*args)
        if consulta_sql == alta.SQL_INSERTAR_TURNO_CON_ID:
            return self._insertar_turno(*args[:9], turno_id=args[9])
        if consulta_sql == sql.SQL_RECLAMAR_CLAVE:
            return self._reclamar_clave(*args)
        if consulta_sql == sql.SQL_TURNO_DE_CLAVE:
            return self._turno_de_clave(*args)
        if consulta_sql == avisos.SQL_FICHA_PARA_AVISO:
            return self._ficha_para_aviso(args[0])
        return self.fetchrow_enlace(consulta_sql, args)

    def fetch(self, consulta_sql: str, args: tuple):
        self._falla(consulta_sql)
        if consulta_sql == sql.SQL_MIS_TURNOS:
            return self._mis_turnos(*args)
        if consulta_sql == sql.SQL_MIS_CANCELADOS:
            return self._mis_cancelados(*args)
        if consulta_sql == alta.SQL_LIBERAR_VENCIDOS:
            return self._liberar_vencidos(*args)
        if consulta_sql == sql_datos.SQL_TURNOS_CON_EVENTO:
            tenant, ficha, ultimo, lote = args
            ids = sorted(
                b["id"]
                for b in self.bookings
                if b["tenant_id"] == tenant
                and b["end_customer_id"] == ficha
                and b["id"] > ultimo
                and (b.get("google_calendar_event_id") is not None or b["status"] == "confirmed")
            )
            return [{"id": i} for i in ids[:lote]]
        if consulta_sql == consulta.SQL_PROFESIONALES_DEL_SERVICIO:
            return self._del_servicio(*args)
        if consulta_sql == consulta.SQL_REGLAS:
            return [
                {"professional_id": p, "day_of_week": d, "start_time": a, "end_time": b}
                for p in args[0]
                for d, a, b in self.reglas.get(p, [])
            ]
        if consulta_sql == consulta.SQL_OCUPADOS:
            profesionales, desde, hasta, excluir = args
            return [
                {"professional_id": p, **ocupado}
                for p in profesionales
                for ocupado in self._ocupados(p, desde, hasta, excluir)
            ]
        if consulta_sql == asignacion.SQL_CARGA:
            return self._carga(*args)
        if consulta_sql == sql_negocio.SQL_PROFESIONALES_RESERVABLES:
            return self._reservables(*args)
        if consulta_sql == sql_negocio.SQL_NOMBRES_DE_PROFESIONALES:
            tenant, ids = args
            propios = self.catalogo.items() if self._visible(tenant) else ()
            nombres = {p: v["profesional"] for (t, p, _), v in propios if t == tenant}
            return [{"id": p, "name": nombres[p]} for p in ids if p in nombres]
        return self.fetch_espera(consulta_sql, args)

    def fetchval(self, consulta_sql: str, args: tuple):
        self._falla(consulta_sql)
        manejada, valor = self.fetchval_enlace(consulta_sql, args)
        if manejada:
            return valor
        if consulta_sql == cambios.SQL_PLAZO:
            return self.settings.get(args[0], {}).get("cancelacion_plazo_horas")
        if consulta_sql == cambios.SQL_ANTICIPACION:
            return self.settings.get(args[0], {}).get("booking_min_notice_minutes")
        if consulta_sql == cambios.SQL_MOVIMIENTOS_DEL_CLIENTE:
            tenant, ficha, ahora = args
            return sum(
                b.get("movimientos_cliente", 0)
                for b in self.bookings
                if b["tenant_id"] == tenant
                and b["end_customer_id"] == ficha
                and b["status"] in ("pending", "confirmed")
                and b["fin"] > ahora
            )
        if consulta_sql == cambios.SQL_HORAS_APROBACION:
            return self.settings.get(args[0], {}).get("booking_approval_timeout_hours")
        if "public.enqueue_notification" in consulta_sql:
            return self._encolar_cliente(*args)
        if "public.encolar_aviso_negocio" in consulta_sql:
            return self._encolar_negocio(*args)
        return NO_MANEJADA

    # -- implementación -------------------------------------------------------------------------------------------

    def _del_servicio(self, servicio, profesionales):
        return [
            {"profesional_id": profesional, "duration_minutes": p["duracion"]}
            for (tenant, profesional, s), p in self.catalogo.items()
            if s == servicio
            and profesional in profesionales
            and self._visible(tenant)
            and p["activo"]
            and p.get("profesional_activo", True)
        ]

    def _reservables(self, tenant, servicio, modos):
        return sorted(
            (
                {"profesional_id": profesional, **self._datos_reserva(t, profesional, s, modos)}
                for (t, profesional, s), p in self.catalogo.items()
                if t == tenant and s == servicio and self._datos_reserva(t, profesional, s, modos) is not None
            ),
            key=lambda f: str(f["profesional_id"]),
        )

    def _carga(self, tenant, profesionales, desde, hasta, zona):
        cuenta: dict[tuple, int] = {}
        for b in self.bookings:
            if (
                b["tenant_id"] == tenant
                and b["professional_id"] in profesionales
                and self._ocupa(b)
                and desde <= b["inicio"] < hasta
            ):
                clave = (b["professional_id"], b["inicio"].astimezone(ZoneInfo(zona)).date())
                cuenta[clave] = cuenta.get(clave, 0) + 1
        return [{"professional_id": p, "dia": d, "turnos": n} for (p, d), n in cuenta.items()]

    def _datos_reserva(self, tenant, profesional, servicio, modos):
        p = self.catalogo.get((tenant, profesional, servicio))
        if p is None or not self._visible(tenant) or not p["activo"] or p["modo"] not in modos:
            return None
        return {
            "servicio": p["servicio"],
            "profesional": p["profesional"],
            "duration_minutes": p["duracion"],
            "modo": p["modo"],
        }

    def _completar_ficha(self, tenant, ficha_id, nombre, telefono):
        ficha = self.ficha(ficha_id)
        if ficha is None or ficha["tenant_id"] != tenant or not self._visible(tenant):
            return None
        ficha["name"] = (ficha["name"] or "").strip() or nombre
        ficha["phone"] = (ficha["phone"] or "").strip() or telefono
        return {"id": ficha_id}

    def _aceptar_politica(self, tenant, ficha_id, version):
        ficha = self.ficha(ficha_id)
        if ficha is None or ficha["tenant_id"] != tenant or not self._visible(tenant):
            return None
        ficha["politica_version"] = version
        ficha["politica_aceptada_at"] = self.ahora
        return {"id": ficha_id}

    def _espera_ip(self, tenant, ip_hash, limite):
        self.acceso.orden.append("conteo")
        recientes = sorted(
            (
                r
                for r in self.reservas_ip
                if self._visible(r["tenant_id"])
                and r["tenant_id"] == tenant
                and r["ip_hash"] == ip_hash
                and r["edad_seg"] < VENTANA_SEG
            ),
            key=lambda r: r["edad_seg"],
        )
        if len(recientes) < limite:
            return None
        return {"espera_seg": max(1, math.ceil(VENTANA_SEG - recientes[limite - 1]["edad_seg"]))}

    def _registrar_ip(self, tenant, ip_hash):
        if not self._visible(tenant):
            raise PermissionError("la RLS rechaza el alta de otro negocio")
        self.reservas_ip.append({"id": uuid.uuid4(), "tenant_id": tenant, "ip_hash": ip_hash, "edad_seg": 0})
        return {"id": self.reservas_ip[-1]["id"]}

    def _contar(self, tenant, ficha_id, ahora, desde_hora):
        propios = [b for b in self.bookings if b["tenant_id"] == tenant and b["end_customer_id"] == ficha_id]
        activos = sum(1 for b in propios if b["status"] in ("pending", "confirmed") and b["inicio"] > ahora)
        ultima_hora = sum(1 for b in propios if b["created_at"] > desde_hora)
        return (activos, ultima_hora)

    def _fichas_del_buzon(self, tenant, ficha_id) -> set:
        """La ficha y las del negocio con el mismo buzón de fondo (`acceso.email_alias`)."""
        emails = {ficha: email for (t, email), ficha in self.acceso.fichas.items() if t == tenant}
        propio = emails.get(ficha_id)
        if propio is None:
            return {ficha_id}
        alias = email_alias(propio)
        return {ficha for ficha, email in emails.items() if email_alias(email) == alias} | {ficha_id}

    def _contar_por_buzon(self, tenant, ficha_id, ahora, desde_hora):
        fichas = self._fichas_del_buzon(tenant, ficha_id)
        propios = [b for b in self.bookings if b["tenant_id"] == tenant and b["end_customer_id"] in fichas]
        activos = sum(1 for b in propios if b["status"] in ("pending", "confirmed") and b["inicio"] > ahora)
        return (activos, sum(1 for b in propios if b["created_at"] > desde_hora))

    def _ocupa(self, b: dict) -> bool:
        vencido = b["status"] == "pending" and b["pending_expires_at"] <= self.ahora
        return b["status"] != "cancelled" and not vencido

    def _reclamar_clave(self, ficha_id, clave, huella, turno_id):
        """Lo que decide `reclamar_clave_reserva_web` (sin la retención de 24 horas, que prueba pgTAP)."""
        tenant = self._contexto()
        if tenant is None:
            raise ErrorDeBase("42501")

        def fila(resultado, turno=None):
            return {"resultado": resultado, "turno_id": turno}

        if self.resultado_forzado_clave is not None:
            return fila(self.resultado_forzado_clave)
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", clave or ""):
            return fila("clave_invalida")
        if not re.fullmatch(r"[0-9a-f]{64}", huella or ""):
            return fila("huella_invalida")
        if ficha_id is None or turno_id is None:
            return fila("pedido_invalido")
        ficha = self.ficha(ficha_id)
        if ficha is None or ficha["tenant_id"] != tenant:
            return fila("ficha_inexistente")
        existente = self.claves.get((tenant, ficha_id, clave))
        if existente is None:
            self.claves[(tenant, ficha_id, clave)] = {"huella": huella, "turno_id": turno_id}
            return fila("nueva", turno_id)
        if existente["huella"] == huella:
            return fila("repetida", existente["turno_id"])
        return fila("conflicto")

    def _turno_de_clave(self, tenant, turno_id, ficha_id):
        b = self._turno(tenant, turno_id)
        if b is None or b["end_customer_id"] != ficha_id:
            return None
        pareja = self.catalogo[(tenant, b["professional_id"], b["service_id"])]
        return {
            "estado": b["status"],
            "servicio": pareja["servicio"],
            "profesional": pareja["profesional"],
            "inicio": b["inicio"],
            "fin": b["fin"],
            "vence_en": b["pending_expires_at"],
        }

    def _insertar_turno(self, tenant, ficha_id, servicio, profesional, inicio, fin, estado, vence, pack, turno_id=None):
        if not self._visible(tenant):
            raise PermissionError("la RLS rechaza el alta de otro negocio")
        for b in self.bookings:
            # El exclusion constraint cuenta todo turno no cancelado, aunque sea un pendiente ya vencido.
            if (
                b["professional_id"] == profesional
                and b["status"] != "cancelled"
                and b["inicio"] < fin
                and inicio < b["fin"]
            ):
                raise ErrorDeBase("23P01")
        fila = {
            "id": turno_id or uuid.uuid4(),
            "tenant_id": tenant,
            "end_customer_id": ficha_id,
            "service_id": servicio,
            "professional_id": profesional,
            "inicio": inicio,
            "fin": fin,
            "status": estado,
            "pending_expires_at": vence,
            "created_at": self.ahora,
            "starts_at_propuesto": None,
            "ends_at_propuesto": None,
            "cambio_pendiente_expira_at": None,
            "codigo": "K7M4",
        }
        self.bookings.append(fila)
        return {"id": fila["id"], "status": estado, "pending_expires_at": vence}

    def _liberar_vencidos(self, profesional, inicio, fin):
        filas = []
        for b in self.bookings:
            if (
                b["professional_id"] == profesional
                and b["status"] == "pending"
                and b["pending_expires_at"] <= self.ahora
                and b["inicio"] < fin
                and inicio < b["fin"]
            ):
                b["status"] = "cancelled"
                filas.append(
                    {
                        "tenant_id": b["tenant_id"],
                        "booking_id": b["id"],
                        "channel": None,
                        "channel_user_id": None,
                        "notify": False,
                        "end_customer_id": b["end_customer_id"],
                        "starts_at": b["inicio"],
                        "service_name": "Corte",
                    }
                )
        return filas

    def _ocupados(self, profesional, desde, hasta, excluir):
        ocupados = [
            {"inicio": b["inicio"], "fin": b["fin"]}
            for b in self.bookings
            if b["professional_id"] == profesional
            and b["id"] != excluir
            and self._ocupa(b)
            and b["inicio"] < hasta
            and desde < b["fin"]
        ]
        ocupados += [
            {"inicio": desde_b, "fin": hasta_b}
            for dueno, desde_b, hasta_b in self.bloqueos
            if dueno in (None, profesional) and desde_b < hasta and desde < hasta_b
        ]
        ocupados += [
            {"inicio": b["starts_at_propuesto"], "fin": b["ends_at_propuesto"]}
            for b in self.bookings
            if b["professional_id"] == profesional
            and b["id"] != excluir
            and self._propuesta_vigente(b)
            and b["starts_at_propuesto"] < hasta
            and desde < b["ends_at_propuesto"]
        ]
        return ocupados

    def _propuesta_vigente(self, b: dict) -> bool:
        return (
            b["status"] == "confirmed"
            and b.get("starts_at_propuesto") is not None
            and b["cambio_pendiente_expira_at"] > self.ahora
        )

    def _turno(self, tenant, booking_id) -> dict | None:
        if not self._visible(tenant):
            return None
        for b in self.bookings:
            if b["id"] == booking_id and b["tenant_id"] == tenant:
                return b
        return None

    def _cargar_turno(self, tenant, booking_id, ficha_id):
        b = self._turno(tenant, booking_id)
        if b is None or (ficha_id is not None and b["end_customer_id"] != ficha_id):
            return None
        pareja = self.catalogo.get((tenant, b["professional_id"], b["service_id"]))
        return {
            **b,
            "movimientos_cliente": b.get("movimientos_cliente", 0),
            "modo": "approval" if pareja is None else pareja["modo"],
        }

    def _turno_para_mover(self, tenant, booking_id, ficha_id, ahora):
        b = self._turno(tenant, booking_id)
        if b is None or b["end_customer_id"] != ficha_id:
            return None
        return {
            "status": b["status"],
            "service_id": b["service_id"],
            "professional_id": b["professional_id"],
            "inicio": b["inicio"],
            "fin": b["fin"],
            "pending_expires_at": b["pending_expires_at"],
            "movimientos_cliente": b.get("movimientos_cliente", 0),
            "cambio_pendiente": b.get("starts_at_propuesto") is not None and b["cambio_pendiente_expira_at"] > ahora,
        }

    def _cancelar(self, tenant, booking_id):
        b = self._turno(tenant, booking_id)
        if b is None or b["status"] not in ("pending", "confirmed"):
            return None
        b["status"] = "cancelled"
        self.revocar_enlaces(booking_id)
        return {"id": booking_id}

    def _choca(self, propio: dict, inicio, fin) -> bool:
        """El exclusion constraint: otro turno no cancelado, o la propuesta vigente de otro, ocupa ese rango."""
        for b in self.bookings:
            if b["id"] == propio["id"] or b["professional_id"] != propio["professional_id"]:
                continue
            if b["status"] != "cancelled" and b["inicio"] < fin and inicio < b["fin"]:
                return True
            if self._propuesta_vigente(b) and b["starts_at_propuesto"] < fin and inicio < b["ends_at_propuesto"]:
                return True
        return False

    def _proponer(self, tenant, booking_id, inicio, fin, vence):
        b = self._turno(tenant, booking_id)
        if b is None or b["status"] != "confirmed" or b["starts_at_propuesto"] is not None:
            return None
        if self._choca(b, inicio, fin):
            raise ErrorDeBase("23P01")
        b["starts_at_propuesto"], b["ends_at_propuesto"], b["cambio_pendiente_expira_at"] = inicio, fin, vence
        return {"id": booking_id}

    def _descartar(self, tenant, booking_id):
        b = self._turno(tenant, booking_id)
        if b is None or b["status"] != "confirmed" or b["starts_at_propuesto"] is None:
            return None
        b["starts_at_propuesto"] = b["ends_at_propuesto"] = b["cambio_pendiente_expira_at"] = None
        return {"id": booking_id}

    def _mover(self, tenant, booking_id, inicio, fin):
        b = self._turno(tenant, booking_id)
        if b is None:
            return None
        if self._choca(b, inicio, fin):
            raise ErrorDeBase("23P01")
        self.al_mover(booking_id, b["inicio"], inicio)
        b["inicio"], b["fin"] = inicio, fin
        return {"id": booking_id}

    def _ficha_para_aviso(self, ficha_id):
        ficha = self.ficha(ficha_id)
        if ficha is None or not self._visible(ficha["tenant_id"]):
            return None
        canales = ["email"] * sum(1 for c in self.acceso.canales.values() if c["ficha"] == ficha_id)
        canales += self.canales_extra.get(ficha_id, [])
        telegrams = canales.count("telegram")
        orden = {"telegram": 0, "whatsapp": 1}
        return {
            "anonimizada": ficha["deleted_at"] is not None,
            "verificados": len(canales),
            "telegrams": telegrams,
            "canal_origen": min(canales, key=lambda c: orden.get(c, 2)) if canales else None,
            "identificador_telegram": "chat-de-prueba" if telegrams else None,
        }

    def _encolar_cliente(self, ficha_id, canal, plantilla, params, demora, origen="web"):
        fila = {
            "id": uuid.uuid4(),
            "destino": "cliente",
            "tenant_id": self._contexto(),
            "end_customer_id": ficha_id,
            "channel": canal,
            "template": plantilla,
            "params": json.loads(params),
            "demora": demora,
            "origen": origen,
        }
        self.outbox.append(fila)
        return fila["id"]

    def _encolar_negocio(self, plantilla, params, demora):
        if plantilla in self.plantillas_que_fallan:
            raise asyncpg.InterfaceError("conexión caída")
        fila = {
            "id": uuid.uuid4(),
            "destino": "negocio",
            "tenant_id": self._contexto(),
            "end_customer_id": None,
            "channel": None,
            "template": plantilla,
            "params": json.loads(params),
            "demora": demora,
        }
        self.outbox.append(fila)
        return fila["id"]

    def _mis_cancelados(self, tenant, ficha_id, tope, ahora, dias):
        if not self._visible(tenant):
            return []
        desde = ahora - timedelta(days=dias)
        filas = sorted(
            (
                b
                for b in self.bookings
                if b["tenant_id"] == tenant
                and b["end_customer_id"] == ficha_id
                and b["status"] == "cancelled"
                and b["fin"] > desde
            ),
            key=lambda b: b["inicio"],
            reverse=True,
        )
        resultado = []
        for b in filas[:tope]:
            pareja = self.catalogo[(tenant, b["professional_id"], b["service_id"])]
            resultado.append(
                {
                    "id": b["id"],
                    "servicio": pareja["servicio"],
                    "profesional": pareja["profesional"],
                    "inicio": b["inicio"],
                    "fin": b["fin"],
                    "desenlace": b.get("cierre") or "cancelado",
                    "motivo": b.get("motivo_rechazo") if b.get("cierre") == "rechazado" else None,
                }
            )
        return resultado

    def _mis_turnos(self, tenant, ficha_id, tope, ahora, dias):
        if not self._visible(tenant):
            return []
        filas = sorted(
            (
                b
                for b in self.bookings
                if b["tenant_id"] == tenant
                and b["end_customer_id"] == ficha_id
                and b["status"] in ("pending", "confirmed")
                and b["fin"] > self.ahora
            ),
            key=lambda b: (b["inicio"], str(b["id"])),
        )
        resultado = []
        for b in filas[:tope]:
            pareja = self.catalogo[(tenant, b["professional_id"], b["service_id"])]
            vigente = b["starts_at_propuesto"] is not None and b["cambio_pendiente_expira_at"] > ahora
            resuelto = b.get("cambio_resuelto_at")
            visible = resuelto is not None and resuelto > ahora - timedelta(days=dias)
            resultado.append(
                {
                    "resultado_cambio": b.get("cambio_resultado") if visible else None,
                    "id": b["id"],
                    "codigo": b["codigo"],
                    "servicio": pareja["servicio"],
                    "profesional": pareja["profesional"],
                    "profesional_atiende": True,  # quién atendía antes se prueba contra Postgres
                    "atendia_antes": None,
                    "inicio": b["inicio"],
                    "fin": b["fin"],
                    "estado": b["status"],
                    "inicio_propuesto": b["starts_at_propuesto"] if vigente else None,
                    "fin_propuesto": b["ends_at_propuesto"] if vigente else None,
                    "cambio_vence_en": b["cambio_pendiente_expira_at"] if vigente else None,
                }
            )
        return resultado
