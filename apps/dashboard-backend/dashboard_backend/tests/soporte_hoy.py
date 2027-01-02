"""Soporte de los tests de la pantalla Hoy: conexión falsa que habla su SQL, sobre la de la agenda. Datos ficticios."""

import uuid

from turnos_dominio.visitas import SQL_TURNOS_DE_CLIENTES

from dashboard_backend import hoy as h
from dashboard_backend.tests.soporte_agenda import ConnAgenda
from dashboard_backend.turnos_sin_resolver import SQL_SIN_RESOLVER


class ConnHoy(ConnAgenda):
    def __init__(self):
        super().__init__()
        self.turnos_de_hoy: list[dict] = []
        self.por_aprobar = {"turnos_nuevos": 0, "cambios": 0, "vence_at": None}
        # ficha -> último envío del aviso del hueco
        self.avisados: dict[uuid.UUID, object] = {}
        self.nombres: dict[uuid.UUID, str] = {}
        self.clientes: list[dict] = []
        self.historial: list[dict] = []
        self.sin_resolver: list[dict] = []  # turnos de quien ya no atiende, una fila por persona

    # --- armado de datos ----------------------------------------------------------------------------------------

    def turno(
        self,
        profesional,
        inicio,
        fin,
        *,
        estado="confirmed",
        nombre="Persona inventada",
        recordatorios=0,
        ultimo_recordatorio=None,
        confirmo=False,
        atiende=True,
    ):
        super().turno(profesional, inicio, fin)
        fila = {
            "id": uuid.uuid4(),
            "end_customer_id": uuid.uuid4(),
            "professional_id": profesional,
            "status": estado,
            "inicio": inicio,
            "fin": fin,
            "propuesto_inicio": None,
            "propuesto_fin": None,
            "customer_name": nombre,
            "service_name": "Corte",
            "professional_name": "Profesional de prueba",
            "profesional_atiende": atiende,
            "recordatorios": recordatorios,
            "ultimo_recordatorio_at": ultimo_recordatorio,
            "cliente_confirmo": confirmo,
        }
        self.turnos_de_hoy.append(fila)
        return fila

    def en_espera(self, nombre="Persona en espera", **pedido):
        ficha = uuid.uuid4()
        self.nombres[ficha] = nombre
        self.pedido(ficha=ficha, **pedido)
        return ficha

    def cliente(self, nombre, *visitas, enviado_at=None):
        """Un cliente con un turno completado en cada uno de esos instantes."""
        ficha = uuid.uuid4()
        self.clientes.append({"id": ficha, "name": nombre, "enviado_at": enviado_at})
        for inicio in visitas:
            self.historial.append(
                {
                    "end_customer_id": ficha,
                    "inicio": inicio,
                    "fin": inicio,
                    "status": "completed",
                    "pending_expires_at": None,
                }
            )
        return ficha

    # --- conexión ------------------------------------------------------------------------------------------------

    async def fetch(self, sql, *args):
        if sql == SQL_SIN_RESOLVER:
            self.ejecutado.append((sql, args))
            return self.sin_resolver if args[0] == self.tenant else []
        if sql == h.SQL_TURNOS_DE_HOY:
            self.ejecutado.append((sql, args))
            return sorted(self.turnos_de_hoy, key=lambda f: f["inicio"]) if args[0] == self.tenant else []
        if sql == h.SQL_PERSONAS_DEL_HUECO:
            self.ejecutado.append((sql, args))
            return [
                {"end_customer_id": f, "customer_name": self.nombres[f], "enviado_at": self.avisados.get(f)}
                for f in args[1]
                if args[0] == self.tenant
            ]
        if sql == h.SQL_CANDIDATOS_A_RECUPERAR:
            self.ejecutado.append((sql, args))
            return self.clientes if args[0] == self.tenant else []
        if sql == SQL_TURNOS_DE_CLIENTES:
            self.ejecutado.append((sql, args))
            return [f for f in self.historial if f["end_customer_id"] in args[1]]
        return await super().fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == h.SQL_POR_APROBAR:
            self.ejecutado.append((sql, args))
            return self.por_aprobar
        return await super().fetchrow(sql, *args)
