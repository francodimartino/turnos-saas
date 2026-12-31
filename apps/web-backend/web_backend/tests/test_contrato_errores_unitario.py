"""Cada respuesta que el servicio da está declarada en el contrato, con su forma y sus encabezados.

Hay una tabla explícita de los estados no exitosos y los códigos que lleva cada ruta. El recorrido provoca de verdad
cada uno (los comunes a toda ruta y los propios de cada una), y de lo observado se comprueba:

- los estados declarados de cada ruta son exactamente los de la tabla (quitar uno o agregar uno falla);
- cada estado devuelto está declarado, y su cuerpo cumple el modelo declarado para ese estado;
- los encabezados `Set-Cookie`, `Retry-After` y `Location` que llegan están declarados, y los declarados llegan
  (así no se declara una cookie que la respuesta no trae).

`test_quitar_un_estado_o_un_encabezado_declarado_de_cualquier_ruta_hace_fallar_la_verificacion` aplica esa mutación al
contrato de todas las rutas, una por una. Las rutas con cuerpo reciben además cuerpos hostiles (bytes que no son UTF-8,
JSON mal formado, muy profundo, con NaN o Infinity, con surrogates sueltos o claves repetidas, vacío, sin tipo de
contenido o con otro): ninguno da 500 y los que no son válidos dan 422 `parametros_invalidos`.

Respuestas que NO se declaran por ruta, porque no pertenecen a ninguna ruta, y lo que el test fija de cada una:

- 404 y 405 del enrutador (ruta o método que no existen, también con barra final: no hay redirección 307): tienen la
  forma única (`no_encontrado`, `metodo_no_permitido`) pero no se declaran en cada operación.
- Preflight de CORS (`OPTIONS` con `Origin`): lo responde el middleware de CORS con texto plano, no JSON (`OK` con 200
  para el origen de la web, `Disallowed CORS origin` con 400 para otro), sin datos del servicio. Es un contrato entre el
  navegador y el middleware, no de la API, y no se declara.
- La excepción: nada más queda fuera. Lo demás (413, 414, 403 de origen, 500, 503) sale de middlewares pero se declara
  y se provoca en cada ruta.
"""

import asyncio
import copy
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import TypeAdapter
from turnos_proteccion_login import PedidosSimultaneos

from web_backend import entrada
from web_backend.datos_propios import MAX_CAMBIOS_DE_DATOS_HORA
from web_backend.lista_espera import MAX_PEDIDOS_ACTIVOS, MAX_PEDIDOS_IP_HORA
from web_backend.tests.soporte import AHORA, ORIGEN, PROFESIONAL_1, SERVICIO_1, TENANT_A, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import _con_cookie, _equivocado, _pedir, _sesion_abierta
from web_backend.tests.test_acceso_unitario import _entrar as _canjear
from web_backend.tests.test_aviso_hueco_unitario import _con_aviso, _confirmar, _leer
from web_backend.tests.test_cambios_unitario import LUNES_12 as OTRO_HORARIO
from web_backend.tests.test_cambios_unitario import _cancelar, _con_turno, _huecos, _mover
from web_backend.tests.test_contrato_unitario import _rutas
from web_backend.tests.test_datos_propios_unitario import _con_codigo_nuevo, _reautenticar
from web_backend.tests.test_enlace_turno_unitario import _con_enlace
from web_backend.tests.test_reservas_idempotencia_unitario import OTRA_CLAVE
from web_backend.tests.test_reservas_idempotencia_unitario import _reservar as _reservar_con_clave
from web_backend.tests.test_reservas_unitario import (
    EMAIL,
    LUNES_10,
    LUNES_11,
    _cuerpo,
    _encabezados,
    _entrar,
    _escenario,
    _reservar,
)
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA

RESERVA = str(uuid.uuid4())
ATACANTE = "192.0.2.66"
ENCABEZADOS_A_COMPARAR = ("set-cookie", "retry-after", "location", "idempotent-replayed")

COMUNES = {
    404: {"no_disponible"},
    413: {"cuerpo_demasiado_grande"},
    414: {"url_demasiado_larga"},
    422: {"parametros_invalidos"},
    500: {"error_interno"},
    503: {"base_no_disponible"},
}
ORIGEN_AJENO = {403: {"origen_no_permitido"}}
SESION_INVALIDA = {401: {"sesion_invalida"}}
NEGOCIO = ("get", "/negocios/{slug}")
HUECOS = ("get", "/negocios/{slug}/huecos")
CODIGOS = ("post", "/negocios/{slug}/codigos")
SESION = ("post", "/negocios/{slug}/sesion")
VER_SESION = ("get", "/negocios/{slug}/sesion")
CERRAR = ("post", "/negocios/{slug}/sesion/cerrar")
REAUTENTICAR = ("post", "/negocios/{slug}/sesion/reautenticar")
RESERVAR = ("post", "/negocios/{slug}/reservas")
MIS_TURNOS = ("get", "/negocios/{slug}/mis-turnos")
CANCELAR = ("post", "/negocios/{slug}/reservas/{reserva_id}/cancelar")
MOVER = ("post", "/negocios/{slug}/reservas/{reserva_id}/mover")
HUECOS_DE_TURNO = ("get", "/negocios/{slug}/reservas/{reserva_id}/huecos")
VER_DATOS = ("get", "/negocios/{slug}/mis-datos")
BORRAR_DATOS = ("delete", "/negocios/{slug}/mis-datos")
EDITAR_DATOS = ("patch", "/negocios/{slug}/mis-datos")
PEDIR_CAMBIO = ("post", "/negocios/{slug}/mis-datos/email/codigos")
CONFIRMAR_CAMBIO = ("post", "/negocios/{slug}/mis-datos/email")
DENUNCIAR = ("post", "/negocios/{slug}/reportes")
EMAIL_NUEVO = "nueva.casilla@ejemplo.test"
SALUD = ("get", "/health")
ANOTARSE = ("post", "/negocios/{slug}/lista-espera")
VER_LISTA = ("get", "/negocios/{slug}/lista-espera")
BORRAR_PEDIDO = ("delete", "/negocios/{slug}/lista-espera/{pedido_id}")
VER_AVISO = ("post", "/negocios/{slug}/aviso-hueco")
TOMAR_HUECO = ("post", "/negocios/{slug}/aviso-hueco/confirmar")
VER_ENLACE = ("post", "/negocios/{slug}/enlace-turno")
CONFIRMAR_ENLACE = ("post", "/negocios/{slug}/enlace-turno/confirmar")
CANCELAR_ENLACE = ("post", "/negocios/{slug}/enlace-turno/cancelar")
HORARIOS_ENLACE = ("post", "/negocios/{slug}/enlace-turno/horarios")
MOVER_ENLACE = ("post", "/negocios/{slug}/enlace-turno/mover")
RUTAS_DEL_ENLACE = [VER_ENLACE, CONFIRMAR_ENLACE, CANCELAR_ENLACE, HORARIOS_ENLACE, MOVER_ENLACE]
ENLACE = {
    **COMUNES,
    **ORIGEN_AJENO,
    404: {"no_disponible", "enlace_no_disponible"},
    429: {"demasiados_intentos"},
}

