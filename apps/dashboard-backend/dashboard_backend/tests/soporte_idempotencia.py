"""Soporte de los tests de idempotencia: la tabla de claves en memoria, con la semántica de la base.

`ClavesEnMemoria` se mezcla con la conexión falsa de cada área: contesta el SQL de `idempotencia` y respeta la
transacción (un ROLLBACK deshace las claves tomadas dentro de ella, como en Postgres).
"""

import copy
import json

from dashboard_backend import idempotencia as idem


class ClavesEnMemoria:
    """Mixin de conexión falsa. La clave de una fila es `(tenant, usuario, clave)`."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.claves: dict[tuple, dict] = {}
        self._respaldo: dict[tuple, dict] | None = None
        self.falla_al_reclamar: Exception | None = None

    def sembrar_clave(
        self, tenant, usuario, clave, *, operacion, huella, respuesta=None, estado_http=None, edad=0, toma=None
    ):
        self.claves[(tenant, usuario, clave)] = {
            "operacion": operacion,
            "huella": huella,
            "estado_http": estado_http,
            "respuesta": None if respuesta is None else json.dumps(respuesta),
            "segundos": edad,
            "toma": toma,
        }

    async def execute(self, sql, *args):
        if sql.startswith("BEGIN"):
            self._respaldo = copy.deepcopy(self.claves)
        elif sql == "ROLLBACK" and self._respaldo is not None:
            self.claves = self._respaldo
        if sql == idem.SQL_GUARDAR:
            self.ejecutado.append((sql, args))
            fila = self.claves.get(tuple(args[:3]))
            if fila is not None and fila["toma"] == args[5]:  # solo quien tiene la toma vigente guarda
                fila["estado_http"], fila["respuesta"] = args[3], args[4]
            return None
        if sql == idem.SQL_LIBERAR:
            self.ejecutado.append((sql, args))
            fila = self.claves.get(tuple(args[:3]))
            if fila is not None and fila["respuesta"] is None and fila["toma"] == args[3]:
                del self.claves[tuple(args[:3])]
            return None
        if sql == idem.SQL_PODAR:
            self.ejecutado.append((sql, args))
            return None
        if sql == idem.SQL_COMPLETAR_ABANDONADA:
            self.ejecutado.append((sql, args))
            fila = self.claves.get(tuple(args[:3]))
            if fila is not None and fila["estado_http"] == idem.ESTADO_PROVISIONAL:
                fila["estado_http"], fila["respuesta"] = args[3], args[4]
            return None
        if sql == idem.SQL_OLVIDAR_PERSONAS:
            self.ejecutado.append((sql, args))
            tenant, personas = args
            for clave in [
                k
                for k, f in self.claves.items()
                if k[0] == tenant and f["respuesta"] is not None and any(p in f["respuesta"] for p in personas)
            ]:
                del self.claves[clave]
            return None
        return await super().execute(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == idem.SQL_RECLAMAR:
            self.ejecutado.append((sql, args))
            if self.falla_al_reclamar is not None:
                raise self.falla_al_reclamar
            clave = tuple(args[:3])
            if clave in self.claves:
                return None
            self.claves[clave] = {
                "operacion": args[3],
                "huella": args[4],
                "estado_http": None,
                "respuesta": None,
                "segundos": 0,
                "toma": args[5],
            }
            return {"clave": args[2]}
        if sql == idem.SQL_LEER:
            self.ejecutado.append((sql, args))
            return self.claves.get(tuple(args[:3]))
        if sql == idem.SQL_RETOMAR:
            self.ejecutado.append((sql, args))
            fila = self.claves.get(tuple(args[:3]))
            if fila is not None and fila["respuesta"] is None and fila["segundos"] >= idem.ESPERA_EN_CURSO_SEGUNDOS:
                fila["segundos"] = 0
                fila["toma"] = args[3]
                return {"clave": args[2]}
            return None
        return await super().fetchrow(sql, *args)

    def inserciones_de_claves(self) -> int:
        return len([1 for s, _ in self.ejecutado if s == idem.SQL_RECLAMAR])
