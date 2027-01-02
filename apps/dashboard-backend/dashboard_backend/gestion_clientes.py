"""Reglas de la gestión de `end_customers` y del derecho al olvido (ARCHITECTURE.md §2.3, §2.8, §3.5): sin FastAPI.

Cada función recibe la conexión de la transacción que abrió el endpoint (con tenant y actor ya fijados, y el permiso
ya verificado) y devuelve datos o lanza un error de dominio que el router traduce a HTTP. El SQL está en `clientes`.
La auditoría se escribe en la misma transacción que el cambio: si falla, el cambio se revierte.

Comprobar un teléfono (`confirmar_telefono`) deja constancia de cada intento, también de los que terminan en error:
`customer_phone_confirmed` cuando la marca cambia y `customer_phone_checked`, con el resultado, en los demás casos.

Un alta o una edición rechazadas porque el teléfono o el email ya es de otra ficha revelan cuál: quedan como
`customer_duplicate_rejected` sobre esa ficha (`anotando_datos_repetidos`), después de deshacer todo lo del pedido.

Normalización: el teléfono se guarda en E.164 (`normalizar_e164`, solo dígitos ASCII) y el email en minúsculas y
sin espacios (`normalizar_email`); `TelefonoInvalido`, `ErrorEmailInvalido` y `ErrorExtraData` suben tal cual.

Unir dos fichas (`unir`): la principal conserva su email, teléfono y nombre y completa los vacíos con los de la
absorbida; los datos de la absorbida que chocan con los de la principal no se conservan. Se rechaza el mismo tipo de
canal con identificadores distintos (`ErrorCanalEnConflicto`).

Precedencia de los choques: primero el email, después el teléfono. Si existe una ficha con ese email se responde
`ErrorEmailExistente` con su id, aunque el teléfono sea de otra ficha; recién sin choque de email se mira el teléfono.
El nombre se recorta, no puede quedar vacío ni llevar caracteres NUL (`ErrorNombreInvalido`).
Si la ficha se anonimiza o se une entre la lectura y el UPDATE de `editar`, el UPDATE no devuelve fila y es
`ErrorClienteAnonimizado`. Las fallas de la base no se traducen acá: las traduce el manejador de `crear_app`.

La anonimización se hace en dos etapas a propósito. `anonimizar` corre dentro de la transacción del endpoint (que
también cubre la sesión viva y el permiso); recién con el COMMIT hecho, `limpiar_calendario` abre transacciones cortas
propias: lee los eventos a limpiar, llama a Google sin conexión tomada (red externa), registra `calendar_scrub_failed`
por cada evento que no se pudo limpiar y cierra con `calendar_cerrar_limpiados` las limpiezas pendientes de los que sí.
Una falla del calendario nunca deshace ni oculta un borrado ya confirmado.
"""

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any, TypeVar

from platform_audit import registrar
from platform_auth import SesionDashboard
from platform_calendar import ErrorConfiguracionCalendar, EventoNoLimpiado
from platform_tenancy import ConexionBajoDemanda, tenant_tx
from turnos_dominio.visitas import ResumenVisitas, resumir_visitas, turnos_por_cliente
from turnos_negocio.calendario import TEXTO_EVENTO_ANONIMIZADO
from turnos_queries import listar_clientes
from turnos_telefonos import normalizar_e164

from dashboard_backend import clientes as c
from dashboard_backend.calendario import FabricaCalendario

MOTIVO_SIN_INTEGRACION = "sin_integracion"
MOTIVO_CONFIGURACION = "configuracion_calendar"
MOTIVO_INESPERADO = "error_inesperado"

SQLSTATE_PRIVILEGIO_INSUFICIENTE = "42501"
SQLSTATE_UNICIDAD = "23505"

# Lo de la ficha que solo ve quien puede ver turnos.
DATOS_PRIVADOS = ("phone", "email", "notas", "extra_data")

_log = logging.getLogger("dashboard_backend.clientes")
T = TypeVar("T")


def ficha_visible(ficha: dict[str, Any], *, puede_ver: bool) -> dict[str, Any]:
    """La ficha que se le entrega a quien la escribe: entera si puede ver turnos; si no, con `DATOS_PRIVADOS` en
    null."""
    return ficha if puede_ver else {**ficha, **dict.fromkeys(DATOS_PRIVADOS)}


class ErrorCliente(Exception):
    """Base de los errores de la gestión de clientes."""


