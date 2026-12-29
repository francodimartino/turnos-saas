"""Alertas de comportamiento de ataque, calculadas sobre los eventos de seguridad (ARCHITECTURE.md §6.3).

`emitir_evento_seguridad` le pasa cada evento válido a `observar`. El detector cuenta hechos por clave en ventanas
deslizantes y, cuando una clave llega al umbral, manda una alerta a Sentry (nivel `warning`). No deja un log propio,
para no alterar los logs de un pedido. Las reglas:

  accesos_denegados            `UMBRAL_ACCESOS_DENEGADOS` `acceso_denegado` de un mismo actor, o de una misma IP, en la
                               ventana (el actor y la IP se cuentan por separado y dentro de un negocio)
  lectura_masiva_de_clientes   un actor que mira `UMBRAL_CLIENTES_DISTINTOS` fichas de clientes distintas
  pico_pedidos_codigo          `UMBRAL_PEDIDOS_CODIGO` pedidos de código en un negocio
  pico_rechazos_turnstile      `UMBRAL_RECHAZOS_TURNSTILE` captchas rechazados en un negocio (o en la plataforma)
  cambio_permisos_owner        cada vez que se otorga o se revoca el rol de owner
  rafaga_fallos_login          `UMBRAL_FALLOS_LOGIN` `login_fallido` de una misma cuenta (seudónimo del email o usuario)
  rafaga_fallos_mfa            `UMBRAL_FALLOS_MFA` `mfa_fallido` de un mismo usuario
  login_admin                  cada ingreso de quien administra la plataforma (un `login_ok` sin negocio)

Los umbrales son generosos a propósito (un negocio chico no los toca) y viven acá, en un solo lugar.

Cuidados:
  * Sin datos personales: la alerta lleva solo el nombre, el negocio (uuid), el seudónimo del actor o de la IP, la
    cantidad y el umbral. Nunca un email, una IP ni un teléfono.
  * Sin crecer sin límite: cada ventana guarda a lo sumo `umbral` marcas de tiempo, las claves vencidas se descartan y
    hay un tope de claves vivas (`MAX_CLAVES`); al llegar al tope se descartan primero las vencidas y después las más
    viejas. Tras una alerta la ventana de esa clave se vacía: la próxima alerta pide otro umbral completo.
  * Aislamiento entre negocios: toda clave lleva el `tenant_id`; un pico en un negocio no suma ni tapa el de otro. El
    detector no guarda nada en la base (todo vive en la memoria del proceso), así que ese aislamiento se prueba en
    memoria, por `tenant_id`, y no con roles de base.
  * Umbrales configurables: `DetectorDeAlertas(umbrales=Umbrales(...))` los recibe por parámetro; las constantes de
    arriba son los valores por defecto y no hay variables de entorno.
  * Ingresos de la plataforma: un `login_ok` sin negocio solo se toma como ingreso del administrador de la plataforma
    si el detector se creó con `alertar_ingresos_plataforma=True`, y eso lo hace únicamente el admin-backend al armar
    su app. En cualquier otro servicio la regla está apagada: un evento sin `tenant_id` no da falsas alertas.
  * Nunca rompe a quien emite: `observar` captura cualquier error y lo deja como aviso.
"""

import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import sentry_sdk

_log = logging.getLogger("turnos_observabilidad.alertas")

VENTANA_SEG = 600  # 10 minutos
UMBRAL_ACCESOS_DENEGADOS = 30
UMBRAL_CLIENTES_DISTINTOS = 100
UMBRAL_PEDIDOS_CODIGO = 60
UMBRAL_RECHAZOS_TURNSTILE = 30
UMBRAL_CAMBIOS_DUENO = 1
UMBRAL_INGRESOS_PLATAFORMA = 1
UMBRAL_FALLOS_LOGIN = 10
UMBRAL_FALLOS_MFA = 5
MAX_CLAVES = 10_000

ACCESOS_DENEGADOS = "accesos_denegados"
LECTURA_MASIVA_DE_CLIENTES = "lectura_masiva_de_clientes"
PICO_PEDIDOS_CODIGO = "pico_pedidos_codigo"
PICO_RECHAZOS_TURNSTILE = "pico_rechazos_turnstile"
CAMBIO_PERMISOS_DUENO = "cambio_permisos_owner"
INGRESO_PLATAFORMA = "login_admin"
RAFAGA_FALLOS_LOGIN = "rafaga_fallos_login"
RAFAGA_FALLOS_MFA = "rafaga_fallos_mfa"

