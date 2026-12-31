"""Ver y borrar los propios datos (ARCHITECTURE.md §2.12, "Datos personales"): sin FastAPI.

  leer    los datos de la propia ficha, sus canales y sus pedidos de la lista de espera
  borrar  anonimiza la ficha con `anonymize_end_customer`, que corre con el rol de la web
  editar  cambia el nombre y el teléfono de la propia ficha (el email se cambia en `cambio_email`)

Si la persona tiene turnos con un evento en Google Calendar (con su nombre), el borrado encola, en la misma
transacción, la sincronización de cada uno: el servicio enviador reescribe el evento ya anonimizado.

El borrado no repite en Python lo que ya hace la función de la base: ella deja en blanco nombre, teléfono, email y
política, borra canales, sesiones y códigos de la ficha (también los que se ligaron a ella al verificar el email),
cancela los turnos pendientes futuros y deja la constancia en `audit_log` como acción de la web, sin los valores
originales. Quien llama ya comprobó la sesión y que su verificación es reciente (`acceso.verificacion_reciente`).
"""

import math
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from platform_audit import registrar
from turnos_dominio import encolar_sincronizacion_calendario
from turnos_proteccion_login import LimitadorIntentos

from web_backend import consultas_acceso
from web_backend import consultas_datos as sql
from web_backend.lista_espera import Pedido, pedido_de_fila


@dataclass(frozen=True)
class Canal:
    canal: str
    identificador: str
    verificado: bool


@dataclass(frozen=True)
class Politica:
    version: str
    aceptada_at: datetime


@dataclass(frozen=True)
class DatosPropios:
    nombre: str | None
    telefono: str | None
    email: str | None
    canales: list[Canal]
    politica: Politica | None
    lista_espera: list[Pedido]


_LARGO_MAXIMO_EMAIL = 254


def enmascarar_email(email: str | None) -> str | None:
    """Oculta el email salvo el primer carácter del local y el dominio completo: `franco@gmail.com` -> `f***@gmail.com`.

    Es lo único del email que sale de `GET /negocios/{slug}/sesion` (el completo exige un código reciente en
    `/mis-datos`), así que la máscara se arma en el servidor y nunca se devuelve nada que contenga el local entero:
      - el resultado va siempre en minúsculas, como el email normalizado de la ficha;
      - un local de un solo carácter se oculta del todo (`a@ejemplo.test` -> `***@ejemplo.test`);
      - con más de una arroba (dato viejo) el dominio es lo que sigue a la última;
      - sin email, vacío, sin arroba, con local o dominio vacíos, con espacios o controles dentro o de más de 254
        caracteres (datos viejos que no son un email): `None`, nunca el valor original ni un error.
    """
    if email is None:
        return None
    limpio = email.strip().lower()
    if not limpio or len(limpio) > _LARGO_MAXIMO_EMAIL:
        return None
    local, arroba, dominio = limpio.rpartition("@")
    if not arroba or not local or not dominio:
        return None
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in limpio):
        return None
    primero = local[0] if len(local) > 1 else ""
    return f"{primero}***@{dominio}"


async def leer(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID) -> DatosPropios | None:
    """Los datos de la ficha de la sesión, o `None` si ya no existe o está anonimizada."""
    fila = await conn.fetchrow(sql.SQL_DATOS_PROPIOS, tenant_id, ficha_id)
    if fila is None:
        return None
    canales = await conn.fetch(sql.SQL_CANALES_PROPIOS, tenant_id, ficha_id)
    politica = None
    if fila["politica_version"] is not None and fila["politica_aceptada_at"] is not None:
        politica = Politica(fila["politica_version"], fila["politica_aceptada_at"])
    return DatosPropios(
        nombre=fila["nombre"],
        telefono=fila["telefono"],
        email=fila["email"],
        canales=[Canal(c["canal"], c["identificador"], bool(c["verificado"])) for c in canales],
        politica=politica,
        lista_espera=[pedido_de_fila(f) for f in await conn.fetch(sql.SQL_PEDIDOS_PROPIOS, tenant_id, ficha_id)],
    )


async def leer_email_enmascarado(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID) -> str | None:
    """El email de la ficha de la sesión, ya enmascarado; `None` si no hay ficha vigente, email o forma reconocible."""
    fila = await conn.fetchrow(sql.SQL_EMAIL_PROPIO, tenant_id, ficha_id)
    if fila is None:
        return None
    return enmascarar_email(fila["email"])


AUDIT_DATOS_EDITADOS = "web_datos_editados"
# Cada cambio deja una constancia que no se poda. Holgado para quien corrige sus datos; corta un bucle.
MAX_CAMBIOS_DE_DATOS_HORA = 20


