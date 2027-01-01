"""Soporte de los tests de mensajes: conexión falsa que habla su SQL, sobre la de agenda. Datos ficticios."""

import uuid
from datetime import datetime, timedelta

from turnos_negocio import ZONA_HORARIA

from dashboard_backend import hoy
from dashboard_backend import idempotencia as idem
from dashboard_backend import mensajes as m
from dashboard_backend.tests.soporte_agenda import ConnAgenda, hora

# Un día cercano: dentro de la anticipación máxima, y siempre en el futuro.
DIA = datetime.now(ZONA_HORARIA).date() + timedelta(days=10)


class ConnMensajes(ConnAgenda):
    def __init__(self):
        super().__init__()
        self.negocio = {"name": "Estética Inventada", "slug": "estetica-inventada"}
        self.fichas: dict[uuid.UUID, dict] = {}
        self.turnos_por_id: dict[uuid.UUID, dict] = {}
        self.avisos: list[dict] = []
        self.enlaces: list[tuple] = []
        self.envios: list[dict] = []
        self.claves: dict[str, dict] = {}

    # --- armado de datos ----------------------------------------------------------------------------------------

    def atiende(self, nombre="Ana", *franjas):
        """Un profesional que atiende el día `DIA` (de 9 a 18 si no se dice otra cosa)."""
        return self.profesional(nombre, *(franjas or ((9, 18),)), dia_semana=(DIA.weekday() + 1) % 7)

    def ficha(self, nombre="Juana Pérez", telefono="+5491155500101", borrada=False):
        identificador = uuid.uuid4()
        self.fichas[identificador] = {
            "id": identificador,
            "name": nombre,
            "phone": telefono,
            "deleted_at": hora(0) if borrada else None,
        }
        return identificador

    def turno_de(self, ficha, *, estado="confirmed", inicio=None):
        identificador = uuid.uuid4()
        self.turnos_por_id[identificador] = {
            "end_customer_id": ficha,
            "status": estado,
            "inicio": inicio or hora(15, dia=DIA),
            "service_name": "Corte",
            "professional_name": "Ana",
            "profesional_atiende": True,
            "cambio_pendiente_expira_at": None,
        }
        return identificador

    def espera(self, ficha=None, **datos):
        """Un pedido en lista de espera con su ficha."""
        ficha = ficha or self.ficha()
        self.pedido(ficha=ficha, **datos)
        self.pedidos[-1]["dia"] = DIA
        return ficha

    # --- conexión ------------------------------------------------------------------------------------------------

    async def fetch(self, sql, *args):
        if sql == m.SQL_BLOQUEAR_FICHAS:
            self.ejecutado.append((sql, args))
            return [self.fichas[i] for i in sorted(args[1]) if i in self.fichas and args[0] == self.tenant]
        if sql == m.SQL_SERVICIOS_DE_PEDIDOS:
            self.ejecutado.append((sql, args))
            return [{"id": i, "service_name": "Corte"} for i in args[1]]
        if sql == hoy.SQL_PERSONAS_DEL_HUECO:
            self.ejecutado.append((sql, args))
            return [
                {"end_customer_id": i, "customer_name": self.fichas[i]["name"], "enviado_at": self._avisado(i)}
                for i in args[1]
                if i in self.fichas and args[0] == self.tenant
            ]
        return await super().fetch(sql, *args)

    def _avisado(self, ficha):
        avisos = {a["id"] for a in self.avisos}
        fechas = [e["confirmado_at"] for e in self.envios if e["args"][1] == ficha and e["args"][4] in avisos]
        return max(fechas, default=None)

    async def fetchrow(self, sql, *args):
        propio = bool(args) and args[0] == self.tenant
        if sql == idem.SQL_RECLAMAR:
            clave = args[2]
            if clave in self.claves:
                return None
            self.claves[clave] = {"operacion": args[3], "huella": args[4], "estado_http": None, "respuesta": None}
            return {"clave": clave}
        if sql == idem.SQL_LEER:
            return {**self.claves[args[2]], "segundos": 0.0}
        if sql == m.SQL_NEGOCIO:
            self.ejecutado.append((sql, args))
            return self.negocio if propio else None
        if sql == m.SQL_TURNO:
            self.ejecutado.append((sql, args))
            return self.turnos_por_id.get(args[1]) if propio else None
        if sql == m.SQL_BLOQUEAR_FICHA:
            self.ejecutado.append((sql, args))
            return self.fichas.get(args[1]) if propio else None
        if sql == m.SQL_FICHA_DEL_AVISO:
            self.ejecutado.append((sql, args))
            aviso = next((a for a in self.avisos if propio and a["id"] == args[1]), None)
            return None if aviso is None else {"end_customer_id": aviso["ficha"]}
        if sql == m.SQL_INSERTAR_AVISO:
            self.ejecutado.append((sql, args))
            pedido = next(p for p in self.pedidos if p["id"] == args[1])
            aviso = {
                "id": uuid.uuid4(),
                "pedido": args[1],
                "ficha": pedido["end_customer_id"],
                "professional_id": args[2],
                "inicio": args[3],
                "fin": args[4],
                "token_hash": args[5],
            }
            self.avisos.append(aviso)
            return {"id": aviso["id"]}
        if sql == m.SQL_REGISTRAR_ENVIO:
            self.ejecutado.append((sql, args))
            envio = {"id": uuid.uuid4(), "confirmado_at": hora(12), "args": args}
            self.envios.append(envio)
            return envio
        return await super().fetchrow(sql, *args)

    async def execute(self, sql, *args):
        if sql == idem.SQL_GUARDAR:
            self.claves[args[2]].update(estado_http=args[3], respuesta=args[4])
        await super().execute(sql, *args)

    async def fetchval(self, sql, *args):
        if "insert into public.enlaces_turno" in sql:
            self.ejecutado.append((sql, args))
            self.enlaces.append(args)
            return uuid.uuid4()
        return await super().fetchval(sql, *args)
