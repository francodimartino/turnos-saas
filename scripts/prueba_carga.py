"""Prueba de carga repetible contra el entorno local (`python scripts/local.py up`).

Uso (desde la raíz del repo; necesita las dependencias de desarrollo, ver docs/local.md):
    python scripts/prueba_carga.py
    python scripts/prueba_carga.py --negocios 20 --duracion 120

Recorre, con varios negocios a la vez: en la web de reservas, ver el negocio, ver horarios y reservar; en el panel,
ingresar y ver la agenda. Las reservas van en "contiendas": muchos pedidos simultáneos por el MISMO horario, desde la
web (cada uno con su sesión) y desde el panel. Informa pedidos por segundo, latencia p50/p95/p99, errores por tipo, los
429 aparte y las dobles reservas, y termina con código 1 si no cumple los umbrales, o 2 si no se pudo correr.

No ejercita el captcha ni el código por email: las sesiones de la web se preparan en la base local
(`prueba_carga_datos.py`). Solo corre contra `localhost` o `127.0.0.1`; no hay opción para cambiarlo.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import itertools
import math
import random
import re
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

if TYPE_CHECKING:  # mypy los resuelve desde la raíz; al correr, `scripts/` está en el path
    from scripts import local
    from scripts import prueba_carga_datos as datos
else:
    import prueba_carga_datos as datos

    import local

Negocio = datos.Negocio

P_WEB_BACKEND = local.P_WEB_BACKEND
URL_WEB = f"http://127.0.0.1:{P_WEB_BACKEND}"
URL_PANEL = f"http://127.0.0.1:{local.P_DASHBOARD_BACKEND}"
ORIGEN_WEB = local.ORIGEN_WEB
ORIGEN_PANEL = f"http://localhost:{local.P_DASHBOARD_FRONTEND}"
ZONA_AR = timezone(timedelta(hours=-3))

VER_NEGOCIO = "web: ver negocio"
VER_HORARIOS = "web: ver horarios"
RESERVAR = "web: reservar"
INGRESAR = "panel: ingresar"
VER_AGENDA = "panel: ver agenda"
TURNO_PANEL = "panel: turno en el mismo horario"  # compite en las contiendas; no es un recorrido exigido
RECORRIDOS = (VER_NEGOCIO, VER_HORARIOS, RESERVAR, INGRESAR, VER_AGENDA)

OK = "ok"
OCUPADO = "horario ocupado"  # el rechazo correcto de quien llega segundo
TOPE = "429"  # un tope propio: no es un fallo, se cuenta aparte

# Carga moderada, pensada para una PC de desarrollo.
VISITANTES = 4  # navegando la web a la vez
PAUSA_VISITANTE_SEG = 0.25
LECTORES_DE_AGENDA = 3
PAUSA_AGENDA_SEG = 0.5
RESERVAS_POR_CONTIENDA = 8  # pedidos web simultáneos por el mismo horario
TURNOS_PANEL_POR_CONTIENDA = 2
REINTENTOS_RESERVA = 5  # la web pide reintentar cuando otra reserva de la misma red se está tomando
MAX_SESIONES_PANEL = 10  # el panel admite 20 ingresos por IP cada 15 minutos
MAX_CONTIENDAS = 8  # carga moderada: cada horario disputado son hasta 10 pedidos a la vez
PLAZO_PEDIDO_SEG = 15.0

# Umbrales. La escala prevista es de 10 a 50 negocios (ARCHITECTURE.md §1.1): aun con 50 negocios de 50 turnos por día
# el pico real es de pocos pedidos por segundo. Se miden sobre una PC, con un proceso por servicio y la base en Docker.
MIN_PEDIDOS_POR_SEG = 5.0  # por encima del pico esperado: menos que esto, el sistema no da abasto
MAX_PROPORCION_ERRORES = 0.01  # sobre los pedidos que no fueron 429: margen para un corte suelto, no para fallas
# (nombre, recorridos, p95 y p99 máximos en ms). Leer una pantalla en más de 1,5 s se nota; reservar admite la fila por
# el mismo horario; ingresar incluye verificar la contraseña, que es lenta a propósito.
UMBRALES_LATENCIA = (
    ("lecturas", (VER_NEGOCIO, VER_HORARIOS, VER_AGENDA), 1500.0, 3000.0),
    ("reservas", (RESERVAR, TURNO_PANEL), 3000.0, 6000.0),
    ("ingreso", (INGRESAR,), 5000.0, 8000.0),
)

# Solo http a `localhost` o `127.0.0.1`, con puerto, sin usuario, espacios ni barras invertidas.
_DESTINO_LOCAL = re.compile(r"http://(?:localhost|127\.0\.0\.1):([0-9]{1,5})(?:[/?][!-\[\]-~]*)?")
_CODIGO = re.compile(r"[a-z_]{1,60}")


class DestinoNoPermitido(Exception):
    """Un destino que no es esta máquina: no se le envía nada."""


def exigir_destino_local(url: str) -> str:
    forma = _DESTINO_LOCAL.fullmatch(url)
    if forma is None or not 1 <= int(forma.group(1)) <= 65535:
        raise DestinoNoPermitido("La prueba de carga solo corre contra http://localhost:PUERTO o 127.0.0.1:PUERTO.")
    return url


class _SoloLocal(httpx.AsyncBaseTransport):
    """Comprueba el destino de cada pedido justo antes de enviarlo."""

    def __init__(self, interior: httpx.AsyncBaseTransport) -> None:
        self._interior = interior

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        exigir_destino_local(str(request.url))
        return await self._interior.handle_async_request(request)

    async def aclose(self) -> None:
        await self._interior.aclose()


def cliente(url: str, *, origen: str = "", transporte: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """Cliente HTTP atado a esta máquina: sin proxies del entorno y sin seguir redirecciones."""
    exigir_destino_local(url)
    interior = transporte or httpx.AsyncHTTPTransport(trust_env=False)
    return httpx.AsyncClient(
        base_url=url,
        headers={"Origin": origen} if origen else {},
        transport=_SoloLocal(interior),
        follow_redirects=False,
        trust_env=False,
        timeout=PLAZO_PEDIDO_SEG,
    )


# --- mediciones ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Medicion:
    recorrido: str
    ms: float
    resultado: str  # OK, OCUPADO, TOPE o "error: …"
    codigo: str = ""


def _codigo_de(respuesta: httpx.Response) -> str:
    try:
        codigo = respuesta.json()["detail"]["codigo"]
    except (ValueError, KeyError, TypeError):
        return ""
    return codigo if isinstance(codigo, str) and _CODIGO.fullmatch(codigo) else ""


def _clasificar(respuesta: httpx.Response, codigo: str) -> str:
    estado = respuesta.status_code
    if estado == 429:
        return TOPE
    if 200 <= estado < 300:
        return OK
    if estado == 409 and codigo == "horario_ocupado":
        return OCUPADO
    if 300 <= estado < 400:
        return f"error: redirección {estado}"
    return f"error: http {estado} {codigo}".rstrip()


@dataclass
class Registro:
    mediciones: list[Medicion] = field(default_factory=list)

    async def pedir(
        self, http: httpx.AsyncClient, recorrido: str, metodo: str, ruta: str, **kw: Any
    ) -> httpx.Response | None:
        """Envía y anota el pedido. Devuelve `None` si no hubo una respuesta utilizable (red o redirección)."""
        inicio = time.perf_counter()
        try:
            respuesta = await http.request(metodo, ruta, **kw)
        except httpx.TimeoutException:
            self._anotar(recorrido, inicio, "error: plazo vencido")
            return None
        except httpx.HTTPError as error:
            # Solo el tipo: el mensaje puede traer el pedido.
            self._anotar(recorrido, inicio, f"error: conexión ({type(error).__name__})")
            return None
        codigo = _codigo_de(respuesta)
        self._anotar(recorrido, inicio, _clasificar(respuesta, codigo), codigo)
        return None if respuesta.is_redirect else respuesta

    def _anotar(self, recorrido: str, inicio: float, resultado: str, codigo: str = "") -> None:
        self.mediciones.append(Medicion(recorrido, (time.perf_counter() - inicio) * 1000, resultado, codigo))


def ip_de_cliente(numero: int) -> str:
    """Una IP privada distinta por cliente simulado. La web local la lee de `X-Forwarded-For`: con una sola IP, su
    candado por (negocio, IP) atiende una reserva por vez y los pedidos por el mismo horario nunca compiten."""
    return f"10.{numero >> 16 & 255}.{numero >> 8 & 255}.{numero & 255}"


def percentil(valores: list[float], p: float) -> float | None:
    """Percentil por rango más cercano; `None` sin datos."""
    if not valores:
        return None
    orden = sorted(valores)
    return orden[max(1, math.ceil(p / 100 * len(orden))) - 1]


@dataclass(frozen=True)
class Reserva:
    profesional: str
    inicio: datetime
    fin: datetime


def fecha(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))  # Python 3.10 no entiende la "Z"


def dobles_reservas(reservas: list[Reserva]) -> int:
    """Pares de turnos confirmados del mismo profesional que se superponen."""
    total = 0
    abiertos: dict[str, list[datetime]] = {}
    for r in sorted(reservas, key=lambda r: r.inicio):
        vigentes = [fin for fin in abiertos.get(r.profesional, []) if fin > r.inicio]
        total += len(vigentes)
        abiertos[r.profesional] = [*vigentes, r.fin]
    return total


@dataclass(frozen=True)
class Contienda:
    """Lo que pasó con un horario disputado."""

    ganadores: int = 0  # pedidos que crearon un turno
    ocupados: int = 0  # pedidos que llegaron a competir y recibieron "horario ocupado"

    @property
    def comprobada(self) -> bool:
        return self.ganadores >= 1 and self.ocupados >= 1


@dataclass
class Resultado:
    registro: Registro
    segundos: float
    contiendas: list[Contienda]
    dobles: int


def _latencias(mediciones: list[Medicion], recorridos: tuple[str, ...]) -> list[float]:
    # Un 429 o un error contestan antes de trabajar: mezclarlos bajaría la latencia.
    return [m.ms for m in mediciones if m.recorrido in recorridos and m.resultado in (OK, OCUPADO)]


def _atendidos_por_segundo(resultado: Resultado) -> float:
    # Sin los 429 ni los errores: los reintentos rechazados inflarían el caudal.
    return sum(m.resultado in (OK, OCUPADO) for m in resultado.registro.mediciones) / resultado.segundos


def incumplimientos(resultado: Resultado) -> list[str]:
    mediciones = resultado.registro.mediciones
    fallas = []
    repetidos = sum(1 for c in resultado.contiendas if c.ganadores > 1)
    if resultado.dobles or repetidos:
        fallas.append(f"hay dobles reservas: {resultado.dobles} turnos superpuestos, {repetidos} horarios repetidos")
    sin_comprobar = sum(not c.comprobada for c in resultado.contiendas)
    if not resultado.contiendas or sin_comprobar:
        fallas.append(
            f"contiendas sin comprobar: {sin_comprobar} de {len(resultado.contiendas)} horarios disputados no tuvieron "
            "un turno tomado y al menos un rechazo por horario ocupado"
        )
    exitosos = {m.recorrido for m in mediciones if m.resultado == OK}
    fallas += [f"recorrido sin ningún éxito (sin verificar): {r}" for r in RECORRIDOS if r not in exitosos]
    sin_tope = [m for m in mediciones if m.resultado != TOPE]
    errores = sum(1 for m in sin_tope if m.resultado.startswith("error"))
    if errores > MAX_PROPORCION_ERRORES * len(sin_tope):
        fallas.append(f"errores: {errores} de {len(sin_tope)} pedidos (máximo {MAX_PROPORCION_ERRORES:.0%})")
    por_segundo = _atendidos_por_segundo(resultado)
    if por_segundo < MIN_PEDIDOS_POR_SEG:
        fallas.append(f"pedidos atendidos por segundo: {por_segundo:.1f} (mínimo {MIN_PEDIDOS_POR_SEG:.0f})")
    for nombre, recorridos, max_p95, max_p99 in UMBRALES_LATENCIA:
        latencias = _latencias(mediciones, recorridos)
        for p, maximo in ((95, max_p95), (99, max_p99)):
            valor = percentil(latencias, p)
            if valor is not None and valor > maximo:
                fallas.append(f"{nombre}: p{p} {valor:.0f} ms (máximo {maximo:.0f})")
    return fallas


def _ms(valor: float | None) -> str:
    return "-" if valor is None else f"{valor:.0f}"


def informe(resultado: Resultado) -> str:
    mediciones = resultado.registro.mediciones
    lineas = [
        f"Pedidos: {len(mediciones)} en {resultado.segundos:.0f} s "
        f"({_atendidos_por_segundo(resultado):.1f} pedidos atendidos por segundo, sin 429 ni errores)",
        "",
        f"{'Recorrido':34}{'pedidos':>8}{'éxitos':>8}{'429':>6}{'p50':>7}{'p95':>7}{'p99':>7}  (ms)",
    ]
    for recorrido in (*RECORRIDOS, TURNO_PANEL):
        suyos = [m for m in mediciones if m.recorrido == recorrido]
        latencias = _latencias(mediciones, (recorrido,))
        lineas.append(
            f"{recorrido:34}{len(suyos):>8}{sum(m.resultado == OK for m in suyos):>8}"
            f"{sum(m.resultado == TOPE for m in suyos):>6}"
            + "".join(f"{_ms(percentil(latencias, p)):>7}" for p in (50, 95, 99))
        )
    errores = Counter(f"{m.recorrido} - {m.resultado}" for m in mediciones if m.resultado.startswith("error"))
    topes = Counter(m.codigo or "sin código" for m in mediciones if m.resultado == TOPE)
    lineas += ["", f"Errores: {sum(errores.values())}"]
    lineas += [f"  {tipo}: {n}" for tipo, n in errores.most_common()]
    lineas.append(f"Respuestas 429 (topes propios, no son fallos): {sum(topes.values())}")
    lineas += [f"  {codigo}: {n}" for codigo, n in topes.most_common()]
    ocupados = sum(m.resultado == OCUPADO for m in mediciones)
    comprobadas = sum(c.comprobada for c in resultado.contiendas)
    lineas += [
        f"Rechazos por horario ocupado (esperados): {ocupados}",
        f"Horarios disputados: {len(resultado.contiendas)}; con competencia comprobada: {comprobadas}",
        f"Dobles reservas: {resultado.dobles}",
    ]
    return "\n".join(lineas)


# --- recorridos ------------------------------------------------------------------------------------------------------


@dataclass
class Plan:
    web_url: str = URL_WEB
    panel_url: str = URL_PANEL
    negocios: int = 10
    duracion: float = 60.0
    contiendas: int = 5  # por negocio
    transporte: httpx.AsyncBaseTransport | None = None
    archivo_env: Path = local.ARCHIVO_ENV


def nombre_de_cookie(tenant_id: uuid.UUID) -> str:
    """El de la sesión de la web (`web_backend/cookie_sesion.py`); un test comprueba que coincidan."""
    prefijo = "__Host-web_sesion_"
    return prefijo + hashlib.sha256(f"{prefijo}{tenant_id.hex}".encode()).hexdigest()[:16]


def version_de_la_politica() -> str:
    texto = (local.RAIZ / "apps" / "web-backend" / "web_backend" / "politica.py").read_text(encoding="utf-8")
    forma = re.search(r'^VERSION_POLITICA = "([0-9-]+)"', texto, re.MULTILINE)
    if forma is None:
        raise datos.ErrorCarga("No se encontró la versión de la política en web_backend/politica.py.")
    return forma.group(1)


class _Corrida:
    def __init__(self, plan: Plan, negocios: list[datos.Negocio], web: httpx.AsyncClient) -> None:
        self.plan = plan
        self.negocios = negocios
        self.web = web
        self.politica = version_de_la_politica()
        self.registro = Registro()
        self.paneles: dict[str, httpx.AsyncClient] = {}
        self.ganadas: list[Reserva] = []
        self.contiendas: list[Contienda] = []
        self.clientes = itertools.count(1)
        self.usados: dict[str, list[Reserva]] = {}
        self.disputadas: Counter[str] = Counter()

    async def ingresar(self, negocio: datos.Negocio) -> None:
        panel = cliente(self.plan.panel_url, origen=ORIGEN_PANEL, transporte=self.plan.transporte)
        respuesta = await self.registro.pedir(
            panel, INGRESAR, "POST", "/auth/login", json={"email": negocio.email, "password": negocio.clave}
        )
        if respuesta is not None and respuesta.is_success:
            self.paneles[negocio.slug] = panel
        else:
            await panel.aclose()

    def origen_nuevo(self) -> dict[str, str]:
        return {"X-Forwarded-For": ip_de_cliente(next(self.clientes))}

    async def huecos(self, negocio: datos.Negocio, origen: dict[str, str]) -> list[dict[str, str]]:
        manana = datetime.now(ZONA_AR).date() + timedelta(days=1)
        respuesta = await self.registro.pedir(
            self.web,
            VER_HORARIOS,
            "GET",
            f"/negocios/{negocio.slug}/huecos",
            params={
                "servicio_id": negocio.servicio_id,
                "profesional_id": negocio.profesional_id,
                "desde": manana.isoformat(),
                "hasta": (manana + timedelta(days=6)).isoformat(),
            },
            headers=origen,
        )
        if respuesta is None or not respuesta.is_success:
            return []
        try:
            huecos = respuesta.json()["huecos"]
            for hueco in huecos:
                fecha(hueco["inicio"])
        except (ValueError, KeyError, TypeError, AttributeError):
            raise datos.ErrorCarga("La web respondió los horarios con una forma inesperada.") from None
        return huecos

    async def visitar(self, hasta: float) -> None:
        origen = self.origen_nuevo()
        while time.monotonic() < hasta:
            negocio = random.choice(self.negocios)  # noqa: S311 - reparte la carga, no es un secreto
            await self.registro.pedir(self.web, VER_NEGOCIO, "GET", f"/negocios/{negocio.slug}", headers=origen)
            await self.huecos(negocio, origen)
            await asyncio.sleep(PAUSA_VISITANTE_SEG)

    async def mirar_agenda(self, hasta: float) -> None:
        while self.paneles and time.monotonic() < hasta:
            panel = random.choice(list(self.paneles.values()))  # noqa: S311
            dia = datetime.now(ZONA_AR).date() + timedelta(days=random.randint(1, 3))  # noqa: S311
            await self.registro.pedir(panel, VER_AGENDA, "GET", "/agenda", params={"dia": dia.isoformat()})
            await asyncio.sleep(PAUSA_AGENDA_SEG)

    async def reservar_web(self, negocio: datos.Negocio, sesion: str, inicio: str) -> str:
        cuerpo = {
            "servicio_id": negocio.servicio_id,
            "profesional_id": negocio.profesional_id,
            "inicio": inicio,
            "acepta_politica": True,
            "version_politica": self.politica,
        }
        cabeceras = {"Cookie": f"{nombre_de_cookie(negocio.tenant_id)}={sesion}", **self.origen_nuevo()}
        for _ in range(REINTENTOS_RESERVA + 1):
            respuesta = await self.registro.pedir(
                self.web,
                RESERVAR,
                "POST",
                f"/negocios/{negocio.slug}/reservas",
                json=cuerpo,
                headers=cabeceras,
            )
            if respuesta is None:
                return ""
            codigo = _codigo_de(respuesta)
            if codigo != "reintentar_reserva":
                return _clasificar(respuesta, codigo)
            await asyncio.sleep(random.uniform(0.05, 0.25))  # noqa: S311
        return ""

    async def turno_panel(self, negocio: datos.Negocio, ficha: str, inicio: str) -> str:
        respuesta = await self.registro.pedir(
            self.paneles[negocio.slug],
            TURNO_PANEL,
            "POST",
            "/turnos",
            json={
                "end_customer_id": ficha,
                "service_id": negocio.servicio_id,
                "professional_id": negocio.profesional_id,
                "start_at": inicio,
            },
        )
        return "" if respuesta is None else _clasificar(respuesta, _codigo_de(respuesta))

    async def disputar(self, negocio: datos.Negocio) -> None:
        """Muchos pedidos a la vez por un horario libre que no se haya disputado antes."""
        huecos = await self.huecos(negocio, self.origen_nuevo())
        usados = self.usados.setdefault(negocio.slug, [])
        largo = timedelta(minutes=negocio.duracion_min)
        for hueco in huecos:
            propuesto = Reserva(negocio.profesional_id, fecha(hueco["inicio"]), fecha(hueco["inicio"]) + largo)
            if not any(propuesto.inicio < u.fin and u.inicio < propuesto.fin for u in usados):
                break
        else:
            self.contiendas.append(Contienda())  # sin horario que disputar: queda sin comprobar
            return
        usados.append(propuesto)
        # Cada pedido es de otra persona: así no lo frena el tope de turnos por cliente.
        turno = self.disputadas[negocio.slug]
        self.disputadas[negocio.slug] += 1
        desde = turno * RESERVAS_POR_CONTIENDA
        pedidos = [
            self.reservar_web(negocio, sesion, hueco["inicio"])
            for sesion in negocio.sesiones[desde : desde + RESERVAS_POR_CONTIENDA]
        ]
        if negocio.slug in self.paneles:
            pedidos += [
                self.turno_panel(negocio, ficha, hueco["inicio"])
                for ficha in negocio.fichas[desde : desde + TURNOS_PANEL_POR_CONTIENDA]
            ]
        desenlaces = await asyncio.gather(*pedidos)
        ganadores = desenlaces.count(OK)
        self.contiendas.append(Contienda(ganadores, desenlaces.count(OCUPADO)))
        self.ganadas += [propuesto] * ganadores

    async def disputar_todo(self) -> None:
        """Las contiendas, repartidas a lo largo de la corrida y alternando negocios."""
        turnos = [n for _ in range(self.plan.contiendas) for n in self.negocios]
        cada = self.plan.duracion * 0.8 / len(turnos)
        arranque = time.monotonic()
        for i, negocio in enumerate(turnos):
            await asyncio.sleep(max(0.0, arranque + i * cada - time.monotonic()))
            await self.disputar(negocio)


async def recorrer(plan: Plan, negocios: list[datos.Negocio]) -> Resultado:
    async with cliente(plan.web_url, origen=ORIGEN_WEB, transporte=plan.transporte) as web:
        corrida = _Corrida(plan, negocios, web)
        inicio = time.monotonic()
        try:
            await asyncio.gather(*(corrida.ingresar(n) for n in negocios[:MAX_SESIONES_PANEL]))
            hasta = inicio + plan.duracion
            await asyncio.gather(
                corrida.disputar_todo(),
                *(corrida.visitar(hasta) for _ in range(VISITANTES)),
                *(corrida.mirar_agenda(hasta) for _ in range(LECTORES_DE_AGENDA)),
            )
        finally:
            for panel in corrida.paneles.values():
                await panel.aclose()
    segundos = time.monotonic() - inicio
    return Resultado(corrida.registro, segundos, corrida.contiendas, dobles_reservas(corrida.ganadas))


async def _exigir_levantado(plan: Plan) -> None:
    for nombre, url in (("web-backend", plan.web_url), ("dashboard-backend", plan.panel_url)):
        async with cliente(url, transporte=plan.transporte) as http:
            try:
                sano = (await http.get("/health")).status_code == 200
            except httpx.HTTPError:
                sano = False
        if not sano:
            raise datos.ErrorCarga(f"{nombre} no responde en {url}: corré `python scripts/local.py up`.")


async def ejecutar(plan: Plan) -> Resultado:
    await _exigir_levantado(plan)
    print(f"Preparando {plan.negocios} negocios de prueba...")
    sesiones = plan.contiendas * RESERVAS_POR_CONTIENDA
    negocios = await datos.sembrar(plan.archivo_env, plan.negocios, sesiones, version_de_la_politica())
    print(f"Corriendo la carga durante unos {plan.duracion:.0f} s...")
    resultado = await recorrer(plan, negocios)
    # La base es la que manda: cubre también un turno creado cuya respuesta se perdió.
    resultado.dobles = max(resultado.dobles, await datos.contar_superpuestos(plan.archivo_env, negocios))
    return resultado


def _entre(minimo: int, maximo: int):
    def convertir(texto: str) -> int:
        valor = int(texto)
        if not minimo <= valor <= maximo:
            raise argparse.ArgumentTypeError(f"tiene que estar entre {minimo} y {maximo}")
        return valor

    return convertir


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--negocios", type=_entre(1, 50), default=10, help="negocios a la vez (1 a 50; defecto 10)")
    p.add_argument("--duracion", type=_entre(10, 600), default=60, help="segundos (10 a 600; defecto 60)")
    p.add_argument(
        "--contiendas",
        type=_entre(1, MAX_CONTIENDAS),
        default=5,
        help=f"horarios disputados por negocio (1 a {MAX_CONTIENDAS}; defecto 5)",
    )
    p.add_argument("--web-url", default=URL_WEB, help="web-backend local")
    p.add_argument("--panel-url", default=URL_PANEL, help="dashboard-backend local")
    return p


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):  # Windows redirigido: que un carácter raro no tire el comando
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")
    args = parser().parse_args(argv)
    try:
        exigir_destino_local(args.web_url)
        exigir_destino_local(args.panel_url)
        plan = Plan(args.web_url, args.panel_url, args.negocios, args.duracion, args.contiendas)
        resultado = asyncio.run(ejecutar(plan))
    except (DestinoNoPermitido, datos.ErrorCarga) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print("\n" + informe(resultado))
    fallas = incumplimientos(resultado)
    if fallas:
        print("\nNO CUMPLE:\n" + "\n".join(f"  - {f}" for f in fallas))
        return 1
    print("\nCUMPLE todos los umbrales.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