# Los estados no exitosos de cada ruta y los códigos de error que el recorrido tiene que provocar en cada uno.
TABLA: dict[tuple[str, str], dict[int, set[str]]] = {
    NEGOCIO: {**COMUNES, 301: {"slug_redirigido"}},
    HUECOS: {**COMUNES, 301: {"slug_redirigido"}},
    CODIGOS: {**COMUNES, **ORIGEN_AJENO, 400: {"turnstile_invalido"}, 429: {"demasiados_pedidos"}},
    SESION: {**COMUNES, **ORIGEN_AJENO, 401: {"codigo_invalido"}, 429: {"demasiados_intentos"}},
    VER_SESION: {**COMUNES, **SESION_INVALIDA},
    CERRAR: {**COMUNES, **ORIGEN_AJENO, **SESION_INVALIDA},
    REAUTENTICAR: {
        **COMUNES,
        **ORIGEN_AJENO,
        401: {"sesion_invalida", "codigo_invalido"},
        429: {"demasiados_intentos"},
    },
    RESERVAR: {
        **COMUNES,
        **ORIGEN_AJENO,
        **SESION_INVALIDA,
        409: {
            "horario_ocupado",
            "clave_reutilizada",
            "reserva_ya_no_vigente",
            "reintentar_reserva",
            "reserva_no_completada",
        },
        422: {"parametros_invalidos", "clave_idempotencia_invalida"},
        429: {"demasiadas_reservas", "reintentar_reserva"},
    },
    MIS_TURNOS: {**COMUNES, **SESION_INVALIDA},
    CANCELAR: {
        **COMUNES,
        **ORIGEN_AJENO,
        **SESION_INVALIDA,
        404: {"no_disponible", "no_encontrado"},
        409: {"fuera_de_plazo"},
    },
    MOVER: {
        **COMUNES,
        **ORIGEN_AJENO,
        **SESION_INVALIDA,
        404: {"no_disponible", "no_encontrado"},
        409: {"fuera_de_plazo"},
    },
    HUECOS_DE_TURNO: {
        **COMUNES,
        **SESION_INVALIDA,
        404: {"no_disponible", "no_encontrado"},
        409: {"fuera_de_plazo"},
    },
    VER_DATOS: {**COMUNES, **SESION_INVALIDA, 403: {"requiere_codigo_reciente"}},
    BORRAR_DATOS: {
        **COMUNES,
        **SESION_INVALIDA,
        403: {"origen_no_permitido", "requiere_codigo_reciente"},
    },
    EDITAR_DATOS: {
        **COMUNES,
        **SESION_INVALIDA,
        403: {"origen_no_permitido", "requiere_codigo_reciente"},
        422: {"parametros_invalidos", "sin_cambios", "nombre_invalido", "telefono_invalido"},
        429: {"demasiados_intentos"},
    },
    PEDIR_CAMBIO: {
        **COMUNES,
        **SESION_INVALIDA,
        400: {"turnstile_invalido"},
        403: {"origen_no_permitido", "requiere_codigo_reciente"},
        422: {"parametros_invalidos", "email_invalido", "email_sin_cambios"},
        429: {"demasiados_pedidos"},
    },
    CONFIRMAR_CAMBIO: {
        **COMUNES,
        **ORIGEN_AJENO,
        401: {"sesion_invalida", "codigo_invalido"},
        409: {"email_no_disponible"},
        422: {"parametros_invalidos", "email_invalido"},
        429: {"demasiados_intentos"},
    },
    DENUNCIAR: {
        **{estado: codigos for estado, codigos in COMUNES.items() if estado != 404},
        **ORIGEN_AJENO,
        400: {"turnstile_invalido"},
        429: {"demasiados_pedidos"},
    },
    SALUD: {503: {"no_disponible"}},
    ANOTARSE: {
        **COMUNES,
        **ORIGEN_AJENO,
        **SESION_INVALIDA,
        404: {"no_disponible", "no_encontrado"},
        409: {"politica_desactualizada", "tope_de_pedidos_activos"},
        422: {"parametros_invalidos", "fecha_fuera_de_rango"},
        429: {"demasiados_pedidos"},
    },
    VER_LISTA: {**COMUNES, **SESION_INVALIDA},
    BORRAR_PEDIDO: {**COMUNES, **ORIGEN_AJENO, **SESION_INVALIDA, 404: {"no_disponible", "no_encontrado"}},
    VER_AVISO: {
        **COMUNES,
        **ORIGEN_AJENO,
        404: {"no_disponible", "hueco_no_disponible"},
        429: {"demasiados_intentos"},
    },
    TOMAR_HUECO: {
        **COMUNES,
        **SESION_INVALIDA,
        403: {"origen_no_permitido", "hueco_de_otro_email"},
        404: {"no_disponible", "hueco_no_disponible"},
        409: {"horario_ocupado"},
        429: {"demasiados_intentos", "reintentar_reserva"},
    },
    VER_ENLACE: ENLACE,
    CONFIRMAR_ENLACE: {**ENLACE, 409: {"turno_no_modificable"}},
    CANCELAR_ENLACE: {**ENLACE, 409: {"fuera_de_plazo"}},
    HORARIOS_ENLACE: {**ENLACE, 409: {"fuera_de_plazo"}},
    MOVER_ENLACE: {**ENLACE, 409: {"fuera_de_plazo", "horario_ocupado"}},
}