MOTIVOS_DUENO = frozenset({"owner_otorgado", "owner_revocado"})
MOTIVO_TURNSTILE_RECHAZADO = "turnstile_invalido"

Alerta = dict[str, Any]
Notificador = Callable[[Alerta], None]


def notificar_a_sentry(alerta: Alerta) -> None:
    """Destino por defecto: un mensaje de Sentry con las etiquetas de la alerta (todas ids o números)."""
    with sentry_sdk.new_scope() as scope:
        for clave, valor in alerta.items():
            scope.set_tag(clave, str(valor))
        sentry_sdk.capture_message(f"alerta_seguridad:{alerta['alerta']}", level="warning")


class _Ventanas:
    """Marcas de tiempo por clave, acotadas: a lo sumo `maximo` claves y `umbral` marcas por clave."""

    def __init__(self, umbral: int, maximo: int) -> None:
        self._umbral = umbral
        self._maximo = maximo
        self._claves: OrderedDict[Any, deque[tuple[float, Any]]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._claves)

    def _vencidas(self, ahora: float) -> None:
        corte = ahora - VENTANA_SEG
        for clave in [k for k, marcas in self._claves.items() if not marcas or marcas[-1][0] <= corte]:
            del self._claves[clave]

    def agregar(self, clave: Any, ahora: float, valor: Any = None) -> int:
        """Anota un hecho y devuelve cuántos distintos (por `valor`) hay en la ventana de esa clave."""
        corte = ahora - VENTANA_SEG
        marcas = self._claves.get(clave)
        if marcas is None:
            if len(self._claves) >= self._maximo:
                self._vencidas(ahora)
                while len(self._claves) >= self._maximo:
                    self._claves.popitem(last=False)
            marcas = self._claves[clave] = deque()
        else:
            self._claves.move_to_end(clave)
        while marcas and marcas[0][0] <= corte:
            marcas.popleft()
        if valor is not None:
            for i, (_, visto) in enumerate(marcas):
                if visto == valor:
                    del marcas[i]
                    break
        marcas.append((ahora, valor))
        while len(marcas) > self._umbral:
            marcas.popleft()
        return len(marcas)

    def vaciar(self, clave: Any) -> None:
        self._claves.pop(clave, None)


@dataclass(frozen=True)
class Umbrales:
    """Los umbrales de cada regla; por defecto, las constantes del módulo."""

    accesos_denegados: int = UMBRAL_ACCESOS_DENEGADOS
    clientes_distintos: int = UMBRAL_CLIENTES_DISTINTOS
    pedidos_codigo: int = UMBRAL_PEDIDOS_CODIGO
    rechazos_turnstile: int = UMBRAL_RECHAZOS_TURNSTILE
    cambios_dueno: int = UMBRAL_CAMBIOS_DUENO
    ingresos_plataforma: int = UMBRAL_INGRESOS_PLATAFORMA
    fallos_login: int = UMBRAL_FALLOS_LOGIN
    fallos_mfa: int = UMBRAL_FALLOS_MFA

    def __post_init__(self) -> None:
        for nombre, valor in vars(self).items():
            if not isinstance(valor, int) or isinstance(valor, bool) or valor < 1:
                raise ValueError(f"umbral_invalido:{nombre}")


