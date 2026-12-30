"""Cambio del email de la propia ficha, confirmado con un código enviado al email nuevo (ARCHITECTURE.md §2.12).

El pedido del código es el de `acceso.pedir_codigo` con `ficha_de_cambio`; acá solo se confirma. El código está atado al
negocio, a la ficha que lo pidió y al email nuevo, y vive en un dominio de hash propio: no abre una sesión, y uno de
ingreso no cambia un email.

Con el código correcto, y solo entonces (quien lo trae ya demostró que la casilla es suya), se mira si el email es de
otra ficha del negocio: en ese caso no se cambia, no se une ni se toca nada. Si está libre, cambia el email de la ficha
de este negocio, queda verificado como su canal, se cierran todas sus sesiones y códigos pendientes y se abre una sesión
nueva para quien confirmó. Los demás negocios no se enteran.
"""

import uuid
from dataclasses import dataclass
from typing import Any

import asyncpg
from platform_audit import registrar

from web_backend import acceso
from web_backend import consultas_acceso as sql_acceso
from web_backend import consultas_datos as sql

AUDIT_EMAIL_CAMBIADO = "web_email_cambiado"


class CodigoInvalido(Exception):
    """Inexistente, vencido, usado, sin intentos, equivocado o de otra ficha: siempre lo mismo."""


class EmailNoDisponible(Exception):
    """El email es de otra ficha del negocio."""


class SesionPerdida(Exception):
    """La sesión se cerró (otro cambio o un borrado) mientras se confirmaba."""


@dataclass(frozen=True)
class CambioHecho:
    sesion: acceso.SesionNueva
    email_anterior: str | None


async def confirmar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    sesion: acceso.SesionVigente,
    email: str,
    codigo: str,
    clave: str,
    ip: str,
    limites: acceso.LimitesDeFallos,
) -> CambioHecho | CodigoInvalido | EmailNoDisponible:
    """Canjea el código y cambia el email, todo en la transacción de quien llama.

    Un rechazo se **devuelve** (no se lanza) para que el intento o el código gastado queden confirmados. Lanza
    `SesionPerdida` o `acceso.TopeDeFallosExcedido` sin escribir nada, y deja pasar `asyncpg.UniqueViolationError` si
    otra ficha toma el email entre la comprobación y la escritura (la transacción se deshace entera).
    """
    ficha_id = sesion.end_customer_id
    # Las confirmaciones de una misma ficha van de a una: la segunda ya no encuentra su código ni su sesión.
    await conn.fetchval(sql_acceso.SQL_BLOQUEAR_PEDIDOS, f"ficha:{tenant_id}:{ficha_id}")
    canjeado = await acceso._canjear_codigo(
        conn,
        tenant_id=tenant_id,
        email=email,
        codigo=codigo,
        clave=clave,
        ip=ip,
        limites=limites,
        ficha_de_cambio=ficha_id,
    )
    if not canjeado:
        return CodigoInvalido()
    # Primero el código y después la sesión: el mismo orden de bloqueo que la re-autenticación.
    if await conn.fetchrow(sql.SQL_BLOQUEAR_SESION, sesion.id, tenant_id) is None:
        raise SesionPerdida
    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    ficha = await conn.fetchrow(sql.SQL_FICHA_PARA_EDITAR, tenant_id, ficha_id)
    if ficha is None:
        raise SesionPerdida
    if await conn.fetchrow(sql.SQL_EMAIL_DE_OTRA_FICHA, tenant_id, ficha_id, email) is not None:
        return EmailNoDisponible()

    # Primero se revoca: el trigger de la base borra después las sesiones de la ficha, y la nueva se abre al final.
    await conn.execute(sql.SQL_REVOCAR_SESIONES_DE_FICHA, tenant_id, ficha_id)
    await conn.execute(sql.SQL_CAMBIAR_EMAIL, tenant_id, ficha_id, email)
    await conn.execute(sql.SQL_DESCARTAR_CODIGOS_DE_FICHA, tenant_id, ficha_id)
    # Los códigos de ingreso que ese email hubiera pedido antes pasan a ser de la ficha: su borrado los alcanza.
    await conn.fetchval(sql.SQL_VINCULAR_CODIGOS, tenant_id, acceso.hash_email(clave, tenant_id, email), ficha_id)
    canal = await conn.fetchrow(sql_acceso.SQL_VERIFICAR_CANAL_EMAIL, tenant_id, ficha_id, email)
    if canal is None:  # lo tomó otra ficha entre medio
        raise asyncpg.UniqueViolationError("el email quedó en otra ficha")
    await registrar(conn, AUDIT_EMAIL_CAMBIADO, "end_customers", ficha_id, {"campos": ["email"]})
    anterior = ficha["email"]
    return CambioHecho(sesion=await acceso.crear_sesion(conn, tenant_id, ficha_id), email_anterior=anterior)