class DemasiadosCambios(Exception):  # noqa: N818
    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de cambios de datos propios excedido")
        self.espera_seg = espera_seg


async def editar(
    conn: Any,
    tenant_id: uuid.UUID,
    sesion_id: uuid.UUID,
    ficha_id: uuid.UUID,
    *,
    nombre: str | None,
    telefono: str | None,
    tope: LimitadorIntentos,
) -> bool:
    """Cambia lo que se manda (ya validado y normalizado; `None` es "no se toca") en la ficha de la sesión.

    El teléfono solo se guarda: nunca se usa para buscar, unir ni rechazar contra otra ficha. La constancia de
    `audit_log` nombra los campos que cambiaron, nunca sus valores; sin diferencias no escribe nada. `False` si la
    sesión o la ficha dejaron de existir mientras tanto.

    `tope` admite `MAX_CAMBIOS_DE_DATOS_HORA` cambios por ficha y por hora; el siguiente levanta `DemasiadosCambios` sin
    escribir nada. Solo gasta lo que cambia algo. Vive en el proceso: se reinicia con él.
    """
    if await conn.fetchrow(sql.SQL_BLOQUEAR_SESION, sesion_id, tenant_id) is None:
        return False
    actual = await conn.fetchrow(sql.SQL_FICHA_PARA_EDITAR, tenant_id, ficha_id)
    if actual is None:
        return False
    # En `audit_log` van los nombres de las columnas, los mismos que usa el panel al editar un cliente.
    nuevos = (("name", nombre, actual["nombre"]), ("phone", telefono, actual["telefono"]))
    campos = [columna for columna, nuevo, anterior in nuevos if nuevo is not None and nuevo != anterior]
    if campos:
        cupo = tope.intentar(f"{tenant_id}:{ficha_id}")
        if not cupo.permitido:
            raise DemasiadosCambios(max(1, math.ceil(cupo.espera_seg)))
        await conn.fetchval(consultas_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
        await conn.execute(sql.SQL_EDITAR_NOMBRE_TELEFONO, tenant_id, ficha_id, nombre, telefono)
        await registrar(conn, AUDIT_DATOS_EDITADOS, "end_customers", ficha_id, {"campos": campos})
    return True


_UUID_NULO = uuid.UUID(int=0)


async def borrar(conn: Any, tenant_id: uuid.UUID, sesion_id: uuid.UUID, ficha_id: uuid.UUID) -> bool:
    """Anonimiza la ficha. La sesión desaparece con ella: desde ese instante el token no vale.

    Antes toma la fila de la sesión: si otro borrado con la misma sesión ya terminó (o la sesión se revocó mientras
    tanto) no queda nada que borrar y devuelve `False` sin tocar la ficha ni auditar de nuevo; quien llama responde 401.

    Los turnos con evento se leen y se encolan por lotes de `LOTE_TURNOS_CON_EVENTO`, ordenados por id y avanzando
    desde el último id leído: ninguno se salta ni se repite aunque la persona tenga muchos, y no hay un máximo de
    turnos ni de lotes (la lectura termina con el primer lote incompleto, o vacío si el total es múltiplo del
    tamaño). Todo ocurre en la transacción de quien llama: si falla la lectura de un lote o el encolado de un turno,
    la excepción sube tal cual, la transacción se deshace entera (no queda nada encolado ni anonimizado, la sesión
    sigue valiendo) y reintentar vuelve a empezar desde el primer lote. Dos borrados de personas distintas del mismo
    negocio a la vez no se pisan: cada uno lee solo los turnos de su ficha.
    """
    if await conn.fetchrow(sql.SQL_BLOQUEAR_SESION, sesion_id, tenant_id) is None:
        return False
    # Desde acá la ficha es el actor de la constancia de `audit_log`.
    await conn.fetchval(consultas_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    ultimo = _UUID_NULO
    while True:
        lote = await conn.fetch(sql.SQL_TURNOS_CON_EVENTO, tenant_id, ficha_id, ultimo, sql.LOTE_TURNOS_CON_EVENTO)
        # El evento de Google sigue con su nombre hasta que el enviador lo reescribe anonimizado.
        for fila in lote:
            await encolar_sincronizacion_calendario(conn, booking_id=fila["id"])
        if len(lote) < sql.LOTE_TURNOS_CON_EVENTO:
            break
        ultimo = lote[-1]["id"]
    await conn.fetchval(sql.SQL_ANONIMIZAR, ficha_id)
    return True