# Toda ruta de un negocio tiene el máximo de pedidos en curso por IP, y las que escriben, el plazo del cuerpo.
for _ruta, _esperados in list(TABLA.items()):
    if _ruta != SALUD:
        TABLA[_ruta] = {**_esperados, 429: _esperados.get(429, set()) | {"demasiados_intentos"}}
        if _ruta[0] != "get":
            TABLA[_ruta][408] = {"pedido_incompleto"}

# Pedido válido de cada ruta: lo que hay que mandarle para que llegue a donde falla por lo que se quiere provocar.
CUERPOS_VALIDOS: dict[tuple[str, str], Any] = {
    CODIGOS: {"email": EMAIL, "turnstile_token": "captcha"},
    SESION: {"email": EMAIL, "codigo": "123456"},
    REAUTENTICAR: {"email": EMAIL, "codigo": "123456"},
    RESERVAR: _cuerpo(),
    MOVER: {"inicio": LUNES_11},
    DENUNCIAR: {"motivo": "fraude", "texto": "Cobra señas y no atiende.", "turnstile_token": "captcha"},
    ANOTARSE: {
        "servicio_id": str(SERVICIO_1),
        "dia": "2026-11-09",
        "franja": "tarde",
        "nombre": "Ana",
        "telefono": "11 5555-0123",
        "acepta_politica": True,
        "version_politica": _cuerpo()["version_politica"],
    },
    VER_AVISO: {"token": "A" * 43},
    TOMAR_HUECO: {"token": "A" * 43},
    EDITAR_DATOS: {"nombre": "Ana"},
    PEDIR_CAMBIO: {"email": EMAIL_NUEVO, "turnstile_token": "captcha"},
    CONFIRMAR_CAMBIO: {"email": EMAIL_NUEVO, "codigo": "123456"},
    VER_ENLACE: {"token": "A" * 43},
    CONFIRMAR_ENLACE: {"token": "A" * 43},
    CANCELAR_ENLACE: {"token": "A" * 43},
    HORARIOS_ENLACE: {"token": "A" * 43, "desde": "2026-11-09", "hasta": "2026-11-09"},
    MOVER_ENLACE: {"token": "A" * 43, "inicio": LUNES_11},
}
PARAMS_VALIDOS: dict[tuple[str, str], dict[str, str]] = {
    HUECOS: {
        "servicio_id": str(SERVICIO_1),
        "profesional_id": str(PROFESIONAL_1),
        "desde": "2026-11-09",
        "hasta": "2026-11-09",
    },
    HUECOS_DE_TURNO: {"desde": "2026-11-09", "hasta": "2026-11-09"},
}
RUTAS_CON_SESION = [CERRAR, VER_SESION, RESERVAR, MIS_TURNOS, CANCELAR, MOVER, HUECOS_DE_TURNO, VER_DATOS, BORRAR_DATOS]
RUTAS_CON_SESION += [ANOTARSE, VER_LISTA, BORRAR_PEDIDO, TOMAR_HUECO]
RUTAS_CON_SESION += [EDITAR_DATOS, PEDIR_CAMBIO, CONFIRMAR_CAMBIO]
ESCRIBEN = [clave for clave in TABLA if clave[0] in {"post", "patch", "delete"} and clave != SALUD]
RUTAS_DE_NEGOCIO = [clave for clave in TABLA if clave != SALUD]


@dataclass
class Observada:
    """Una respuesta provocada: la ruta, el estado, el código de error y los encabezados que llegaron."""

    ruta: tuple[str, str]
    estado: int
    codigo: str | None
    cuerpo: Any
    encabezados: dict[str, str] = field(default_factory=dict)


def _url(ruta: tuple[str, str], slug: str = "sol") -> str:
    return ruta[1].replace("{slug}", slug).replace("{reserva_id}", RESERVA).replace("{pedido_id}", RESERVA)


def _base(ruta: tuple[str, str], **mas: str) -> dict[str, Any]:
    """Argumentos de `request` de un pedido válido de la ruta."""
    encabezados = {**_encabezados(), **mas}
    pedido: dict[str, Any] = {"method": ruta[0].upper(), "url": _url(ruta), "headers": encabezados}
    if ruta in CUERPOS_VALIDOS:
        pedido["json"] = CUERPOS_VALIDOS[ruta]
    if ruta in PARAMS_VALIDOS:
        pedido["params"] = PARAMS_VALIDOS[ruta]
    return pedido


def _con(pedido: dict[str, Any], **cambios: Any) -> dict[str, Any]:
    return {**pedido, **cambios}


async def _pedir_a(app, pedido: dict[str, Any]) -> httpx.Response:
    return await http(app).request(**pedido)


# --- Provocaciones ---------------------------------------------------------------------------------------------
# Cada una es (ruta, función async que devuelve la respuesta). Las comunes se arman para todas las rutas.


