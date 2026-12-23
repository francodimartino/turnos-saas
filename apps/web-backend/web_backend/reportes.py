"""Denuncia de un negocio desde la web pública (ARCHITECTURE.md §2.12): sin FastAPI.

  registrar_intento  cuenta la denuncia en los topes (por IP y por IP y negocio) y levanta `TopeExcedido` si se pasó
  armar_email        asunto y texto del aviso a la casilla de contacto de la plataforma

La denuncia no se guarda: va por email a la casilla de contacto. Lo único que queda en la base es el conteo de los
topes, y solo como HMAC-SHA-256 con la clave del servicio (con un dominio propio para cada tope): la IP nunca se
guarda en claro, no hay email ni nombre del denunciante y el texto no se registra. Los topes usan el registro general de
la base (`registrar_pedido_codigo_global`, que cuenta por hash en la última hora entre todos los negocios y se poda
solo): como el tope cuenta antes de saber si el negocio existe, una denuncia a un negocio inexistente gasta lo mismo
que una a uno real y la respuesta no los distingue. Una IP desconocida comparte un único cupo.
"""

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from turnos_negocio import asunto_con_negocio, nombre_negocio_para_asunto

from web_backend import consultas_acceso as sql
from web_backend.acceso import IP_DESCONOCIDA, TopeExcedido

# Una misma IP puede denunciar dos veces al mismo negocio por hora: la segunda es el reintento de quien dudó.
MAX_POR_IP_Y_NEGOCIO_HORA = 2
ASUNTO = "Denuncia de un negocio"
ETIQUETAS_DE_MOTIVO = {
    "suplantacion": "Suplantación de identidad",
    "contenido_inapropiado": "Contenido inapropiado",
    "fraude": "Fraude o estafa",
    "spam": "Spam",
    "otro": "Otro motivo",
}


@dataclass(frozen=True)
class LimitesDeDenuncias:
    por_ip: int
    por_ip_y_negocio: int = MAX_POR_IP_Y_NEGOCIO_HORA


def _hmac(clave: str, dominio: str, *partes: str) -> str:
    mensaje = "\x00".join((dominio, *partes)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


def hash_ip_denuncia(clave: str, ip: str) -> str:
    return _hmac(clave, "denuncia_ip", ip or IP_DESCONOCIDA)


def hash_ip_y_negocio_denuncia(clave: str, ip: str, slug: str) -> str:
    return _hmac(clave, "denuncia_ip_negocio", ip or IP_DESCONOCIDA, slug)


async def registrar_intento(conn: Any, *, clave: str, ip: str, slug: str, limites: LimitesDeDenuncias) -> None:
    """Anota la denuncia en los dos topes. Va dentro de una transacción: si levanta, no queda nada anotado.

    `TopeExcedido` con los segundos de espera si la IP ya denunció el máximo en la última hora (en total o a ese
    negocio). Siempre se consulta primero el de la IP y después el del negocio: el mismo orden en todos los pedidos.
    """
    general = await conn.fetchrow(sql.SQL_TOPE_GLOBAL_EMAIL, hash_ip_denuncia(clave, ip), limites.por_ip)
    if not general["admitido"]:
        raise TopeExcedido(int(general["espera_seg"]))
    por_negocio = await conn.fetchrow(
        sql.SQL_TOPE_GLOBAL_EMAIL, hash_ip_y_negocio_denuncia(clave, ip, slug.lower()), limites.por_ip_y_negocio
    )
    if not por_negocio["admitido"]:
        raise TopeExcedido(int(por_negocio["espera_seg"]))


def armar_email(*, nombre: str, slug: str, motivo: str, texto: str) -> tuple[str, str]:
    """Asunto y texto plano del aviso. Solo lleva el negocio denunciado y lo que escribió quien denuncia."""
    asunto = asunto_con_negocio(f"{ASUNTO}: {ETIQUETAS_DE_MOTIVO[motivo]}", nombre)
    cuerpo = (
        f"Negocio: {nombre_negocio_para_asunto(nombre)}\n"
        f"Dirección: {slug}\n"
        f"Motivo: {ETIQUETAS_DE_MOTIVO[motivo]}\n\n"
        f"Detalle de quien denuncia:\n{texto or '(sin detalle)'}\n"
    )
    return asunto, cuerpo
