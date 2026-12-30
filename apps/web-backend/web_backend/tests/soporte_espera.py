"""La lista de espera y los avisos de hueco del doble en memoria: lo mismo que devuelve la base para cada sentencia de
`consultas_espera`, con la RLS del negocio de la transacción. Los triggers, grants y locks se prueban en la
integración, contra Postgres."""

import uuid
from datetime import timedelta

from turnos_dominio.lista_espera import generar_clave_de_enlace, huella_de_clave_de_enlace

from web_backend import consultas_datos as sql_datos
from web_backend import consultas_espera as sql
from web_backend.tests.soporte_acceso import NO_MANEJADA


class EsperaEnMemoria:
    """Se mezcla en `EstadoReservas`: usa su contexto de negocio, sus fichas y su catálogo."""

    def iniciar_espera(self) -> None:
        self.pedidos: list[dict] = []
        self.avisos: list[dict] = []

    # -- datos de prueba ------------------------------------------------------------------------------------------

    def agregar_pedido(self, tenant, ficha_id, servicio, *, profesional=None, dia, franja="cualquiera") -> dict:
        fila = {
            "id": uuid.uuid4(),
            "tenant_id": tenant,
            "end_customer_id": ficha_id,
            "service_id": servicio,
            "professional_id": profesional,
            "dia": dia,
            "franja": franja,
            "estado": "activo",
        }
        self.pedidos.append(fila)
        return fila

    def agregar_aviso(self, pedido, profesional, inicio, *, vence=None) -> tuple[dict, str]:
        token = generar_clave_de_enlace()
        fila = {
            "id": uuid.uuid4(),
            "tenant_id": pedido["tenant_id"],
            "lista_espera_id": pedido["id"],
            "professional_id": profesional,
            "inicio": inicio,
            "fin": inicio + timedelta(minutes=30),
            "token_hash": huella_de_clave_de_enlace(token),
            "vence_at": vence or inicio,
            "revocado_at": None,
            "usado_at": None,
        }
        self.avisos.append(fila)
        return fila, token

    # -- sentencias -----------------------------------------------------------------------------------------------

    def _mio(self, filas, tenant, id_):
        return next((f for f in filas if f["id"] == id_ and f["tenant_id"] == tenant and self._visible(tenant)), None)

    def _salida_pedido(self, p: dict) -> dict:
        nombres_s = {s: v["servicio"] for (_, _, s), v in self.catalogo.items()}
        nombres_p = {pr: v["profesional"] for (_, pr, _), v in self.catalogo.items()}
        return {
            "id": p["id"],
            "servicio_id": p["service_id"],
            "servicio": nombres_s[p["service_id"]],
            "profesional_id": p["professional_id"],
            "profesional": nombres_p.get(p["professional_id"]),
            "dia": p["dia"],
            "franja": p["franja"],
            "estado": p["estado"],
        }

    def _pedidos_de(self, tenant, ficha):
        return [
            p
            for p in self.pedidos
            if p["tenant_id"] == tenant and p["end_customer_id"] == ficha and self._visible(tenant)
        ]

    def _aviso_salida(self, a: dict) -> dict:
        p = next(p for p in self.pedidos if p["id"] == a["lista_espera_id"])
        return {
            "id": a["id"],
            "lista_espera_id": p["id"],
            "professional_id": a["professional_id"],
            "inicio": a["inicio"],
            "usado": a["usado_at"] is not None,
            "vigente": a["revocado_at"] is None and a["vence_at"] > self.ahora,
            "estado": p["estado"],
            "end_customer_id": p["end_customer_id"],
            "service_id": p["service_id"],
            "profesional_pedido": p["professional_id"],
        }

    def fetchrow_espera(self, consulta: str, args: tuple):
        if consulta == sql.SQL_PEDIDO_REPETIDO:
            tenant, ficha, servicio, profesional, dia, franja = args
            return next(
                (
                    {"id": p["id"]}
                    for p in self._pedidos_de(tenant, ficha)
                    if (p["service_id"], p["professional_id"], p["dia"], p["franja"], p["estado"])
                    == (servicio, profesional, dia, franja, "activo")
                ),
                None,
            )
        if consulta == sql.SQL_CONTAR_ACTIVOS:
            tenant, ficha, hoy = args
            fichas = self._fichas_del_buzon(tenant, ficha)
            return (
                sum(
                    1
                    for f in fichas
                    for p in self._pedidos_de(tenant, f)
                    if p["estado"] == "activo" and p["dia"] >= hoy
                ),
            )
        if consulta == sql.SQL_INSERTAR_PEDIDO:
            tenant, ficha, servicio, profesional, dia, franja = args
            if not self._visible(tenant):
                raise PermissionError("la RLS rechaza el alta de otro negocio")
            fila = self.agregar_pedido(tenant, ficha, servicio, profesional=profesional, dia=dia, franja=franja)
            return {"id": fila["id"]}
        if consulta == sql.SQL_PEDIDO:
            tenant, ficha, pedido_id = args
            p = self._mio(self.pedidos, tenant, pedido_id)
            return None if p is None or p["end_customer_id"] != ficha else self._salida_pedido(p)
        if consulta == sql.SQL_CANCELAR_PEDIDO:
            tenant, pedido_id, ficha = args
            p = self._mio(self.pedidos, tenant, pedido_id)
            if p is None or p["end_customer_id"] != ficha or p["estado"] != "activo":
                return None
            p["estado"] = "cancelado"
            return {"id": p["id"]}
        if consulta == sql.SQL_AVISO_POR_TOKEN:
            tenant, token_hash = args
            a = next((a for a in self.avisos if a["token_hash"] == token_hash), None)
            return None if a is None or a["tenant_id"] != tenant or not self._visible(tenant) else self._aviso_salida(a)
        if consulta == sql.SQL_BLOQUEAR_FICHA:
            tenant, ficha = args
            datos = self.ficha(ficha)
            if datos is None or datos["tenant_id"] != tenant or datos["deleted_at"]:
                return None
            return {"id": ficha}
        if consulta == sql.SQL_BLOQUEAR_AVISO:
            a = self._mio(self.avisos, *args)
            return None if a is None else {"id": a["id"]}
        if consulta == sql.SQL_BLOQUEAR_PEDIDO:
            p = self._mio(self.pedidos, *args)
            return None if p is None else {"id": p["id"]}
        if consulta == sql.SQL_USAR_AVISO:
            a = self._mio(self.avisos, *args)
            a["usado_at"] = self.ahora
            return {"id": a["id"]}
        if consulta == sql.SQL_CUMPLIR_PEDIDO:
            p = self._mio(self.pedidos, *args)
            assert any(a["usado_at"] for a in self.avisos if a["lista_espera_id"] == p["id"]), "lo exige el trigger"
            p["estado"] = "cumplido"
            return {"id": p["id"]}
        return NO_MANEJADA

    def fetch_espera(self, consulta: str, args: tuple):
        if consulta == sql.SQL_PEDIDOS_ACTIVOS:
            tenant, ficha, hoy = args
            vigentes = [p for p in self._pedidos_de(tenant, ficha) if p["estado"] == "activo" and p["dia"] >= hoy]
            return [self._salida_pedido(p) for p in sorted(vigentes, key=lambda p: p["dia"])]
        if consulta == sql_datos.SQL_PEDIDOS_PROPIOS:
            return [self._salida_pedido(p) for p in self._pedidos_de(*args)]
        return NO_MANEJADA