async def _con_el_cuerpo_a_medias(pedido: dict[str, Any]) -> httpx.Response:
    async def nunca_termina():
        yield b"{"
        await asyncio.Event().wait()

    app, _ = _escenario()
    plazo, entrada.PLAZO_CUERPO_SEG = entrada.PLAZO_CUERPO_SEG, 0.05
    try:
        sin_json = {k: v for k, v in pedido.items() if k != "json"}
        declarado = {**pedido["headers"], "Content-Length": "100"}  # un DELETE sin largo declarado es 413
        return await _pedir_a(app, _con(sin_json, headers=declarado, content=nunca_termina()))
    finally:
        entrada.PLAZO_CUERPO_SEG = plazo


async def _comunes(ruta: tuple[str, str]) -> list[httpx.Response]:
    pedido = _base(ruta)
    respuestas = []
    app, _ = _escenario()
    respuestas.append(await _pedir_a(app, _con(pedido, url=_url(ruta, "no-existe"))))  # 404
    respuestas.append(await _pedir_a(app, _con(pedido, url=_url(ruta, "x" * 300))))  # 422
    respuestas.append(
        await _pedir_a(app, _con(pedido, params={**pedido.get("params", {}), "relleno": "a" * 3000}))
    )  # 414
    # 413: el cuerpo declarado supera el tope, aunque la ruta no lo lea.
    sin_json = {k: v for k, v in pedido.items() if k != "json"}
    respuestas.append(await _pedir_a(app, _con(sin_json, content=b"x" * 20000)))
    if ruta in ESCRIBEN:
        ajeno = {**pedido["headers"], "Origin": "https://otro.ejemplo.test"}
        respuestas.append(await _pedir_a(app, _con(pedido, headers=ajeno)))  # 403
        respuestas.append(await _con_el_cuerpo_a_medias(pedido))  # 408
    app, _ = _escenario()
    app.state.pedidos_simultaneos = PedidosSimultaneos(0)  # la IP sin ningún lugar libre
    respuestas.append(await _pedir_a(app, pedido))  # 429
    for error in (RuntimeError("falla imprevista"), OSError("base caída")):  # 500 y 503
        app, pool = _escenario()
        pool.conn.error = error
        respuestas.append(await _pedir_a(app, pedido))
    return respuestas


async def _sin_sesion(ruta: tuple[str, str]) -> httpx.Response:
    app, _ = _escenario()
    return await _pedir_a(app, _base(ruta))


async def _con_sesion(ruta: tuple[str, str], pedido_extra: dict[str, Any] | None = None) -> httpx.Response:
    app, _ = _escenario()
    cookie = await _entrar(app)
    pedido = _base(ruta, **cookie)
    return await _pedir_a(app, {**pedido, **(pedido_extra or {})})