class DetectorDeAlertas:
    """El detector. Una instancia por proceso (`observar` usa la global); los tests crean la suya con su reloj."""

    def __init__(
        self,
        *,
        notificador: Notificador = notificar_a_sentry,
        reloj: Callable[[], float] = time.monotonic,
        max_claves: int = MAX_CLAVES,
        umbrales: Umbrales | None = None,
        alertar_ingresos_plataforma: bool = False,
    ) -> None:
        self.umbrales = umbrales if umbrales is not None else Umbrales()
        self.alertar_ingresos_plataforma = alertar_ingresos_plataforma
        self._notificador = notificador
        self._reloj = reloj
        self._candado = threading.Lock()
        self._max_claves = max_claves
        self._por_regla: dict[str, tuple[int, _Ventanas]] = {}

    def _regla(self, nombre: str, umbral: int) -> _Ventanas:
        regla = self._por_regla.get(nombre)
        if regla is None or regla[0] != umbral:
            regla = self._por_regla[nombre] = (umbral, _Ventanas(umbral, self._max_claves))
        return regla[1]

    def claves_vivas(self) -> int:
        with self._candado:
            return sum(len(v) for _, v in self._por_regla.values())

    def _contar(
        self, alertas: list[Alerta], nombre: str, umbral: int, clave: tuple, tenant: str | None, ahora: float,
        *, valor: Any = None, quien: str | None = None, ip: str | None = None,
    ) -> None:  # fmt: skip
        ventanas = self._regla(nombre, umbral)
        if ventanas.agregar(clave, ahora, valor) >= umbral:
            ventanas.vaciar(clave)
            alerta: Alerta = {"alerta": nombre, "tenant_id": tenant, "cantidad": umbral, "umbral": umbral}
            alerta["ventana_seg"] = VENTANA_SEG
            if quien is not None:
                alerta["actor_id"] = quien
            if ip is not None:
                alerta["huella_ip"] = ip
            alertas.append(alerta)

    def observar(self, evento: Mapping[str, Any]) -> list[Alerta]:
        """Cuenta el evento y devuelve (y notifica) las alertas que dispara. Nunca levanta."""
        try:
            alertas = self._evaluar(evento)
        except Exception as error:  # noqa: BLE001 - el detector nunca rompe a quien emite
            _log.warning("alerta_descartada", extra={"error_tipo": type(error).__name__})
            return []
        for alerta in alertas:
            try:
                self._notificador(alerta)
            except Exception as error:  # noqa: BLE001 - Sentry caído no puede romper un pedido
                _log.warning("alerta_sin_notificar", extra={"error_tipo": type(error).__name__})
        return alertas

    def _evaluar(self, evento: Mapping[str, Any]) -> list[Alerta]:
        tipo = evento.get("evento")
        tenant = evento.get("tenant_id")
        actor = evento.get("actor_id")
        ip = evento.get("huella_ip")
        motivo = evento.get("motivo")
        alertas: list[Alerta] = []
        with self._candado:
            ahora = self._reloj()
            u = self.umbrales

            def contar(nombre: str, umbral: int, clave: tuple, **datos: Any) -> None:
                self._contar(alertas, nombre, umbral, clave, tenant, ahora, **datos)

            if tipo == "acceso_denegado":
                if actor:
                    contar(ACCESOS_DENEGADOS, u.accesos_denegados, ("actor", tenant, actor), quien=actor)
                if ip:
                    contar(ACCESOS_DENEGADOS, u.accesos_denegados, ("ip", tenant, ip), ip=ip)
            elif tipo == "lectura_cliente" and actor and evento.get("recurso"):
                contar(
                    LECTURA_MASIVA_DE_CLIENTES,
                    u.clientes_distintos,
                    (tenant, actor),
                    valor=evento["recurso"],
                    quien=actor,
                )
            elif tipo == "pedido_codigo":
                contar(PICO_PEDIDOS_CODIGO, u.pedidos_codigo, (tenant,))
            elif tipo == "login_fallido" and motivo == MOTIVO_TURNSTILE_RECHAZADO:
                contar(PICO_RECHAZOS_TURNSTILE, u.rechazos_turnstile, (tenant,))
            elif tipo == "login_fallido" and actor:
                contar(RAFAGA_FALLOS_LOGIN, u.fallos_login, ("login", tenant, actor), quien=actor)
            elif tipo == "mfa_fallido" and actor:
                contar(RAFAGA_FALLOS_MFA, u.fallos_mfa, ("mfa", tenant, actor), quien=actor)
            elif tipo == "cambio_permisos" and motivo in MOTIVOS_DUENO:
                contar(CAMBIO_PERMISOS_DUENO, u.cambios_dueno, (tenant, actor), quien=actor)
            elif tipo == "login_ok" and tenant is None and self.alertar_ingresos_plataforma:
                contar(INGRESO_PLATAFORMA, u.ingresos_plataforma, (actor,), quien=actor)
        return alertas


_detector = DetectorDeAlertas()


def configurar_detector(detector: DetectorDeAlertas) -> DetectorDeAlertas:
    """Reemplaza el detector del proceso (un test, o un servicio con otro destino) y devuelve el anterior."""
    global _detector
    anterior, _detector = _detector, detector
    return anterior


def detector_actual() -> DetectorDeAlertas:
    return _detector


def observar(evento: Mapping[str, Any]) -> list[Alerta]:
    return _detector.observar(evento)