class ErrorNombreInvalido(ErrorCliente):
    """El nombre quedó vacío tras recortarlo."""


class ErrorNotasInvalidas(ErrorCliente):
    """Las notas llevan caracteres que la base no admite."""


class ErrorCampoNulo(ErrorCliente):
    """`phone` o `name` vinieron explícitamente en `null` en una edición."""


class ErrorSinCambios(ErrorCliente):
    """Una edición que no manda ningún dato: no puede servir para leer la ficha."""


class ErrorClienteInexistente(ErrorCliente):
    """No existe en este tenant (otro tenant e inexistente son indistinguibles)."""


class ErrorClienteAnonimizado(ErrorCliente):
    """El cliente ya fue anonimizado y no admite ediciones."""


class ErrorUnionClienteAnonimizado(ErrorClienteAnonimizado):
    """Una de las dos fichas a unir ya fue anonimizada."""


class ErrorUnionMismaFicha(ErrorCliente):
    """Se pidió unir una ficha consigo misma."""


class ErrorUnionNotasLargas(ErrorCliente):
    """Las notas de las dos fichas no entran juntas: unirlas recortaría texto."""


class ErrorEmailCambiado(ErrorCliente):
    """La ficha quedaría con otro email que el que se vio al confirmar la unión."""


class ErrorCanalEnConflicto(ErrorCliente):
    """Las dos fichas tienen el mismo tipo de canal con identificadores distintos: no se decide solo cuál queda."""


class ErrorClienteDuplicado(ErrorCliente):
    """Ya hay un cliente no anonimizado con ese teléfono en el tenant."""

    def __init__(self, cliente_id: uuid.UUID, nombre: str | None = None):
        super().__init__(str(cliente_id))
        self.cliente_id = cliente_id
        # Solo cuando quien pide puede ver clientes.
        self.nombre = nombre


class ErrorTelefonoCambiado(ErrorCliente):
    """El teléfono de la ficha ya no es el que la persona tenía en pantalla."""


class ErrorEmailExistente(ErrorCliente):
    """Ya hay una ficha del tenant con ese email."""

    def __init__(self, cliente_id: uuid.UUID):
        super().__init__(str(cliente_id))
        self.cliente_id = cliente_id


# Los rechazos que le dicen a quien pide cuál es la otra ficha con ese dato.
ERRORES_DE_DATO_REPETIDO = (ErrorClienteDuplicado, ErrorEmailExistente)


async def anotando_datos_repetidos(conn: Any, operacion: Callable[[], Awaitable[T]]) -> T:
    """`operacion` (un alta o una edición, en la transacción de `conn`) dejando constancia si se rechaza por un dato que
    ya es de otra ficha.

    En ese caso se deshace todo lo que hizo la operación, se audita sobre la ficha revelada qué dato se repitió (nunca
    su valor) y sale el mismo error: quien llama tiene que confirmar la transacción, que solo lleva la constancia. Si no
    se puede auditar, sube esa falla y no se entrega la otra ficha.
    """
    await conn.execute(c.SQL_SAVEPOINT_PEDIDO)
    try:
        resultado = await operacion()
    except ERRORES_DE_DATO_REPETIDO as e:
        await conn.execute(c.SQL_DESHACER_PEDIDO)
        campo = "email" if isinstance(e, ErrorEmailExistente) else "phone"
        await registrar(conn, "customer_duplicate_rejected", "end_customers", e.cliente_id, {"campo": campo})
        raise
    await conn.execute(c.SQL_LIBERAR_PEDIDO)
    return resultado


def _nombre(valor: str) -> str:
    nombre = valor.strip()
    if not nombre:
        raise ErrorNombreInvalido
    if "\x00" in nombre:
        # Postgres no admite NUL en `text`: se rechaza acá, con su código, antes de llegar a la base.
        raise ErrorNombreInvalido("El nombre contiene caracteres no válidos")
    return nombre


async def _extra_data(conn: Any, tenant_id: uuid.UUID, extra: dict[str, Any]) -> dict[str, Any]:
    if not extra:
        return {}
    settings = c.a_json(await conn.fetchval(c.SQL_SETTINGS, tenant_id)) or {}
    campos = settings.get(c.CAMPOS_EXTRA_SETTING) if isinstance(settings, dict) else None
    return c.validar_extra_data(extra, campos)