async def _especificas() -> list[tuple[tuple[str, str], httpx.Response]]:
    r: list[tuple[tuple[str, str], httpx.Response]] = []
    # 301: un slug anterior.
    for ruta in (NEGOCIO, HUECOS):
        app, _ = _escenario()
        r.append((ruta, await _pedir_a(app, _con(_base(ruta), url=_url(ruta, "sol-viejo")))))
    # 401 sin sesión.
    for ruta in RUTAS_CON_SESION + [REAUTENTICAR]:
        r.append((ruta, await _sin_sesion(ruta)))
    # 400: el captcha no pasa.
    app, _ = _escenario()
    app.state.turnstile.valido = False
    r.append((CODIGOS, await _pedir(http(app))))
    # Denunciar: 400 si el captcha no pasa y 429 por el tope de la IP (un negocio inexistente responde 202, no 404).
    app, _ = _escenario()
    app.state.turnstile.valido = False
    r.append((DENUNCIAR, await _pedir_a(app, _base(DENUNCIAR))))
    app, _ = _escenario(limite_reportes_por_ip=1)
    await _pedir_a(app, _base(DENUNCIAR))
    r.append((DENUNCIAR, await _pedir_a(app, _base(DENUNCIAR))))
    # 429: tope de códigos por email.
    app, _ = _escenario(limite_codigos_por_email=1)
    await _pedir(http(app))
    r.append((CODIGOS, await _pedir(http(app))))
    # 401 codigo_invalido y 429 demasiados_intentos al ingresar.
    app, _ = _escenario()
    cliente = http(app)
    await _pedir(cliente)
    codigo = app.state.cliente_email.ultimo_codigo()
    for _ in range(3):
        r.append((SESION, await _canjear(cliente, _equivocado(codigo), ip=ATACANTE)))
    r.append((SESION, await _canjear(cliente, codigo, ip=ATACANTE)))
    # 200: el ingreso bien hecho (con su cookie).
    r.append((SESION, await _canjear(cliente, codigo)))
    # Re-autenticar: 401 codigo_invalido y 429 demasiados_intentos, con sesión.
    app, pool = _escenario()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    for _ in range(3):
        r.append((REAUTENTICAR, await _reautenticar(cliente, token, _equivocado(codigo), ip=ATACANTE)))
    r.append((REAUTENTICAR, await _reautenticar(cliente, token, codigo, ip=ATACANTE)))
    # Cerrar la sesión (200 con cookie borrada) y ver que ya no vale.
    app, _ = _escenario()
    cookie = await _entrar(app)
    r.append((CERRAR, await _pedir_a(app, _base(CERRAR, **cookie))))
    # Reservar: 409 por horario ocupado y 429 por tope de reservas por hora.
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    otra = await _entrar(app, email="otra.persona@ejemplo.test")
    r.append((RESERVAR, await _reservar(app, otra)))
    app, pool = _escenario()
    pool.conn.reservas.settings[next(iter(pool.conn.reservas.catalogo))[0]] = {"booking_max_per_hour": "1"}
    cookie = await _entrar(app)
    await _reservar(app, cookie, inicio=LUNES_10)
    r.append((RESERVAR, await _reservar(app, cookie, inicio=LUNES_11)))
    # Con otra reserva de la misma red en curso: 429 para reintentar, al reservar y al tomar un hueco.
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.acceso.candados_ocupados = True
    r.append((RESERVAR, await _reservar(app, cookie)))
    # Reservar con clave: el reintento (201 con `Idempotent-Replayed`), la clave con otro pedido, el turno que ya no
    # está vigente, la clave inválida y las dos formas en que la base no deja decidir la reserva.
    app, pool = _escenario()
    cookie = await _entrar(app)
    r.append((RESERVAR, await _reservar_con_clave(app, cookie)))
    r.append((RESERVAR, await _reservar_con_clave(app, cookie)))
    r.append((RESERVAR, await _reservar_con_clave(app, cookie, inicio=LUNES_11)))
    r.append((RESERVAR, await _reservar_con_clave(app, cookie, "no-es-un-uuid")))
    pool.conn.reservas.bookings[0]["status"] = "cancelled"
    r.append((RESERVAR, await _reservar_con_clave(app, cookie)))
    for forzado in ("reintentar", "pedido_invalido"):
        pool.conn.reservas.resultado_forzado_clave = forzado
        r.append((RESERVAR, await _reservar_con_clave(app, cookie, OTRA_CLAVE, inicio=LUNES_11)))
    # Cambios de turno: 409 fuera de plazo y 404 de un turno que no es de la persona.
    app, pool, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    r.append((CANCELAR, await _cancelar(app, cookie, turno)))
    r.append((MOVER, await _mover(app, cookie, turno, OTRO_HORARIO)))
    r.append((HUECOS_DE_TURNO, await _huecos(app, cookie, turno)))
    for ruta, llamada in (
        (CANCELAR, lambda a, c: _cancelar(a, c, RESERVA)),
        (MOVER, lambda a, c: _mover(a, c, RESERVA, OTRO_HORARIO)),
        (HUECOS_DE_TURNO, lambda a, c: _huecos(a, c, RESERVA)),
    ):
        r.append((ruta, await llamada(app, cookie)))
    # Los propios datos: 403 sin código reciente (ver y borrar) y el borrado bien hecho (204 con cookie borrada).
    for ruta in (VER_DATOS, BORRAR_DATOS):
        app, pool = _escenario()
        token = await _sesion_abierta(app)
        pool.conn.acceso.avanzar(11 * 60)
        r.append((ruta, await _pedir_a(app, _base(ruta, **_con_cookie(token)))))
    app, pool = _escenario()
    token = await _sesion_abierta(app)
    r.append((BORRAR_DATOS, await _pedir_a(app, _base(BORRAR_DATOS, **_con_cookie(token)))))
    r.extend(await _de_la_lista_de_espera())
    # Editar nombre y teléfono: cada dato que no sirve. Pedir el cambio de email: email sin forma o sin cambios.
    app, pool = _escenario()
    token = await _sesion_abierta(app)
    for cuerpo in ({}, {"nombre": " "}, {"telefono": "123"}):
        r.append((EDITAR_DATOS, await _pedir_a(app, _con(_base(EDITAR_DATOS, **_con_cookie(token)), json=cuerpo))))
    for email in ("sin-forma", EMAIL):
        pedido = _con(_base(PEDIR_CAMBIO, **_con_cookie(token)), json={"email": email, "turnstile_token": "captcha"})
        r.append((PEDIR_CAMBIO, await _pedir_a(app, pedido)))
    pedido = _con(_base(CONFIRMAR_CAMBIO, **_con_cookie(token)), json={"email": "sin-forma", "codigo": "123456"})
    r.append((CONFIRMAR_CAMBIO, await _pedir_a(app, pedido)))
    app.state.turnstile.valido = False
    r.append((PEDIR_CAMBIO, await _pedir_a(app, _base(PEDIR_CAMBIO, **_con_cookie(token)))))
    pool.conn.acceso.avanzar(11 * 60)
    for ruta in (EDITAR_DATOS, PEDIR_CAMBIO):
        r.append((ruta, await _pedir_a(app, _base(ruta, **_con_cookie(token)))))
    # Editar en bucle: el tope de cambios por ficha y por hora.
    app, _ = _escenario()
    token = await _sesion_abierta(app)
    for n in range(MAX_CAMBIOS_DE_DATOS_HORA + 1):
        pedido = _con(_base(EDITAR_DATOS, **_con_cookie(token)), json={"nombre": f"Ana {n % 2}"})
        respuesta = await _pedir_a(app, pedido)
    r.append((EDITAR_DATOS, respuesta))
    # Tope de pedidos de código del cambio.
    app, _ = _escenario(limite_codigos_por_email=1)
    token = await _sesion_abierta(app)
    await _pedir_a(app, _base(PEDIR_CAMBIO, **_con_cookie(token)))
    r.append((PEDIR_CAMBIO, await _pedir_a(app, _base(PEDIR_CAMBIO, **_con_cookie(token)))))
    # Confirmar: email de otra ficha, código que no sirve, tope de intentos y el cambio hecho (con su cookie).
    app, _ = _escenario()
    await _sesion_abierta(app, email="otra.persona@ejemplo.test")
    token = await _sesion_abierta(app)
    for email in ("otra.persona@ejemplo.test", EMAIL_NUEVO):
        pedido = _base(PEDIR_CAMBIO, **_con_cookie(token))
        await _pedir_a(app, _con(pedido, json={"email": email, "turnstile_token": "captcha"}))
        codigo = app.state.cliente_email.ultimo_codigo()
        pedido = _base(CONFIRMAR_CAMBIO, **_con_cookie(token))
        if email == EMAIL_NUEVO:
            malo = _con(pedido, json={"email": email, "codigo": _equivocado(codigo)})
            malo["headers"] = {**malo["headers"], "CF-Connecting-IP": ATACANTE}
            for _ in range(4):
                r.append((CONFIRMAR_CAMBIO, await _pedir_a(app, malo)))
        r.append((CONFIRMAR_CAMBIO, await _pedir_a(app, _con(pedido, json={"email": email, "codigo": codigo}))))
    # /health sin base.
    app, pool = _escenario()
    pool.conn.error = OSError("base caída")
    pool.error_al_adquirir = OSError("base caída")
    r.append((SALUD, await http(app).get("/health")))
    return r


