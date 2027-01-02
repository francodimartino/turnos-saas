"""El enlace privado de un turno en el doble en memoria: lo que devuelve la base para cada sentencia de
`turnos_dominio.enlace_turno` y de `consultas_enlace`, con la RLS del negocio de la transacción. Los disparadores,
grants y locks reales se prueban en la integración, contra Postgres."""

import uuid

from turnos_dominio import enlace_turno as dominio
from turnos_dominio.lista_espera import generar_clave_de_enlace, huella_de_clave_de_enlace

from web_backend import consultas_enlace as sql


class EnlaceEnMemoria:
    """Se mezcla en `EstadoReservas`: usa su contexto de negocio, sus turnos y su catálogo."""

    def iniciar_enlaces(self) -> None:
        self.enlaces: list[dict] = []
        self.confirmaciones: set[uuid.UUID] = set()

    def agregar_enlace(self, turno: dict, *, vence=None) -> str:
        token = generar_clave_de_enlace()
        self.enlaces.append(
            {
                "tenant_id": turno["tenant_id"],
                "booking_id": turno["id"],
                "token_hash": huella_de_clave_de_enlace(token),
                "vence_at": vence or turno["inicio"],
                "revocado_at": None,
            }
        )
        return token

    def revocar_enlaces(self, booking_id) -> None:
        """Lo que hace el disparador al cancelar."""
        for e in self.enlaces:
            if e["booking_id"] == booking_id:
                e["revocado_at"] = self.ahora

    def al_mover(self, booking_id, antes, despues) -> None:
        """Lo que hace el disparador al mover: se borra la confirmación y el enlace sigue al turno."""
        self.confirmaciones.discard(booking_id)
        for e in self.enlaces:
            if e["booking_id"] == booking_id:
                e["vence_at"] = despues if e["vence_at"] == antes else min(e["vence_at"], despues)

    def fetchrow_enlace(self, consulta_sql: str, args: tuple):
        if consulta_sql == dominio.SQL_ENLACE_VIGENTE:
            return self._enlace_vigente(*args)
        if consulta_sql == sql.SQL_TURNO_DEL_ENLACE:
            return self._turno_del_enlace(*args)
        if consulta_sql == sql.SQL_CONFIRMAR:
            return self._confirmar(*args)
        return self.fetchrow_espera(consulta_sql, args)

    def fetchval_enlace(self, consulta_sql: str, args: tuple):
        """`(True, valor)` si la sentencia es de las del enlace."""
        if consulta_sql == sql.SQL_CONTACTO:
            return True, self.settings.get(args[0], {}).get("local_contacto")
        if consulta_sql == sql.SQL_CODIGO:
            turno = self._turno(*args)
            return True, None if turno is None else turno["codigo"]
        return False, None

    def _enlace_vigente(self, tenant, huella, ahora):
        for e in self.enlaces:
            if e["token_hash"] != huella or e["tenant_id"] != tenant or not self._visible(tenant):
                continue
            b = self._turno(tenant, e["booking_id"])
            ficha = self.ficha(b["end_customer_id"])
            vigente = e["revocado_at"] is None and e["vence_at"] > ahora and b["inicio"] > ahora
            if vigente and b["status"] in ("pending", "confirmed") and ficha["deleted_at"] is None:
                return {"booking_id": b["id"], "end_customer_id": b["end_customer_id"]}
        return None

    def _turno_del_enlace(self, tenant, booking_id, ahora):
        b = self._turno(tenant, booking_id)
        if b is None:
            return None
        pareja = self.catalogo[(tenant, b["professional_id"], b["service_id"])]
        propuesta = b["starts_at_propuesto"] is not None and b["cambio_pendiente_expira_at"] > ahora
        return {
            "codigo": b["codigo"],
            "status": b["status"],
            "pending_expires_at": b["pending_expires_at"],
            "inicio": b["inicio"],
            "fin": b["fin"],
            "servicio": pareja["servicio"],
            "profesional": pareja["profesional"],
            "profesional_atiende": True,  # quién atendía antes se prueba contra Postgres
            "atendia_antes": None,
            "confirmado": booking_id in self.confirmaciones,
            "inicio_propuesto": b["starts_at_propuesto"] if propuesta else None,
            "fin_propuesto": b["ends_at_propuesto"] if propuesta else None,
            "cambio_vence_en": b["cambio_pendiente_expira_at"] if propuesta else None,
        }

    def _confirmar(self, tenant, booking_id):
        b = self._turno(tenant, booking_id)
        if b["status"] not in ("pending", "confirmed") or b["inicio"] <= self.ahora:
            from web_backend.tests.soporte_reservas import ErrorDeBase

            raise ErrorDeBase("23514")
        if booking_id in self.confirmaciones:
            return None
        self.confirmaciones.add(booking_id)
        return {"booking_id": booking_id}
