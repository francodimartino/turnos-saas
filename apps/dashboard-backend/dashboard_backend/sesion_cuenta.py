"""La cuenta cuando todavía no hay un negocio elegido: login, refresco, logout y segundo factor (§3.1.5)."""

import uuid
from dataclasses import dataclass

from platform_auth import IdentidadDashboard, IdentidadJWT


@dataclass(frozen=True)
class SesionCuenta:
    """Quién es la cuenta y qué negocio declara el pedido. No lleva `tenant_id`: nada de esto es de un negocio."""

    identidad: IdentidadJWT
    negocio_pedido: uuid.UUID | None = None

    @property
    def user_id(self) -> uuid.UUID:
        return self.identidad.user_id

    @property
    def aal(self) -> str | None:
        return self.identidad.aal

    @property
    def tiene_negocio(self) -> bool:
        return self.identidad.tiene_negocio


def cuenta_de_identidad(identidad: IdentidadDashboard) -> SesionCuenta:
    return SesionCuenta(identidad, identidad.negocio_pedido)


def cuenta_con_negocio_declarado(identidad: IdentidadJWT, cabecera: str | None) -> SesionCuenta:
    """Un header que no es un uuid se ignora: acá solo orienta dónde auditar, y se valida contra las pertenencias."""
    try:
        pedido = None if cabecera is None else uuid.UUID(cabecera)
    except ValueError:
        pedido = None
    return SesionCuenta(identidad, pedido)