async def _de_la_lista_de_espera() -> list[tuple[tuple[str, str], httpx.Response]]:
    r: list[tuple[tuple[str, str], httpx.Response]] = []
    cuerpo = CUERPOS_VALIDOS[ANOTARSE]
    app, pool = _escenario()
    cookie = await _entrar(app)

    async def anotar(**cambios) -> None:
        r.append((ANOTARSE, await _pedir_a(app, _con(_base(ANOTARSE, **cookie), json={**cuerpo, **cambios}))))

    await anotar(version_politica="vieja")
    await anotar(dia="2026-11-01")
    await anotar(servicio_id=RESERVA)
    for n in range(MAX_PEDIDOS_ACTIVOS + 1):
        await anotar(dia=f"2026-11-{9 + n:02d}")
    await anotar()
    for n in range(MAX_PEDIDOS_IP_HORA):
        for pedido in pool.conn.reservas.pedidos:
            pedido["estado"] = "cancelado"
        await anotar(dia=f"2026-11-{17 + n:02d}")
    r.append((BORRAR_PEDIDO, await _pedir_a(app, _base(BORRAR_PEDIDO, **cookie))))
    # El enlace: 404 y 429 al leer; 403, 404, 409 y 429 al tomarlo.
    app, pool, cookie, _, _, token = await _con_aviso()
    r.append((VER_AVISO, await _leer(app, token)))
    otra = await _entrar(app, email="otra.persona@ejemplo.test")
    r.append((TOMAR_HUECO, await _confirmar(app, otra, token)))
    pool.conn.acceso.candados_ocupados = True  # otra reserva de la misma red en curso
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, token)))
    pool.conn.acceso.candados_ocupados = False
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, token)))
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, token)))
    for _ in range(11):
        r.append((VER_AVISO, await _leer(app, "B" * 43)))
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, token)))
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, "B" * 43)))
    app, pool, cookie, _, _, _ = await _con_aviso()
    r.append((TOMAR_HUECO, await _confirmar(app, cookie, "B" * 43)))
    return r


CUERPOS_HOSTILES: dict[str, bytes] = {
    "no_utf8": b"\xff",
    "mal_formado": b'{"email": ',
    "profundidad": b"[" * 5000 + b"]" * 5000,
    "nan": b'{"email": NaN, "codigo": Infinity}',
    "infinito": b'{"inicio": -Infinity}',
    "surrogate_suelto": b'{"email": "\\ud800", "codigo": "\\udc00"}',
    "claves_repetidas": b'{"email": "a@ejemplo.test", "email": "b@ejemplo.test", "codigo": "123456", "codigo": "1"}',
    "vacio": b"",
    "no_es_objeto": b"[1, 2]",
}
CON_CUERPO = [CODIGOS, SESION, REAUTENTICAR, RESERVAR, MOVER, DENUNCIAR, ANOTARSE, VER_AVISO, TOMAR_HUECO]
CON_CUERPO += [EDITAR_DATOS, PEDIR_CAMBIO, CONFIRMAR_CAMBIO, *RUTAS_DEL_ENLACE]


async def _hostiles() -> list[tuple[tuple[str, str], str, httpx.Response]]:
    """Cuerpos que nadie debería mandar, a cada ruta con cuerpo, con y sin sesión y con distintos tipos de contenido."""
    respuestas = []
    for ruta in CON_CUERPO:
        app, _ = _escenario()
        cookie = await _entrar(app)
        for con_sesion in (False, True):
            base = _base(ruta, **(cookie if con_sesion else {}))
            base.pop("json", None)
            for nombre, cuerpo in CUERPOS_HOSTILES.items():
                encabezados = {**base["headers"], "Content-Type": "application/json"}
                pedido = _con(base, content=cuerpo, headers=encabezados)
                respuestas.append((ruta, nombre, await _pedir_a(app, pedido)))
            otros = {"sin_tipo": None, "texto": "text/plain", "formulario": "application/x-www-form-urlencoded"}
            for nombre, tipo in otros.items():
                encabezados = {k: v for k, v in base["headers"].items() if k.lower() != "content-type"}
                if tipo:
                    encabezados["Content-Type"] = tipo
                pedido = _con(base, content=b'{"email": "ana@ejemplo.test"}', headers=encabezados)
                respuestas.append((ruta, nombre, await _pedir_a(app, pedido)))
    return respuestas


def _observar(ruta: tuple[str, str], respuesta: httpx.Response) -> Observada:
    cuerpo = respuesta.json() if respuesta.content else None
    codigo = cuerpo["detail"].get("codigo") if isinstance(cuerpo, dict) and "detail" in cuerpo else None
    if isinstance(cuerpo, dict) and "estado" in cuerpo and ruta == SALUD:
        codigo = cuerpo["estado"]
    encabezados = {n: respuesta.headers[n] for n in ENCABEZADOS_A_COMPARAR if n in respuesta.headers}
    return Observada(ruta, respuesta.status_code, codigo, cuerpo, encabezados)


