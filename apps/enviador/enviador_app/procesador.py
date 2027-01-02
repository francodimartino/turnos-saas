"""Procesa una fila reclamada del outbox: resuelve sus destinatarios y envía por cada canal (ARCHITECTURE.md §6.4).

Una fila del cliente se envía a todos los canales verificados de la persona (Telegram y email); una del negocio, al
personal que el negocio configuró (email). Cada canal es independiente: uno que falla no impide los demás ni repite el
que ya salió. Antes de enviar se consultan las entregas ya registradas de la fila (`entregado`) y cada canal enviado
se registra con `registrar_entrega_reclamada` justo después de salir, no al final de la fila: si el proceso muere a
mitad de fila, el reintento solo repite lo que no quedó registrado.

Token del reclamo: `claim_notification_outbox` suma uno a `attempts` en cada reclamo y lo devuelve. Cada cierre
(`cerrar_outbox_reclamado`) y cada registro de un canal (`registrar_entrega_reclamada`) lo lleva, y la base solo escribe
si la fila sigue `pending` y ese número es el vigente: una instancia que perdió el arriendo no cierra ni reprograma la
fila que otra reclamó después. Excepción deliberada: un `sent` se registra aunque el token sea viejo (solo evita que la
instancia vigente reenvíe ese canal; no cambia el estado de la fila); un `failed` no. Un registro que la base rechaza
se loguea (`entrega_no_registrada`). Límite: la instancia vencida no puede cortar los envíos que ya tiene en curso, así
que, si la vigente alcanza a enviar el mismo canal antes de que aquella registre, el aviso puede salir dos veces
(Telegram no tiene idempotencia). Los cierres `sent` y `pending` de una fila de Calendar pasan por el mismo cierre y
sí lo usan; el cierre `failed` (`registrar_fallo_calendar`, también desde `cerrar_agotada`) y el guardado del evento
(`guardar_evento_calendar`) llevan el mismo token.

Motivo del rechazo: solo el aviso `turno_rechazado` lo lleva. No viaja en `params`: se lee al enviar con
`motivo_rechazo_outbox`.

Cierre de la fila (varios canales por fila):
- todos los canales salieron: `sent`;
- algún canal falló por una causa transitoria (red, timeout, 429, 5xx, plazo agotado) y quedan reclamos
  (`max_intentos`): `pending`, con la espera del arriendo (`reintento_seg`); lo ya entregado no
  se repite, y un canal con fallo permanente (un 4xx distinto de 429, token revocado, sin integración) tampoco: su
  `failed` en `entregas` lo excluye de las pasadas siguientes (`consultar_entregas_outbox`);
- sin reclamos disponibles, o solo con fallos permanentes: `sent` si al menos un canal entregó (el canal que falló
  queda `failed` en `entregas` y, en avisos al cliente, en `notifications_log`), `failed` si ninguno entregó
  (visible en el panel);
- `params` que no cumplen el esquema (`turnos_negocio.parametros_aviso`): `failed` con `payload_invalido` en la primera
  pasada, antes de leer nada y sin reintentos; la cola sigue con las demás filas;
- sin a quién avisar (turno inexistente, tenant inactivo, ficha anonimizada, sin canal verificado ni email del
  negocio, plantilla desconocida): `failed` con el motivo, sin contar como fallo del servicio;
- una fila de sincronización con Google Calendar no envía nada: la atiende `SincronizadorCalendario` (un solo "canal"
  `calendar`, su resultado también queda en `entregas`) y sigue el mismo cierre: `sent` si el calendario quedó al día
  (o el profesional no conectó Calendar), `pending` con espera creciente si Google falló de forma transitoria, y
  `failed` visible (`audit_log`: `calendar_sync_failed`, más `calendar_scrub_failed` si un evento que había que borrar
  quedó en Google) al agotar los reclamos o ante un rechazo permanente.

Cortes (plazo de la fila, apagado): todo el envío de una fila tiene un tope (`plazo_fila_seg`, que `Config` exige mayor
que el peor caso de un canal con sus reintentos) y los envíos de todas las filas de un lote comparten un tope de
llamadas externas simultáneas (`concurrencia_envios`). Al cortar un canal:
- si el proveedor ya aceptó el mensaje (aunque la escritura de `sent` en el log se haya interrumpido), el canal queda
  `sent` en `entregas` y en `notifications_log`: no se reenvía;
- si no, queda `failed` con el código `plazo` en las dos (nunca `pending`) y cuenta como fallo transitorio;
- si ni siquiera había empezado (esperaba su cupo de envío o la lectura del token) no deja rastro, salvo en el último
  reclamo, donde no hay pasada siguiente: ahí queda `failed` con el código `plazo`.
Las escrituras que dejan constancia (el intento en `notifications_log` y la entrega en `entregas`) no se interrumpen a
la mitad: terminan o vencen su propio plazo (`plazo_registro_seg`) y la transacción se deshace. Un segundo corte
mientras un canal espera ese cierre no lo suelta: se espera hasta el final antes de leer las entregas o cerrar la
fila. La limpieza de los canales que no llegaron a empezar (último reclamo) se hace en paralelo y con un tope total
de dos plazos de registro, para no pasarse del margen de cierre del bucle.
Si el proveedor aceptó el mensaje pero la escritura de `sent` en `notifications_log` venció su plazo sin que cortaran,
se vuelve a escribir al terminar el envío: el log no queda `pending` de un mensaje que salió.

Las llamadas externas van fuera de toda transacción: cada operación de base (resolver, leer el token, registrar el
envío, registrar la entrega, cerrar) abre y cierra la suya con el contexto de tenant de la fila. Nada de lo que se
loguea o se reporta lleva email, texto, token ni identificador de canal: solo ids internos, el canal y un motivo.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from platform_calendar import ConfigGoogle
from platform_notifications import (
    BotAdapter,
    CanalVigilado,
    EnvioPedido,
    ErrorCredencial,
    ErrorEnvio,
    ObservadorDeIntentos,
    RegistradorFuncion,
    RegistradorIntentos,
    SinRegistro,
    adapter_telegram_del_tenant,
    enviar_con_reintentos,
)
from platform_secrets import crear_almacen
from platform_tenancy import tenant_tx
from turnos_dominio.cambios import REGLA_PLAZO_CANCELACION
from turnos_dominio.limites import interpretar
from turnos_dominio.lista_espera import generar_clave_de_enlace, huella_de_clave_de_enlace
from turnos_negocio import (
    ASUNTO_TURNOS_CANCELADOS,
    PLANTILLA_SINCRONIZACION_CALENDARIO,
    PLANTILLA_TURNO_CANCELADO,
    PLANTILLA_TURNO_REASIGNADO,
    PLANTILLA_TURNO_RECHAZADO,
    ParametrosDeAvisoInvalidos,
    TurnosCanceladosInvalidos,
    asunto_aviso_turno,
    asunto_con_negocio,
    asunto_reasignacion,
    email_reasignacion,
    mensaje_aviso_turno,
    mensaje_reasignacion,
    mensaje_turnos_cancelados,
    turnos_de_params,
    validar_parametros_del_aviso,
)

from enviador_app.calendario import MOTIVO_INESPERADO, FalloCalendario, SincronizadorCalendario
from enviador_app.canales import (
    CANAL_CALENDARIO,
    CANAL_EMAIL,
    CANAL_TELEGRAM,
    CANALES_ENVIABLES,
    AdaptadorEmail,
    ClienteDeEmail,
    clave_de_envio,
)
from enviador_app.config import PLAZO_CALENDARIO_SEG
from enviador_app.espera import esperar_hasta_el_final

log = logging.getLogger("enviador_app.procesador")


def _nombre_de_negocio(turno: Any) -> str | None:
    """El nombre del negocio de la fila, sin espacios sobrantes, o `None` si falta, viene nulo o queda vacío: el aviso
    sale igual con el texto neutro ("el negocio") y sin nombre en el asunto."""
    try:
        crudo = turno["negocio_nombre"]
    except (KeyError, IndexError):
        return None
    if not isinstance(crudo, str):
        return None
    return " ".join(crudo.split()) or None


# Cierre y registro de entregas con el token del reclamo: el `attempts` de la fila que devolvió el reclamo.
# Si otra instancia la reclamó después, la base no escribe y devuelve `false`.
_SQL_CERRAR = "select public.cerrar_outbox_reclamado($1, $2, $3, $4, $5)"
_SQL_REGISTRAR_ENTREGA = "select public.registrar_entrega_reclamada($1, $2, $3, $4, $5)"

# Tope de destinatarios de una fila. `notification_outbox.entregas` tiene un CHECK de 16000 caracteres y cada
# destinatario ocupa su clave (hasta 45) más su resultado (hasta unos 150 con el código corto de error): 100 caben con
# margen. Los que excedan el tope no se envían ni se registran: se reporta.
MAX_DESTINATARIOS_POR_FILA = 100
MAX_CODIGO_ERROR = 24  # los motivos de Calendar (`calendario.MOTIVO_*`) entran enteros
# Primera espera antes de reintentar una sincronización con Calendar que falló de forma transitoria: crece por 4 en cada
# reclamo (30 s, 2 min, 8 min...) y nunca pasa de `reintento_seg`.
ESPERA_CALENDARIO_INICIAL_SEG = 30
# Limpieza de los canales cortados en el último reclamo: cuántos se escriben a la vez y cuántos plazos de registro dura
# todo el conjunto como máximo.
LIMPIEZA_SIMULTANEA = 10
TOPE_LIMPIEZA_PLAZOS = 2
FACTOR_ESPERA_CALENDARIO = 4
Reportar = Callable[..., None]


UTC = timezone.utc  # noqa: UP017


@dataclass(frozen=True)
class _Reasignacion:
    """El aviso de cambio de persona: el email y Telegram no dicen exactamente lo mismo."""

    asunto: str
    email: str
    telegram: str


@dataclass(frozen=True)
class ResultadoCanal:
    """Qué pasó con un destinatario: `sent` o `failed`. `permanente`: reintentar no lo arregla."""

    canal: str
    clave: str
    estado: str
    motivo: str | None = None  # texto del proveedor (sin el mensaje enviado ni la dirección), para last_error
    codigo: str | None = None  # código corto del fallo, lo que se guarda en `entregas`
    permanente: bool = False
    registrada: bool = True  # la entrega quedó en `entregas`


@dataclass
class SalidaFila:
    """Qué pasó con una fila: `enviada`, `reprogramada`, `descartada` (sin a quién avisar), `cerrada` (otro proceso la
    cerró antes o el cierre falló) o `fallo`."""

    tipo: str
    motivo: str | None = None  # el texto que queda en `last_error` de la fila: puede traer el mensaje del proveedor
    canales: list[ResultadoCanal] = field(default_factory=list)

    @property
    def etiqueta(self) -> str | None:
        """Lo que se loguea y se reporta: los códigos cortos de los canales que fallaron (`telegram:http_403`) o el
        motivo fijo de un descarte. Nunca el texto del proveedor, que podría repetir datos del pedido."""
        fallidos = [f"{r.canal}:{r.codigo}" for r in self.canales if r.estado != "sent"]
        return ", ".join(fallidos) or self.motivo


@dataclass
class _CredencialTelegram:
    candado: asyncio.Lock = field(default_factory=asyncio.Lock)
    adapter: BotAdapter | None = None
    error: str | None = None  # motivo (sin secretos) si el tenant no tiene un bot utilizable


class CredencialesDelLote:
    """Un adapter de Telegram por tenant y por lote: las filas del mismo tenant comparten la lectura del token, y el
    lote siguiente lo vuelve a leer (una rotación del token se toma sin reiniciar el servicio)."""

    def __init__(self) -> None:
        self._por_tenant: dict[str, _CredencialTelegram] = {}

    def de(self, tenant: Any) -> _CredencialTelegram:
        return self._por_tenant.setdefault(str(tenant), _CredencialTelegram())


CODIGO_SIN_INTEGRACION = "sin_integracion"
CODIGO_PLAZO = "plazo"
MOTIVO_PAYLOAD_INVALIDO = "payload_invalido"
CODIGO_LECTURA_TOKEN = "lectura_token"  # noqa: S105 - código de un motivo, no una credencial
_CODIGO_HTTP_PERMANENTE = re.compile(r"http_4\d\d")


def _codigo_corto(error: ErrorEnvio | None) -> str:
    if error is None:
        return "interno"
    return f"http_{error.estado_http}" if error.estado_http is not None else "red"


def es_codigo_permanente(codigo: str | None) -> bool:
    """El código corto que queda en `entregas` dice si reintentar no sirve: un 4xx distinto de 429 (el destinatario
    bloqueó al bot, una dirección rechazada, un token revocado) o un negocio sin integración de Telegram."""
    if codigo is None:
        return False
    return codigo == CODIGO_SIN_INTEGRACION or (
        _CODIGO_HTTP_PERMANENTE.fullmatch(codigo) is not None and codigo != "http_429"
    )


class ProcesadorOutbox:
    def __init__(
        self,
        pool: Any,
        *,
        cliente_http: httpx.AsyncClient,
        cliente_email: ClienteDeEmail,
        base_url_telegram: str,
        backoff: Sequence[float],
        esperar: Callable[[float], Awaitable[None]],
        max_intentos: int,
        reintento_seg: int,
        reportar: Reportar,
        plazo_fila_seg: float = 300.0,
        concurrencia_envios: int = 10,
        plazo_registro_seg: float = 5.0,
        google: ConfigGoogle | None = None,
        plazo_calendario_seg: float = PLAZO_CALENDARIO_SEG,
        sincronizador: SincronizadorCalendario | None = None,
        origen_web: str | None = None,
    ) -> None:
        self._pool = pool
        self._origen_web = origen_web
        self._cliente_http = cliente_http
        self._cliente_email = cliente_email
        self._base_url_telegram = base_url_telegram
        self._backoff = backoff
        self._esperar = esperar
        self._max_intentos = max_intentos
        self._reintento_seg = reintento_seg
        self._reportar = reportar
        self._plazo_fila = plazo_fila_seg
        self._plazo_registro = plazo_registro_seg
        # Llamadas externas simultáneas de todo el lote: las filas se acotan por su cantidad, pero una fila puede
        # tener decenas de destinatarios y cada uno es un pedido a Telegram o a Resend.
        self._cupos_envio = asyncio.Semaphore(max(1, concurrencia_envios))
        self._sincronizador = sincronizador or SincronizadorCalendario(
            pool,
            google=google,
            cliente_http=cliente_http,
            plazo_llamada_seg=plazo_calendario_seg,
            plazo_registro_seg=plazo_registro_seg,
        )

    # --- Base de datos: una transacción corta por operación, con el contexto de tenant de la fila -----------------

    async def _leer(self, fila: Any) -> tuple[list[Any], dict[str, tuple[str, str | None]]]:
        """Destinatarios de la fila (`resolve_outbox_delivery`) y lo ya registrado en `entregas`, en una transacción."""
        async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
            destinos = list(await conn.fetch("select * from public.resolve_outbox_delivery($1)", fila["id"]))
            entregas = await conn.fetch("select * from public.consultar_entregas_outbox($1)", fila["id"])
        return destinos, {e["clave"]: (e["estado"], e["error"]) for e in entregas}

    async def _motivo_de_rechazo(self, fila: Any) -> str | None:
        """El motivo que escribió el negocio, solo para un aviso de rechazo. No viaja en el outbox: se lee al enviar."""
        if fila["template"] != PLANTILLA_TURNO_RECHAZADO:
            return None
        async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
            return await conn.fetchval("select public.motivo_rechazo_outbox($1)", fila["id"])

    async def _cerrar(self, fila: Any, status: str, motivo: str | None, reintento: int | None = None) -> bool:
        """Cierra o reprograma la fila sin propagar fallos. `False` si no se pudo, si ya no estaba `pending` o si otra
        instancia la reclamó después (la base compara el `attempts` que devolvió nuestro reclamo)."""
        try:
            async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
                return bool(await conn.fetchval(_SQL_CERRAR, fila["id"], fila["attempts"], status, motivo, reintento))
        except Exception as error:  # noqa: BLE001 - queda pending: otra instancia la retoma al vencer el arriendo
            log.warning("outbox_sin_cerrar", extra={"tenant_id": str(fila["tenant_id"]), "error": type(error).__name__})
            return False

    async def liberar(self, fila: Any) -> bool:
        """Devuelve la fila a `pending` para que otra instancia la tome enseguida (el apagado no la deja arrendada)."""
        return await self._cerrar(fila, "pending", "enviador_detenido", 0)

    async def cerrar_agotada(self, fila: Any) -> bool:
        """Cierre de una fila cuyo procesamiento cortó el bucle por plazo. En el último reclamo no hay otra pasada: se
        cierra según lo ya entregado (`sent` si algún canal salió, `failed` si ninguno), igual que la base al
        reclamarla de nuevo. Con reclamos disponibles no hace nada: la retoma otra pasada al vencer el arriendo."""
        if fila["attempts"] < self._max_intentos:
            return False
        try:
            async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
                entregas = await conn.fetch("select * from public.consultar_entregas_outbox($1)", fila["id"])
        except Exception as error:  # noqa: BLE001 - sin poder leer, queda pending y lo resuelve el reclamo de la base
            log.warning("outbox_sin_cerrar", extra={"tenant_id": str(fila["tenant_id"]), "error": type(error).__name__})
            return False
        salio_alguno = any(e["estado"] == "sent" for e in entregas)
        if fila["template"] == PLANTILLA_SINCRONIZACION_CALENDARIO and not salio_alguno:
            # se cierra y se registra en una sola función de la base: si no pudo, la fila queda `pending` y el reclamo
            # que la da de baja deja el mismo registro
            return await self._cerrar_calendario_fallida(fila, "plazo_agotado", None, inferir_evento=True)
        return await self._cerrar(fila, "sent" if salio_alguno else "failed", CODIGO_PLAZO)

    async def _registrar_entrega(self, fila: Any, clave: str, estado: str, codigo: str | None) -> bool:
        try:
            async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
                registrada = bool(
                    await conn.fetchval(_SQL_REGISTRAR_ENTREGA, fila["id"], fila["attempts"], clave, estado, codigo)
                )
            if not registrada:
                # la fila ya no es nuestra (otra instancia la reclamó y el resultado era un fallo), ya se cerró o el
                # canal ya figuraba entregado: queda constancia, porque un envío no registrado puede repetirse
                log.warning(
                    "entrega_no_registrada",
                    extra={
                        "tenant_id": str(fila["tenant_id"]),
                        "outbox_id": str(fila["id"]),
                        "estado": estado,
                        "intento": fila["attempts"],
                    },
                )
            return registrada
        except Exception as error:  # noqa: BLE001 - el envío ya ocurrió: el peor caso es un duplicado en el reintento
            log.warning(
                "entrega_sin_registrar",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "error": type(error).__name__,
                },
            )
            return False

    async def _adapter_telegram(self, tenant: Any, estado: _CredencialTelegram) -> tuple[BotAdapter | None, str | None]:
        async with estado.candado:
            if estado.adapter is None and estado.error is None:
                try:
                    async with tenant_tx(self._pool, tenant) as conn:  # solo para leer el token
                        estado.adapter = await adapter_telegram_del_tenant(
                            crear_almacen(conn), self._cliente_http, base_url=self._base_url_telegram
                        )
                except ErrorCredencial as error:
                    estado.error = type(error).__name__
            return estado.adapter, estado.error

    # --- Una fila --------------------------------------------------------------------------------------------------

    async def _descartar(self, fila: Any, motivo: str) -> SalidaFila:
        return SalidaFila("descartada" if await self._cerrar(fila, "failed", motivo) else "cerrada", motivo)

    async def _descartar_por_payload(self, fila: Any, invalido: ParametrosDeAvisoInvalidos) -> SalidaFila:
        """`params` que no cumplen el esquema: la fila va directo a `failed` (la cuarentena del outbox), sin gastar
        reintentos ni tocar a nadie, y la cola sigue. El motivo es fijo; el registro nombra campos, no valores."""
        log.error(
            "outbox_payload_invalido",
            extra={
                "tenant_id": str(fila["tenant_id"]),
                "outbox_id": str(fila["id"]),
                "motivo": MOTIVO_PAYLOAD_INVALIDO,
                "campos_invalidos": invalido.campos,
            },
        )
        self._reportar(
            "un aviso del outbox tiene un payload inválido", motivo=MOTIVO_PAYLOAD_INVALIDO, tenant_id=fila["tenant_id"]
        )
        return await self._descartar(fila, MOTIVO_PAYLOAD_INVALIDO)

    async def _texto_de_reasignacion(self, fila: Any, turno: Any, negocio: str | None) -> "_Reasignacion | None":
        """El aviso de cambio de persona con lo vigente ahora, o `None` si ya no hay nada que avisar. El enlace privado
        se crea acá: el token no queda guardado (solo su huella)."""
        token = generar_clave_de_enlace() if self._origen_web else None
        huella = huella_de_clave_de_enlace(token) if token else None
        async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
            datos = await conn.fetchrow("select * from public.reasignacion_de_outbox($1, $2)", fila["id"], huella)
        if datos is None or not datos["vigente"]:
            return None
        enlace = f"{self._origen_web}/{datos['slug']}/turno#{token}" if token and datos["slug"] else None
        if enlace is None:
            log.warning("aviso_sin_direccion_publica", extra={"outbox_id": str(fila["id"])})
        horas = interpretar(datos["plazo"], REGLA_PLAZO_CANCELACION)
        contenido = {
            "inicio": turno["starts_at"],
            "profesional": turno["professional_name"],
            "servicio": turno["service_name"],
            "cliente": datos["cliente"],
            "anterior": datos["anterior"],
            "anterior_activo": datos["anterior_activo"] is not False,
            "negocio": negocio,
            "enlace": enlace,
            "en_plazo": turno["starts_at"] - datetime.now(UTC) >= timedelta(hours=horas),
        }
        return _Reasignacion(
            asunto=asunto_reasignacion(
                inicio=turno["starts_at"], profesional=turno["professional_name"], negocio=negocio
            ),
            email=email_reasignacion(**contenido),
            telegram=mensaje_reasignacion(**contenido),
        )

    async def procesar(self, fila: Any, credenciales: CredencialesDelLote) -> SalidaFila:
        try:
            parametros = validar_parametros_del_aviso(fila)
        except ParametrosDeAvisoInvalidos as invalido:
            return await self._descartar_por_payload(fila, invalido)
        destinos, entregas = await self._leer(fila)
        if not destinos:
            return await self._descartar(fila, "turno_inexistente")  # sin turno, o la fila ya no estaba `pending`
        turno = destinos[0]
        if fila["template"] == PLANTILLA_SINCRONIZACION_CALENDARIO:
            # también para un negocio inactivo: un evento con el nombre de una persona se retira igual
            return await self._procesar_calendario(fila, turno)
        if not turno["tenant_active"]:
            return await self._descartar(fila, "tenant_inactivo")
        if turno["anonimizada"]:
            return await self._descartar(fila, "cliente_sin_destinatario")
        entregables = [d for d in destinos if d["channel"] in CANALES_ENVIABLES]
        if not entregables:
            return await self._descartar(fila, "sin_destinatarios")
        negocio = _nombre_de_negocio(turno)
        if negocio is None:
            log.warning(
                "negocio_sin_nombre",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "motivo": "negocio_sin_nombre",
                },
            )
        reasignado = fila["template"] == PLANTILLA_TURNO_REASIGNADO
        aviso_reasignacion = None
        if reasignado:
            aviso_reasignacion = await self._texto_de_reasignacion(fila, turno, negocio)
            if aviso_reasignacion is None:
                return await self._descartar(fila, "reasignacion_no_vigente")
        try:
            agrupados = turnos_de_params(parametros.servicios, parametros.turnos)
        except TurnosCanceladosInvalidos:
            return await self._descartar_por_payload(fila, ParametrosDeAvisoInvalidos(["turnos"]))
        if agrupados is not None and fila["template"] != PLANTILLA_TURNO_CANCELADO:
            return await self._descartar_por_payload(fila, ParametrosDeAvisoInvalidos(["turnos"]))
        if agrupados is not None:
            texto = mensaje_turnos_cancelados(agrupados)
        elif aviso_reasignacion is not None:
            texto = aviso_reasignacion.telegram
        else:
            individual = mensaje_aviso_turno(
                fila["template"],
                servicio=turno["service_name"],
                profesional=turno["professional_name"],
                inicio=parametros.inicio or turno["starts_at"],
                vence=turno["pending_expires_at"],
                negocio=negocio,
                motivo=await self._motivo_de_rechazo(fila),
            )
            if individual is None:
                return await self._descartar(fila, "plantilla_desconocida")
            texto = individual
        if len(entregables) > MAX_DESTINATARIOS_POR_FILA:
            self._reportar(
                "un aviso tiene más destinatarios de los que admite el registro de entregas",
                motivo="destinatarios_excedidos",
                tenant_id=fila["tenant_id"],
            )
            log.error(
                "destinatarios_excedidos",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "motivo": "destinatarios_excedidos",
                },
            )
            entregables = entregables[:MAX_DESTINATARIOS_POR_FILA]
        ya_entregados = [d for d in entregables if d["entregado"]]
        # un canal que ya falló de forma permanente no se reintenta nunca: su `failed` figura en `entregas`
        con_fallo_permanente = [
            d for d in entregables if not d["entregado"] and _fallo_permanente_registrado(entregas.get(d["clave"]))
        ]
        pendientes = [d for d in entregables if d not in ya_entregados and d not in con_fallo_permanente]
        # el nombre sale de `resolve_outbox_delivery`, que siempre devuelve el del negocio de la fila
        asunto_base = (
            ASUNTO_TURNOS_CANCELADOS
            if agrupados is not None and len(agrupados) > 1
            else asunto_aviso_turno(fila["template"]) or "Aviso de turno"
        )
        asunto = asunto_con_negocio(asunto_base, negocio)
        texto_de_email = texto
        if aviso_reasignacion is not None:  # su email tiene asunto y cuerpo propios
            asunto, texto_de_email = aviso_reasignacion.asunto, aviso_reasignacion.email
        resultados = await self._enviar_a_todos(fila, pendientes, texto, texto_de_email, asunto, credenciales)
        return await self._cerrar_fila(fila, resultados, len(ya_entregados), len(con_fallo_permanente))

    async def _enviar_a_todos(
        self,
        fila: Any,
        pendientes: list[Any],
        texto: str,
        texto_de_email: str,
        asunto: str,
        credenciales: CredencialesDelLote,
    ) -> list[ResultadoCanal]:
        """Todos los canales pendientes de la fila a la vez (acotados por el tope de envíos del lote) y dentro del
        plazo de la fila: lo que no terminó se corta y cuenta como un fallo transitorio (`plazo`).

        `bitacora` guarda, por canal, lo que ya se sabe de cada uno apenas se sabe (el envío aceptado o fallido), de
        modo que un canal cortado después de que el proveedor aceptó el mensaje figura `sent` y no se reenvía."""
        if not pendientes:
            return []
        bitacora: dict[str, ResultadoCanal] = {}
        tareas = {
            asyncio.ensure_future(
                self._enviar_canal(
                    fila,
                    d,
                    texto_de_email if d["channel"] == CANAL_EMAIL else texto,
                    asunto,
                    credenciales,
                    bitacora,
                )
            ): d
            for d in pendientes
        }
        try:
            _, sin_terminar = await asyncio.wait(tareas, timeout=self._plazo_fila)
        except asyncio.CancelledError:  # el bucle cortó la fila: ningún canal queda corriendo solo
            # cada canal cortado cierra lo suyo (su fila de `notifications_log` y su entrega) antes de que siga, y otro
            # corte mientras tanto no lo suelta
            await esperar_hasta_el_final(asyncio.ensure_future(self._cortar(fila, tareas, set(tareas), bitacora)))
            raise
        if sin_terminar:
            log.error(
                "outbox_fila_con_plazo_vencido",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "fallidos": len(sin_terminar),
                },
            )
            await esperar_hasta_el_final(asyncio.ensure_future(self._cortar(fila, tareas, sin_terminar, bitacora)))
        resultados = []
        for tarea, d in tareas.items():
            if tarea in sin_terminar or tarea.cancelled():
                resultados.append(
                    bitacora.get(d["clave"])
                    or ResultadoCanal(d["channel"], d["clave"], "failed", "plazo_agotado", CODIGO_PLAZO)
                )
            else:
                resultados.append(tarea.result())
        return resultados

    async def _cortar(
        self, fila: Any, tareas: dict[Any, Any], cortadas: set[Any], bitacora: dict[str, ResultadoCanal]
    ) -> None:
        """Corta los canales que no terminaron, espera a que cada uno cierre lo suyo y deja el rastro de los que ni
        siquiera habían empezado. Corre como una tarea propia: otro corte al que espera no lo interrumpe."""
        for tarea in cortadas:
            tarea.cancel()
        await asyncio.gather(*cortadas, return_exceptions=True)
        await self._dejar_rastro_de_los_cortados(fila, list(tareas.values()), bitacora)

    async def _dejar_rastro_de_los_cortados(
        self, fila: Any, destinos: list[Any], bitacora: dict[str, ResultadoCanal]
    ) -> None:
        """Un canal cortado mientras esperaba su cupo de envío o la lectura del token no escribió nada. Con reclamos
        disponibles no hace falta: la pasada siguiente lo envía. En el último reclamo no hay pasada siguiente: queda
        `failed` (`plazo`) en `entregas` y, en un aviso al cliente, en `notifications_log`.

        Se hace en paralelo (`LIMPIEZA_SIMULTANEA` a la vez) y con un tope total de `TOPE_LIMPIEZA_PLAZOS` plazos de
        registro: con decenas de destinatarios, uno tras otro se pasarían del margen que el bucle le deja a la fila
        para cerrar. Lo que no alcanzó a escribirse no deja rastro: figura `failed` (`plazo`) en el resultado de la
        fila, sin registrar."""
        if fila["attempts"] < self._max_intentos:
            return
        sin_rastro = [d for d in destinos if d["clave"] not in bitacora]
        if not sin_rastro:
            return
        cupos = asyncio.Semaphore(LIMPIEZA_SIMULTANEA)

        async def dejar_rastro(d: Any) -> None:
            async with cupos:
                await self._acotado(
                    self._observador(fila).registrar(
                        end_customer_id=fila["end_customer_id"],
                        channel=d["channel"],
                        template=fila["template"],
                        status="failed",
                        retry_count=0,
                        last_error="plazo_agotado",
                        notification_id=None,
                    )
                )
                registrada = await self._registrar_entrega_a_salvo(fila, d["clave"], "failed", CODIGO_PLAZO)
                bitacora[d["clave"]] = ResultadoCanal(
                    d["channel"], d["clave"], "failed", "plazo_agotado", CODIGO_PLAZO, registrada=registrada
                )

        tareas = [asyncio.ensure_future(dejar_rastro(d)) for d in sin_rastro]
        _, sin_terminar = await asyncio.wait(tareas, timeout=TOPE_LIMPIEZA_PLAZOS * self._plazo_registro)
        for tarea in sin_terminar:
            tarea.cancel()
        await asyncio.gather(*tareas, return_exceptions=True)

    async def _cerrar_fila(
        self, fila: Any, resultados: list[ResultadoCanal], ya_entregados: int, con_fallo_permanente: int
    ) -> SalidaFila:
        fallidos = [r for r in resultados if r.estado != "sent"]
        entrego_alguno = ya_entregados > 0 or len(fallidos) < len(resultados)
        transitorios = [r for r in fallidos if not r.permanente]
        motivo = "; ".join(f"{r.canal}: {r.motivo}" for r in fallidos)[:200]
        if not motivo and con_fallo_permanente:
            motivo = "canales_con_fallo_permanente"
        if transitorios and fila["attempts"] < self._max_intentos:
            cerrada = await self._cerrar(fila, "pending", motivo or None, self._reintento_seg)
            tipo = "reprogramada"
        elif entrego_alguno:
            cerrada = await self._cerrar(fila, "sent", motivo or None)
            tipo = "enviada"
        else:
            cerrada = await self._cerrar(fila, "failed", motivo or None)
            tipo = "fallo"
        if not cerrada:
            return SalidaFila("cerrada", motivo or None, resultados)
        return SalidaFila(tipo, motivo or None, resultados)

    # --- Sincronización con Google Calendar --------------------------------------------------------------------------

    async def _procesar_calendario(self, fila: Any, destino: Any) -> SalidaFila:
        """Deja el evento del turno como está el turno ahora (ver `calendario`) y cierra la fila."""
        exito = ResultadoCanal(CANAL_CALENDARIO, CANAL_CALENDARIO, "sent")
        if destino["entregado"]:
            # una pasada anterior ya lo dejó al día y murió antes de cerrar la fila: no se vuelve a hablar con Google
            cerrada = await self._cerrar(fila, "sent", None)
            return SalidaFila("enviada" if cerrada else "cerrada", None, [exito])
        try:
            resultado = await self._sincronizador.sincronizar(fila)
        except ParametrosDeAvisoInvalidos as invalido:
            return await self._descartar_por_payload(fila, invalido)
        except FalloCalendario as fallo:
            return await self._fallo_de_calendario(fila, fallo)
        except Exception as error:  # noqa: BLE001 - un error inesperado se trata como un fallo transitorio de Calendar
            log.error(
                "calendario_error_inesperado", extra={"outbox_id": str(fila["id"]), "error": type(error).__name__}
            )
            return await self._fallo_de_calendario(fila, FalloCalendario(MOTIVO_INESPERADO))
        if resultado.tipo == "sin_turno":
            return await self._descartar(fila, "turno_inexistente")
        if resultado.tipo == "reclamo_perdido":
            # otra instancia reclamó la fila: no se registra entrega ni se cierra nada, es de la otra
            return SalidaFila("cerrada", "reclamo_perdido")
        log.info(
            "calendario_sincronizado",
            extra={"tenant_id": str(fila["tenant_id"]), "outbox_id": str(fila["id"]), "resultado": resultado.tipo},
        )
        await self._registrar_entrega_a_salvo(fila, CANAL_CALENDARIO, "sent", None)
        cerrada = await self._cerrar(fila, "sent", None)
        return SalidaFila("enviada" if cerrada else "cerrada", None, [exito])

    def _espera_calendario(self, intentos: int) -> int:
        return min(
            self._reintento_seg, ESPERA_CALENDARIO_INICIAL_SEG * FACTOR_ESPERA_CALENDARIO ** max(0, intentos - 1)
        )

    async def _fallo_de_calendario(self, fila: Any, fallo: FalloCalendario) -> SalidaFila:
        """Un fallo transitorio con reclamos disponibles reprograma la fila con espera creciente; un rechazo
        permanente o el último reclamo la dejan `failed` y visible."""
        codigo = fallo.motivo[:MAX_CODIGO_ERROR]
        canal = ResultadoCanal(
            CANAL_CALENDARIO, CANAL_CALENDARIO, "failed", fallo.motivo, codigo, permanente=fallo.permanente
        )
        log.warning(
            "calendario_fallido",
            extra={"tenant_id": str(fila["tenant_id"]), "outbox_id": str(fila["id"]), "motivo": fallo.motivo},
        )
        if not fallo.permanente and fila["attempts"] < self._max_intentos:
            cerrada = await self._cerrar(fila, "pending", fallo.motivo, self._espera_calendario(fila["attempts"]))
            return SalidaFila("reprogramada" if cerrada else "cerrada", fallo.motivo, [canal])
        cerrada = await self._cerrar_calendario_fallida(fila, fallo.motivo, fallo.evento_a_limpiar)
        return SalidaFila("fallo" if cerrada else "cerrada", fallo.motivo, [canal])

    async def _cerrar_calendario_fallida(
        self, fila: Any, motivo: str, evento: str | None, *, inferir_evento: bool = False
    ) -> bool:
        """Cierra la fila `failed` y deja en `audit_log` que la sincronización no se pudo hacer (y el evento que pudo
        quedar en Google con el nombre de la persona), todo en una sola función de la base: una fila de Calendar no
        termina `failed` sin su registro. Si la escritura falla o vence su plazo no se cierra nada (la fila sigue
        `pending` y, al agotar los reclamos, la baja del reclamo deja el mismo registro). `False` si no se cerró."""

        async def escribir() -> bool:
            async with tenant_tx(self._pool, fila["tenant_id"]) as conn:
                return bool(
                    await conn.fetchval(
                        "select public.registrar_fallo_calendar($1, $2, $3, $4, $5)",
                        fila["id"],
                        fila["attempts"],  # el token del reclamo: si otra instancia reclamó la fila, la base no escribe
                        motivo,
                        evento,
                        inferir_evento,
                    )
                )

        try:
            return await asyncio.wait_for(escribir(), self._plazo_registro)
        except Exception as error:  # noqa: BLE001 - la fila queda pending: la retoma el reclamo
            log.warning(
                "calendario_fallo_sin_registrar",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "error": type(error).__name__,
                },
            )
            return False

    # --- Un canal --------------------------------------------------------------------------------------------------

    def _observador(self, fila: Any) -> ObservadorDeIntentos:
        """Registro de los intentos de un canal en `notifications_log` (un aviso al negocio no tiene ficha y no
        registra). Cada escritura es a prueba de cancelación y su fallo no impide el envío."""
        tenant, cliente = fila["tenant_id"], fila["end_customer_id"]
        registrador: RegistradorIntentos = (
            SinRegistro() if cliente is None else RegistradorFuncion(lambda: tenant_tx(self._pool, tenant))
        )
        return ObservadorDeIntentos(
            registrador, ante_fallo=_avisar_registro_fallido(tenant), plazo_registro=self._plazo_registro
        )

    async def _acotado(self, escritura: Awaitable[Any]) -> None:
        """Una escritura de limpieza (puede correr con la cancelación ya pedida): sin lanzar y con plazo propio."""
        try:
            await asyncio.wait_for(escritura, self._plazo_registro)
        except Exception as error:  # noqa: BLE001 - es una limpieza: no puede ocultar el corte ni colgar el apagado
            log.warning("registro_de_envio_fallido", extra={"error": type(error).__name__})

    async def _registrar_entrega_a_salvo(
        self,
        fila: Any,
        clave: str,
        estado: str,
        codigo: str | None,
        *,
        bitacora: dict[str, ResultadoCanal] | None = None,
        resultado: ResultadoCanal | None = None,
    ) -> bool:
        """`registrar_entrega_reclamada` que no se interrumpe a la mitad: si cancelan al que espera, la escritura
        termina o vence su plazo (`plazo_registro_seg`, y la transacción se deshace) antes de que siga la
        cancelación. Así un mensaje ya enviado no pierde su entrega. `False` si no se pudo escribir. Con `bitacora` y
        `resultado`, deja anotado en la bitácora si la entrega quedó registrada, también cuando la cancelación sigue su
        camino."""
        tarea = asyncio.ensure_future(
            asyncio.wait_for(self._registrar_entrega(fila, clave, estado, codigo), self._plazo_registro)
        )
        try:
            registrada = bool(await asyncio.shield(tarea))
        except asyncio.CancelledError:
            try:
                await esperar_hasta_el_final(tarea)  # otro corte mientras tanto no deja la escritura suelta
            finally:
                if bitacora is not None and resultado is not None and tarea.done():
                    escrita = not tarea.cancelled() and tarea.exception() is None and bool(tarea.result())
                    bitacora[clave] = replace(resultado, registrada=escrita)
            raise
        except Exception as error:  # noqa: BLE001 - plazo vencido: la entrega no quedó registrada
            log.warning(
                "entrega_sin_registrar",
                extra={
                    "tenant_id": str(fila["tenant_id"]),
                    "outbox_id": str(fila["id"]),
                    "error": type(error).__name__,
                },
            )
            registrada = False
        if bitacora is not None and resultado is not None:
            bitacora[clave] = replace(resultado, registrada=registrada)
        return registrada

    async def _enviar_canal(
        self,
        fila: Any,
        destino: Any,
        texto: str,
        asunto: str,
        credenciales: CredencialesDelLote,
        bitacora: dict[str, ResultadoCanal],
    ) -> ResultadoCanal:
        """Envía por un destinatario y registra su resultado. Solo lanza `CancelledError` (el plazo de la fila o el
        apagado): un error de un canal no rompe a los demás."""
        canal, clave = destino["channel"], destino["clave"]
        try:
            resultado = await self._intentar(fila, destino, texto, asunto, credenciales, bitacora)
        except Exception as error:  # noqa: BLE001 - un error inesperado de un canal no corta a los demás
            resultado = ResultadoCanal(
                canal, clave, "failed", f"error_inesperado: {type(error).__name__}", "interno", permanente=False
            )
        bitacora[clave] = replace(resultado, registrada=False)  # desde acá un corte no cambia lo que pasó con el canal
        registrada = await self._registrar_entrega_a_salvo(
            fila, clave, resultado.estado, resultado.codigo, bitacora=bitacora, resultado=resultado
        )
        resultado = replace(resultado, registrada=registrada)
        log.log(
            logging.INFO if resultado.estado == "sent" else logging.WARNING,
            "entrega_canal",
            extra={
                "tenant_id": str(fila["tenant_id"]),
                "outbox_id": str(fila["id"]),
                "canal": canal,
                "resultado": resultado.estado,
                "motivo": resultado.codigo,
            },
        )
        return resultado

    async def _intentar(
        self,
        fila: Any,
        destino: Any,
        texto: str,
        asunto: str,
        credenciales: CredencialesDelLote,
        bitacora: dict[str, ResultadoCanal],
    ) -> ResultadoCanal:
        canal, clave, tenant = destino["channel"], destino["clave"], fila["tenant_id"]
        cliente = fila["end_customer_id"]
        observador = self._observador(fila)
        adapter: BotAdapter
        if canal == CANAL_TELEGRAM:
            try:
                real, sin_bot = await self._adapter_telegram(tenant, credenciales.de(tenant))
            except Exception as fallo_base:  # noqa: BLE001 - la base falló al leer el token: transitorio, pero visible
                extra = {"tenant_id": str(tenant), "error": type(fallo_base).__name__}
                log.warning("lectura_de_token_fallida", extra=extra)
                await observador.registrar(
                    end_customer_id=cliente,
                    channel=canal,
                    template=fila["template"],
                    status="failed",
                    retry_count=0,
                    last_error=CODIGO_LECTURA_TOKEN,
                    notification_id=None,
                )
                return ResultadoCanal(canal, clave, "failed", CODIGO_LECTURA_TOKEN, CODIGO_LECTURA_TOKEN)
            if real is None:
                # sin bot utilizable no hay envío, pero el fallo tiene que verse en el panel (`notifications_log`)
                await observador.registrar(
                    end_customer_id=cliente,
                    channel=canal,
                    template=fila["template"],
                    status="failed",
                    retry_count=0,
                    last_error=sin_bot,
                    notification_id=None,
                )
                return ResultadoCanal(canal, clave, "failed", sin_bot, CODIGO_SIN_INTEGRACION, permanente=True)
            adapter = real
        else:
            adapter = AdaptadorEmail(self._cliente_email, asunto, clave_de_envio(fila["id"], clave))
        vigilado = CanalVigilado(adapter)
        pedido = EnvioPedido(cliente, destino["channel_user_id"], texto, template=fila["template"])
        async with self._cupos_envio:
            try:
                await enviar_con_reintentos(vigilado, observador, pedido, backoff=self._backoff, esperar=self._esperar)
            except asyncio.CancelledError:
                # Cortaron el envío (plazo de la fila o apagado). Si el proveedor ya aceptó el mensaje, la entrega y el
                # log quedan `sent`; si no, `failed` (transitorio): nunca `pending` ni un mensaje enviado como fallido.
                await esperar_hasta_el_final(
                    asyncio.ensure_future(self._cerrar_cortado(fila, destino, observador, bitacora))
                )
                raise
        if observador.estado == "sent":
            # si la escritura de `sent` venció su plazo sin que cortaran, el log quedó `pending` de un mensaje que salió
            await self._acotado(observador.confirmar_enviado())
            return ResultadoCanal(canal, clave, "sent")
        error = vigilado.ultimo_error
        return ResultadoCanal(
            canal,
            clave,
            "failed",
            (observador.ultimo_error or "envio_fallido")[:200],
            _codigo_corto(error)[:MAX_CODIGO_ERROR],
            permanente=error is not None and not error.reintentable,
        )

    async def _cerrar_cortado(
        self, fila: Any, destino: Any, observador: ObservadorDeIntentos, bitacora: dict[str, ResultadoCanal]
    ) -> None:
        canal, clave = destino["channel"], destino["clave"]
        if observador.aceptado:
            await self._acotado(observador.confirmar_enviado())
            resultado = ResultadoCanal(canal, clave, "sent")
            estado, codigo = "sent", None
        elif observador.estado is not None:  # hay un intento `pending` en el log
            await self._acotado(observador.cerrar_fallido("plazo_agotado"))
            resultado = ResultadoCanal(canal, clave, "failed", "plazo_agotado", CODIGO_PLAZO)
            estado, codigo = "failed", CODIGO_PLAZO
        else:  # ni siquiera llegó a empezar: sin rastro (`_dejar_rastro_de_los_cortados` decide si hace falta)
            return
        bitacora[clave] = replace(resultado, registrada=False)
        await self._registrar_entrega_a_salvo(fila, clave, estado, codigo, bitacora=bitacora, resultado=resultado)


def _fallo_permanente_registrado(entrega: tuple[str, str | None] | None) -> bool:
    return entrega is not None and entrega[0] == "failed" and es_codigo_permanente(entrega[1])


def _avisar_registro_fallido(tenant: Any) -> Callable[[Exception, dict], None]:
    def avisar(error: Exception, datos: dict) -> None:
        log.warning(
            "registro_de_envio_fallido",
            extra={"tenant_id": str(tenant), "canal": datos["channel"], "error": type(error).__name__},
        )

    return avisar
