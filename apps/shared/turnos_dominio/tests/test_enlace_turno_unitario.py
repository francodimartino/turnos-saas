"""Emitir un enlace de turno: a la base solo llega la huella del token, y el token tiene al menos 128 bits."""

import asyncio
import uuid

from turnos_dominio.enlace_turno import SQL_EMITIR, emitir_enlace
from turnos_dominio.lista_espera import PATRON_CLAVE_DE_ENLACE, huella_de_clave_de_enlace


class _Conexion:
    def __init__(self) -> None:
        self.llamadas: list[tuple] = []

    async def fetchval(self, sql: str, *args):
        self.llamadas.append((sql, args))
        return uuid.uuid4()


def test_emitir_devuelve_un_token_nuevo_y_guarda_solo_su_huella():
    conn = _Conexion()
    tenant, turno = uuid.uuid4(), uuid.uuid4()
    tokens = [asyncio.run(emitir_enlace(conn, tenant_id=tenant, booking_id=turno)) for _ in range(2)]
    assert tokens[0] != tokens[1]
    for token, (sql, args) in zip(tokens, conn.llamadas, strict=True):
        # 43 caracteres url-safe son 256 bits
        assert PATRON_CLAVE_DE_ENLACE.fullmatch(token)
        assert sql == SQL_EMITIR and args == (tenant, turno, huella_de_clave_de_enlace(token), None)
        assert token not in args