async def _del_enlace() -> list[tuple[tuple[str, str], httpx.Response]]:
    """Los errores propios del enlace de un turno: 404 y 429 en las cinco rutas y el 409 de las que escriben."""
    r: list[tuple[tuple[str, str], httpx.Response]] = []

    async def pedir(app, ruta, token, **mas) -> None:
        r.append((ruta, await _pedir_a(app, _con(_base(ruta), json={**CUERPOS_VALIDOS[ruta], "token": token, **mas}))))

    for ruta in RUTAS_DEL_ENLACE:
        app, pool, _, token = _con_enlace()
        await pedir(app, ruta, "B" * 43)
        for _ in range(MAX_FALLOS_ENLACE_IP_HORA):
            await pedir(app, ruta, "B" * 43)
        app, pool, turno, token = _con_enlace(estado="pending")
        if ruta == CONFIRMAR_ENLACE:
            turno["pending_expires_at"] = pool.conn.reservas.ahora
        else:
            pool.conn.reservas.settings[TENANT_A] = {"cancelacion_plazo_horas": "240"}
        if ruta != VER_ENLACE:
            await pedir(app, ruta, token)
    app, pool, turno, token = _con_enlace()
    pool.conn.reservas.agregar_turno(
        TENANT_A, turno["end_customer_id"], SERVICIO_1, PROFESIONAL_1, datetime.fromisoformat(LUNES_11)
    )
    await pedir(app, MOVER_ENLACE, token)
    return r


async def recorrer() -> list[Observada]:
    """Provoca las respuestas de todas las rutas y las devuelve."""
    observadas = []
    for ruta in RUTAS_DE_NEGOCIO:
        for respuesta in await _comunes(ruta):
            observadas.append(_observar(ruta, respuesta))
    for ruta, respuesta in [*await _especificas(), *await _del_enlace()]:
        observadas.append(_observar(ruta, respuesta))
    for ruta, _, respuesta in await _hostiles():
        observadas.append(_observar(ruta, respuesta))
    return observadas


# --- Verificaciones --------------------------------------------------------------------------------------------


def _operacion(contrato: dict, ruta: tuple[str, str]) -> dict:
    return contrato["paths"][ruta[1]][ruta[0]]


def verificar_estados_declarados(contrato: dict) -> None:
    """Los estados no exitosos que cada ruta declara son exactamente los de la tabla."""
    assert {(m, r) for r, ops in contrato["paths"].items() for m in ops} == set(TABLA)
    for ruta, esperados in TABLA.items():
        declarados = {int(e) for e in _operacion(contrato, ruta)["responses"] if int(e) >= 300}
        assert declarados == set(esperados), f"{ruta}: declara {sorted(declarados)}, la tabla {sorted(esperados)}"


def verificar_observadas(contrato: dict, observadas: list[Observada]) -> None:
    """Todo lo devuelto está declarado, y todo lo declarado (estado y encabezado) se vio al menos una vez."""
    vistos: dict[tuple[str, str], dict[int, set[str | None]]] = {}
    encabezados_vistos: dict[tuple[tuple[str, str], int], set[str]] = {}
    for o in observadas:
        declaradas = _operacion(contrato, o.ruta)["responses"]
        assert str(o.estado) in declaradas, f"{o.ruta}: devolvió {o.estado} ({o.codigo}) y no lo declara"
        declarados = {n.lower() for n in declaradas[str(o.estado)].get("headers", {})}
        sobrantes = set(o.encabezados) - declarados
        assert not sobrantes, f"{o.ruta} {o.estado}: la respuesta trae {sorted(sobrantes)} y no lo declara"
        vistos.setdefault(o.ruta, {}).setdefault(o.estado, set()).add(o.codigo)
        encabezados_vistos.setdefault((o.ruta, o.estado), set()).update(o.encabezados)
    for ruta, operacion in ((r, _operacion(contrato, r)) for r in TABLA):
        for estado, respuesta in operacion["responses"].items():
            if int(estado) < 300 and "headers" not in respuesta:
                continue
            for encabezado in respuesta.get("headers", {}):
                assert encabezado.lower() in encabezados_vistos.get((ruta, int(estado)), set()), (
                    f"{ruta} {estado}: declara {encabezado} y ninguna respuesta lo trajo"
                )
    for ruta, esperados in TABLA.items():
        for estado, codigos in esperados.items():
            provocados = vistos.get(ruta, {}).get(estado, set())
            assert codigos <= provocados, f"{ruta} {estado}: no se provocó {sorted(codigos - provocados)}"


def verificar_formas(app, observadas: list[Observada]) -> None:
    """El cuerpo de cada error cumple el modelo que la ruta declara para ese estado."""
    modelos = {(m.lower(), r.path): r for r in _rutas(app) for m in r.methods if m != "HEAD"}
    for o in observadas:
        if o.estado < 300 and o.estado != 301:
            continue
        declarado = modelos[o.ruta].responses[o.estado]["model"]
        TypeAdapter(declarado).validate_python(o.cuerpo)
        if o.ruta != SALUD:
            assert set(o.cuerpo) == {"detail"} and {"codigo", "mensaje"} <= set(o.cuerpo["detail"]), o


@pytest.fixture(scope="module")
async def observadas() -> list[Observada]:
    return await recorrer()


@pytest.fixture(scope="module")
def app():
    return app_de_prueba()[0]


@pytest.fixture(scope="module")
def contrato(app) -> dict:
    return app.openapi()


def test_la_tabla_cubre_todas_las_rutas_y_los_estados_declarados_son_los_de_la_tabla(contrato):
    verificar_estados_declarados(contrato)


def test_el_recorrido_provoca_cada_estado_y_codigo_de_la_tabla_y_todo_lo_devuelto_esta_declarado(contrato, observadas):
    assert len(observadas) > 100
    verificar_observadas(contrato, observadas)