async def _sin_duplicado(conn: Any, tenant_id: uuid.UUID, telefono: str, excluir: uuid.UUID | None) -> None:
    await conn.fetchval(c.SQL_BLOQUEO_ALTA, tenant_id, telefono)
    existente = await conn.fetchval(c.SQL_DUPLICADO, tenant_id, telefono, excluir)
    if existente is not None:
        raise ErrorClienteDuplicado(existente)


async def _sin_email_repetido(conn: Any, tenant_id: uuid.UUID, email: str, excluir: uuid.UUID | None) -> None:
    # Serializa por email dentro del tenant; la unicidad real la garantiza además el índice de la base.
    await conn.fetchval(c.SQL_BLOQUEO_ALTA, tenant_id, "email:" + email)
    existente = await conn.fetchval(c.SQL_EMAIL_DUPLICADO, tenant_id, email, excluir)
    if existente is not None:
        raise ErrorEmailExistente(existente)


async def _canales_por_ficha(conn: Any, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> dict[str, list[dict[str, Any]]]:
    """Canales (tipo y verificado, nunca el identificador) agrupados por ficha."""
    agrupados: dict[str, list[dict[str, Any]]] = {}
    for f in await conn.fetch(c.SQL_CANALES, tenant_id, ids):
        agrupados.setdefault(str(f["end_customer_id"]), []).append(
            {"canal": f["canal"], "verificado": bool(f["verificado"])}
        )
    return agrupados


async def _presentar(conn: Any, tenant_id: uuid.UUID, fila: Any) -> dict[str, Any]:
    canales = await _canales_por_ficha(conn, tenant_id, [fila["id"]])
    return c.presentar(fila, canales.get(str(fila["id"])))


async def _visitas_por_ficha(conn: Any, tenant_id: uuid.UUID, fichas: list[Any]) -> dict[str, ResumenVisitas]:
    """El resumen de visitas de cada ficha, con una sola consulta para todas."""
    turnos = await turnos_por_cliente(conn, tenant_id, [f["id"] for f in fichas])
    ahora = datetime.now(timezone.utc)  # noqa: UP017
    return {
        str(f["id"]): resumir_visitas(turnos.get(f["id"], []), ahora, anonimizado=f["deleted_at"] is not None)
        for f in fichas
    }


def _datos_de_fila(resumen: ResumenVisitas) -> dict[str, Any]:
    return {
        "ultima_visita": resumen.ultima_visita,
        "proximo_turno": resumen.proximo_turno,
        "para_recuperar": resumen.para_recuperar,
    }


async def listar(conn: Any, tenant_id: uuid.UUID, busqueda: str | None, limite: int, offset: int) -> dict[str, Any]:
    filas = await listar_clientes(conn, tenant_id=tenant_id, busqueda=busqueda or None, limite=limite, offset=offset)
    ids = [f["id"] for f in filas]
    emails: dict[str, Any] = {}
    canales: dict[str, list[dict[str, Any]]] = {}
    if ids:
        emails = {str(f["id"]): f["email"] for f in await conn.fetch(c.SQL_EMAILS, tenant_id, ids)}
        canales = await _canales_por_ficha(conn, tenant_id, ids)
    visitas = await _visitas_por_ficha(conn, tenant_id, filas)
    return {
        "clientes": [
            {
                **c.presentar({**f, "email": emails.get(str(f["id"]))}, canales.get(str(f["id"]))),
                **_datos_de_fila(visitas[str(f["id"])]),
            }
            for f in filas
        ],
        "limite": limite,
        "offset": offset,
    }


async def detalle(conn: Any, tenant_id: uuid.UUID, cliente_id: uuid.UUID) -> dict[str, Any]:
    fila = await conn.fetchrow(c.SQL_DETALLE, tenant_id, cliente_id)
    if fila is None:
        raise ErrorClienteInexistente
    return await _presentar(conn, tenant_id, fila)


async def ficha_con_visitas(conn: Any, tenant_id: uuid.UUID, cliente_id: uuid.UUID) -> dict[str, Any]:
    """La ficha (`detalle`) más sus datos de visitas."""
    fila = await conn.fetchrow(c.SQL_DETALLE, tenant_id, cliente_id)
    if fila is None:
        raise ErrorClienteInexistente
    resumen = (await _visitas_por_ficha(conn, tenant_id, [fila]))[str(fila["id"])]
    return {
        **await _presentar(conn, tenant_id, fila),
        **_datos_de_fila(resumen),
        "visitas": resumen.visitas,
        "intervalo_dias": resumen.intervalo_dias,
    }


async def _escribir_con_unicidad(
    conn: Any, tenant_id: uuid.UUID, email: str | None, excluir: uuid.UUID | None, sql: str, *args: Any
) -> Any:
    """Escritura que puede chocar con el índice de email: un choque (carrera) sale como email repetido, no como 500."""
    # Savepoint: el choque aborta la transacción y, sin volver a él, no se podría buscar la ficha que ya tiene el email.
    await conn.execute(c.SQL_SAVEPOINT_ESCRITURA)
    try:
        fila = await conn.fetchrow(sql, *args)
    except Exception as e:
        await conn.execute(c.SQL_VOLVER_AL_SAVEPOINT)
        if getattr(e, "sqlstate", None) != SQLSTATE_UNICIDAD or email is None:
            raise
        existente = await conn.fetchval(c.SQL_EMAIL_DUPLICADO, tenant_id, email, excluir)
        if existente is None:
            raise
        raise ErrorEmailExistente(existente) from None
    await conn.execute(c.SQL_LIBERAR_SAVEPOINT)
    return fila


async def crear(
    conn: Any,
    tenant_id: uuid.UUID,
    phone: str,
    name: str,
    extra_data: dict[str, Any],
    enviados: set[str],
    email: str | None = None,
) -> dict[str, Any]:
    telefono = normalizar_e164(phone)
    nombre = _nombre(name)
    correo = c.normalizar_email(email) if email is not None else None
    extra = await _extra_data(conn, tenant_id, extra_data)
    if correo is not None:
        await _sin_email_repetido(conn, tenant_id, correo, None)
    await _sin_duplicado(conn, tenant_id, telefono, None)
    fila = await _escribir_con_unicidad(
        conn, tenant_id, correo, None, c.SQL_INSERTAR, tenant_id, telefono, nombre, json.dumps(extra), correo
    )
    # Metadata solo con los nombres de los campos: nunca nombre, teléfono, email ni extra_data.
    campos = sorted(enviados & {"phone", "name", "extra_data", "email"})
    await registrar(conn, "customer_created", "end_customers", fila["id"], {"campos": campos})
    return c.presentar(fila)


def _notas(valor: str | None) -> str | None:
    """Las notas recortadas; vacías (o `None`) es borrarlas. El largo máximo lo controla el esquema de entrada."""
    if valor is None:
        return None
    if "\x00" in valor:
        raise ErrorNotasInvalidas
    return valor.strip() or None


async def editar(
    conn: Any,
    tenant_id: uuid.UUID,
    cliente_id: uuid.UUID,
    phone: str | None,
    name: str | None,
    extra_data: dict[str, Any] | None,
    enviados: set[str],
    email: str | None = None,
    notas: str | None = None,
) -> dict[str, Any]:
    if ("name" in enviados and name is None) or ("phone" in enviados and phone is None):
        raise ErrorCampoNulo
    # En `email` y `notas` el null es un cambio (borra); en el resto, null es no mandar el campo.
    if phone is None and name is None and extra_data is None and not enviados & {"email", "notas"}:
        raise ErrorSinCambios
    telefono = normalizar_e164(phone) if phone is not None else None
    nombre = _nombre(name) if name is not None else None
    # `email` enviado en null borra el email de la ficha; sin enviar, no se toca.
    cambia_email = "email" in enviados
    correo = c.normalizar_email(email) if email is not None else None
    # `notas` en null o vacías las borra; sin enviar, no se tocan.
    cambia_notas = "notas" in enviados
    texto_notas = _notas(notas)
    extra = await _extra_data(conn, tenant_id, extra_data) if extra_data is not None else None
    actual = await conn.fetchrow(c.SQL_DETALLE, tenant_id, cliente_id)
    if actual is None:
        raise ErrorClienteInexistente
    if actual["deleted_at"] is not None:
        raise ErrorClienteAnonimizado
    if correo is not None:
        await _sin_email_repetido(conn, tenant_id, correo, cliente_id)
    if telefono is not None:
        await _sin_duplicado(conn, tenant_id, telefono, cliente_id)
    fila = await _escribir_con_unicidad(
        conn,
        tenant_id,
        correo,
        cliente_id,
        c.SQL_ACTUALIZAR,
        tenant_id,
        cliente_id,
        telefono is not None,
        telefono,
        nombre is not None,
        nombre,
        extra is not None,
        None if extra is None else json.dumps(extra),
        cambia_email,
        correo,
        cambia_notas,
        texto_notas,
    )
    if fila is None:
        # Otro request anonimizó o unió la ficha (y confirmó) entre la lectura y este UPDATE: ya no es editable.
        raise ErrorClienteAnonimizado
    cambiados = [
        nombre_campo
        for nombre_campo, valor in (("extra_data", extra), ("name", nombre), ("phone", telefono))
        if valor is not None
    ]
    if cambia_email:
        cambiados.append("email")
    if cambia_notas:
        cambiados.append("notas")
    await registrar(conn, "customer_updated", "end_customers", cliente_id, {"campos": sorted(cambiados)})
    return await _presentar(conn, tenant_id, fila)


async def _anotar_comprobacion(conn: Any, cliente_id: uuid.UUID, resultado: str) -> None:
    """Un intento de comprobar el teléfono que no cambió la marca. Nunca lleva el número escrito ni el de la ficha."""
    await registrar(conn, "customer_phone_checked", "end_customers", cliente_id, {"resultado": resultado})


async def confirmar_telefono(
    conn: Any, tenant_id: uuid.UUID, cliente_id: uuid.UUID, visto: str, *, puede_ver: bool
) -> dict[str, Any]:
    """El negocio dice que `visto`, el número de la ficha, es de esa persona (el permiso ya está verificado).

    Desde ahí el bot la reconoce como si el número lo hubiera cargado el negocio. No confirma un número distinto del
    que se vio ni, si otra ficha vigente del negocio tiene el mismo, ninguno de los dos: esa decisión (unir las
    fichas) es de la persona. Repetirlo da lo mismo.

    Cada intento sobre una ficha del negocio queda auditado, salga como salga. Si no se puede registrar, sube el error
    y no se entrega el resultado. Los errores de dominio salen con la constancia ya escrita: quien llama tiene que
    confirmar la transacción, no revertirla.
    """
    fila = await conn.fetchrow(c.SQL_DETALLE, tenant_id, cliente_id)
    if fila is None:
        raise ErrorClienteInexistente
    if fila["deleted_at"] is not None:
        await _anotar_comprobacion(conn, cliente_id, "ficha_anonimizada")
        raise ErrorClienteAnonimizado
    if fila["phone"] != visto:
        await _anotar_comprobacion(conn, cliente_id, "no_coincide")
        raise ErrorTelefonoCambiado
    if fila["telefono_confiable"]:
        await _anotar_comprobacion(conn, cliente_id, "ya_comprobado")
        return await _presentar(conn, tenant_id, fila)
    # El mismo bloqueo que las altas y ediciones de ese número: ninguna puede sumar otra ficha entre mirar y marcar.
    await conn.fetchval(c.SQL_BLOQUEO_ALTA, tenant_id, visto)
    otra = await conn.fetchval(c.SQL_DUPLICADO, tenant_id, visto, cliente_id)
    if otra is not None:
        nombre = await conn.fetchval(c.SQL_NOMBRE, tenant_id, otra) if puede_ver else None
        await _anotar_comprobacion(conn, cliente_id, "en_otra_ficha")
        raise ErrorClienteDuplicado(otra, nombre)
    marcado = await conn.fetchval(c.SQL_CONFIRMAR_TELEFONO, cliente_id, visto)
    if marcado:
        await registrar(conn, "customer_phone_confirmed", "end_customers", cliente_id)
    fila = await conn.fetchrow(c.SQL_DETALLE, tenant_id, cliente_id)
    if fila["deleted_at"] is not None:
        if not marcado:
            await _anotar_comprobacion(conn, cliente_id, "ficha_anonimizada")
        raise ErrorClienteAnonimizado
    if not marcado:
        if fila["phone"] != visto or not fila["telefono_confiable"]:
            await _anotar_comprobacion(conn, cliente_id, "no_coincide")
            raise ErrorTelefonoCambiado
        await _anotar_comprobacion(conn, cliente_id, "ya_comprobado")
    return await _presentar(conn, tenant_id, fila)


async def anonimizar(conn: Any, tenant_id: uuid.UUID, cliente_id: uuid.UUID) -> None:
    """Primera etapa del borrado, dentro de la transacción del endpoint (el permiso ya está verificado)."""
    # Inexistente y de otro tenant son indistinguibles (404): el filtro por tenant es explícito.
    if await conn.fetchval(c.SQL_EXISTE, tenant_id, cliente_id) is None:
        raise ErrorClienteInexistente
    try:
        await conn.execute(c.SQL_ANONIMIZAR, cliente_id)
    except Exception as e:
        if getattr(e, "sqlstate", None) == SQLSTATE_PRIVILEGIO_INSUFICIENTE:
            raise ErrorClienteInexistente from None
        raise


async def _exigir_que_las_notas_entren(
    conn: Any, tenant_id: uuid.UUID, principal_id: uuid.UUID, absorbida_id: uuid.UUID
) -> None:
    filas = await conn.fetch(c.SQL_NOTAS_PARA_UNIR, tenant_id, [principal_id, absorbida_id])
    notas = {f["notas"] for f in filas if f["notas"]}
    # Con un solo texto distinto no se concatena nada. El `+ 1` es el salto de línea que las separa.
    if len(notas) == 2 and sum(map(len, notas)) + 1 > c.MAX_LARGO_NOTAS:
        raise ErrorUnionNotasLargas


async def anticipar_union(
    conn: Any, tenant_id: uuid.UUID, principal_id: uuid.UUID, absorbida_id: uuid.UUID
) -> dict[str, Any]:
    """Con qué email quedaría la ficha al unirlas, sin cambiar nada (el permiso ya está verificado).

    `en_conflicto` avisa que la unión se va a rechazar (el mismo canal verificado con identificadores distintos, o el
    email verificado ya es de una tercera ficha); en ese caso `email` es null.
    """
    if principal_id == absorbida_id:
        raise ErrorUnionMismaFicha
    ids = [principal_id, absorbida_id]
    fichas = {f["id"]: f for f in await conn.fetch(c.SQL_FICHAS_PARA_UNIR, tenant_id, ids)}
    if len(fichas) != 2:
        raise ErrorClienteInexistente
    if any(f["deleted_at"] is not None for f in fichas.values()):
        raise ErrorUnionClienteAnonimizado
    canales = await conn.fetch(c.SQL_CANALES_VERIFICADOS, tenant_id, ids)
    de_queda = {(x["canal"], x["identificador"]) for x in canales if x["end_customer_id"] == principal_id}
    de_otra = {(x["canal"], x["identificador"]) for x in canales if x["end_customer_id"] == absorbida_id}
    conflicto = any(a == b and i != j for a, i in de_queda for b, j in de_otra)
    email = c.email_tras_unir(
        fichas[principal_id]["email"],
        fichas[absorbida_id]["email"],
        [x["identificador"] for x in canales if x["canal"] == "email"],
    )
    if not conflicto and email is not None:
        conflicto = await conn.fetchval(c.SQL_EMAIL_DE_UNA_TERCERA, tenant_id, email, ids) is not None
    return {"email": None if conflicto else email, "en_conflicto": conflicto}


async def unir(
    conn: Any,
    tenant_id: uuid.UUID,
    principal_id: uuid.UUID,
    absorbida_id: uuid.UUID,
    email_mostrado: str | None,
    *,
    puede_ver: bool,
) -> dict[str, Any]:
    """Une dos fichas de la misma persona dentro de la transacción del endpoint (el permiso ya está verificado).

    La ficha `principal_id` queda; la `absorbida_id` se anonimiza. El trabajo es de la función de la base, que bloquea
    las dos filas en un orden fijo, valida contra el tenant del contexto y audita en la misma transacción; acá solo se
    traducen sus errores. Una ficha de otro tenant, una inexistente y un contexto sin tenant son indistinguibles.

    La función junta las notas de las dos (una debajo de la otra, salvo que sean iguales) y recorta lo que pase del
    máximo. Para no perder texto en silencio, si no entran no se une: `ErrorUnionNotasLargas`, y el negocio las acorta.

    El email con el que queda la ficha tiene que ser `email_mostrado` (null: ninguno), sin distinguir mayúsculas. Se
    compara ya unidas, con las filas bloqueadas; si no coincide es `ErrorEmailCambiado` y el que llama revierte la
    transacción. Solo se compara con `puede_ver`: sin ese permiso no se mostró ningún email, y el rechazo serviría para
    adivinarlo.
    """
    if principal_id == absorbida_id:
        raise ErrorUnionMismaFicha
    await _exigir_que_las_notas_entren(conn, tenant_id, principal_id, absorbida_id)
    try:
        movido = c.a_json(await conn.fetchval(c.SQL_UNIR, principal_id, absorbida_id))
    except Exception as e:
        sqlstate = getattr(e, "sqlstate", None)
        if sqlstate in (c.UNION_FICHA_INEXISTENTE, SQLSTATE_PRIVILEGIO_INSUFICIENTE):
            raise ErrorClienteInexistente from None
        if sqlstate == c.UNION_FICHA_ANONIMIZADA:
            raise ErrorUnionClienteAnonimizado from None
        if sqlstate == c.UNION_CANAL_EN_CONFLICTO:
            raise ErrorCanalEnConflicto from None
        if sqlstate == c.UNION_MISMA_FICHA:
            raise ErrorUnionMismaFicha from None
        raise
    ficha = await detalle(conn, tenant_id, principal_id)
    if puede_ver and (ficha["email"] or "").lower() != (email_mostrado or "").lower():
        raise ErrorEmailCambiado
    return {"cliente": ficha, "absorbida_id": str(absorbida_id), **movido}


async def limpiar_calendario(
    pool: Any, sesion: SesionDashboard, cliente_id: uuid.UUID, fabrica: FabricaCalendario
) -> dict[str, Any]:
    """Segunda etapa del borrado: limpia Google Calendar y audita lo que no se pudo. Nunca lanza.

    Cuatro pasos, ninguno con una conexión tomada durante la espera a Google: (1) transacción corta que lee los eventos
    a limpiar, (2) llamadas a Google sin transacción (el servicio lee la base con transacciones cortas propias),
    (3) transacción corta que registra `calendar_scrub_failed` por cada evento no limpiado, si hubo alguno, y
    (4) otra que cierra con `calendar_cerrar_limpiados` las limpiezas pendientes de los que se limpiaron, si hubo.
    """
    try:
        async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
            filas = await conn.fetch(c.SQL_TARGETS, sesion.tenant_id, cliente_id)
        pares = [(f["integration_id"], f["google_calendar_event_id"]) for f in filas if f["integration_id"] is not None]
        fallidos = [
            EventoNoLimpiado(None, f["google_calendar_event_id"], MOTIVO_SIN_INTEGRACION)  # type: ignore[arg-type]  # sin integración: integration_id es None
            for f in filas
            if f["integration_id"] is None
        ]
        if pares:
            try:
                abrir_tx = lambda: tenant_tx(pool, sesion.tenant_id, sesion.user_id)  # noqa: E731
                async with fabrica(ConexionBajoDemanda(abrir_tx)) as servicio:
                    fallidos.extend(await servicio.anonimizar_eventos(pares, TEXTO_EVENTO_ANONIMIZADO))
            except ErrorConfiguracionCalendar:
                fallidos.extend(EventoNoLimpiado(integ, evento, MOTIVO_CONFIGURACION) for integ, evento in pares)
            except Exception as exc:
                _log.error("calendar_scrub_inesperado", extra={"error": type(exc).__name__})
                fallidos.extend(EventoNoLimpiado(integ, evento, MOTIVO_INESPERADO) for integ, evento in pares)
        if fallidos:
            async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
                for f in fallidos:
                    # Metadata sin PII: el id del evento de Google, el motivo y la conexión si se conoce (sin ella, no
                    # se podría cerrar la de un id que el turno ya no guarda).
                    conexion = {} if f.integration_id is None else {"integration_id": str(f.integration_id)}
                    await registrar(
                        conn,
                        "calendar_scrub_failed",
                        "end_customers",
                        cliente_id,
                        {"event_id": f.event_id, "motivo": f.motivo, **conexion},
                    )
        no = {(f.integration_id, f.event_id) for f in fallidos}
        limpios = [par for par in pares if par not in no]
        if limpios:
            # Lo que se limpió ahora no queda como limpieza pendiente.
            async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
                await conn.execute(
                    c.SQL_CERRAR_LIMPIADOS, sesion.tenant_id, [i for i, _ in limpios], [e for _, e in limpios]
                )
    except Exception as exc:
        # El borrado ya está confirmado: se informa que la etapa de calendario no terminó, sin lanzar.
        _log.error("calendar_scrub_etapa_fallida", extra={"error": type(exc).__name__})
        return {"estado": "error", "eventos": None, "no_limpiados": None}
    return {"estado": "ok", "eventos": len(filas), "no_limpiados": len(fallidos)}