def test_el_cuerpo_de_cada_error_cumple_el_modelo_declarado_para_su_estado(app, observadas):
    verificar_formas(app, observadas)


def test_el_500_de_una_excepcion_real_cumple_la_forma_unica(observadas):
    quinientos = [o for o in observadas if o.estado == 500]
    assert {o.ruta for o in quinientos} == set(RUTAS_DE_NEGOCIO)
    for o in quinientos:
        assert o.cuerpo == {"detail": {"codigo": "error_interno", "mensaje": "Error interno del servidor."}}


def test_el_borrado_de_cookie_solo_se_declara_donde_ocurre(contrato, observadas):
    por_codigo = {(o.ruta, o.estado, o.codigo): o for o in observadas}
    # La cookie se borra con la sesión inválida y con ninguna otra respuesta 401.
    for (_, estado, codigo), o in por_codigo.items():
        if estado == 401:
            assert ("set-cookie" in o.encabezados) == (codigo == "sesion_invalida"), o
    assert "headers" not in _operacion(contrato, SESION)["responses"]["401"]
    for ruta in RUTAS_CON_SESION + [REAUTENTICAR]:
        assert "Set-Cookie" in _operacion(contrato, ruta)["responses"]["401"]["headers"]


def test_quitar_un_estado_o_un_encabezado_declarado_de_cualquier_ruta_hace_fallar_la_verificacion(contrato, observadas):
    mutaciones = 0
    for ruta in TABLA:
        for estado, respuesta in _operacion(contrato, ruta)["responses"].items():
            if int(estado) >= 300:
                roto = copy.deepcopy(contrato)
                del _operacion(roto, ruta)["responses"][estado]
                with pytest.raises(AssertionError):
                    verificar_estados_declarados(roto)
                with pytest.raises(AssertionError):
                    verificar_observadas(roto, observadas)
                mutaciones += 1
            for encabezado in respuesta.get("headers", {}):
                roto = copy.deepcopy(contrato)
                del _operacion(roto, ruta)["responses"][estado]["headers"][encabezado]
                with pytest.raises(AssertionError):
                    verificar_observadas(roto, observadas)
                mutaciones += 1
    # Un estado nuevo que el servicio no devuelve tampoco se acepta.
    for ruta in TABLA:
        roto = copy.deepcopy(contrato)
        _operacion(roto, ruta)["responses"]["418"] = {"description": "no existe"}
        with pytest.raises(AssertionError):
            verificar_estados_declarados(roto)
        mutaciones += 1
    print(f"\nmutaciones detectadas: {mutaciones} en {len(TABLA)} rutas")
    assert mutaciones > 150


CON_SESION_Y_CUERPO = (
    RESERVAR,
    MOVER,
    REAUTENTICAR,
    EDITAR_DATOS,
    PEDIR_CAMBIO,
    CONFIRMAR_CAMBIO,
    ANOTARSE,
    TOMAR_HUECO,
)


async def test_los_cuerpos_hostiles_dan_422_o_401_y_nunca_500():
    hostiles = await _hostiles()
    assert len(hostiles) == len(CON_CUERPO) * 2 * (len(CUERPOS_HOSTILES) + 3)
    for ruta, nombre, respuesta in hostiles:
        o = _observar(ruta, respuesta)
        assert o.estado != 500, (ruta, nombre)
        if o.estado == 401:
            assert o.codigo == "sesion_invalida" and ruta in CON_SESION_Y_CUERPO, (ruta, nombre)
        elif o.estado == 422:
            assert o.codigo == "parametros_invalidos", (ruta, nombre)
        else:
            # Lo único válido que puede salir de estos cuerpos: JSON que el modelo acepta (claves repetidas: vale la
            # última) o un cuerpo que supera el tope.
            assert o.estado in {202, 413} or (o.estado == 401), (ruta, nombre, o.estado)
    # No UTF-8 en las rutas con modelo de FastAPI: 422 y no el 400 genérico.
    for ruta in (CODIGOS, SESION, DENUNCIAR, VER_AVISO):
        r = next(r for q, n, r in hostiles if q == ruta and n == "no_utf8")
        assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    # Las rutas con sesión miran la sesión antes que el cuerpo: sin ella 401, con ella el mismo 422.
    for ruta in CON_SESION_Y_CUERPO:
        estados = sorted(
            (r.status_code, r.json()["detail"]["codigo"]) for q, n, r in hostiles if q == ruta and n == "no_utf8"
        )
        assert estados == [(401, "sesion_invalida"), (422, "parametros_invalidos")], ruta


async def test_el_400_solo_existe_como_turnstile_invalido(observadas):
    assert {o.codigo for o in observadas if o.estado == 400} == {"turnstile_invalido"}


async def test_las_respuestas_que_no_son_de_una_ruta_tienen_la_forma_documentada():
    app, _ = _escenario()
    cliente = http(app)
    for metodo, url in (
        ("GET", "/inexistente"),
        ("GET", "/negocios/sol/"),
        ("POST", "/negocios/sol"),
        ("POST", "/health"),
    ):
        r = await cliente.request(metodo, url, headers=_encabezados())
        assert r.status_code in {404, 405}, (metodo, url, r.status_code)
        assert r.json()["detail"]["codigo"] in {"no_encontrado", "metodo_no_permitido"}
        assert "location" not in r.headers
    permitido = await cliente.options(
        "/negocios/sol", headers={"Origin": ORIGEN, "Access-Control-Request-Method": "GET"}
    )
    ajeno = await cliente.options(
        "/negocios/sol", headers={"Origin": "https://otro.ejemplo.test", "Access-Control-Request-Method": "GET"}
    )
    assert (permitido.status_code, permitido.text) == (200, "OK")
    assert (ajeno.status_code, ajeno.text) == (400, "Disallowed CORS origin")
    assert "access-control-allow-origin" not in ajeno.headers
