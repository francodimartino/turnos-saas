"""Sentry sin datos personales (ARCHITECTURE.md §6.1): los datos viven en EE.UU."""

import copy
import hmac
import re
from functools import partial
from typing import Any

import sentry_sdk

from .pii import limpiar_valor

# Encabezados y variables del pedido que llevan la IP del cliente (`X-Forwarded-For` y `X-Real-IP` ya los oculta el SDK,
# pero no `CF-Connecting-IP`, `True-Client-IP`, `Forwarded`...). Se comparan en minúscula y con `-` o `_` indistintos.
_CLAVE_CON_IP = re.compile(
    r"(^|[-_])ip($|[-_])|forwarded|remote[-_]?addr|connecting[-_]?ip|client[-_]?ip|real[-_]?ip|true[-_]?client"
)


def _sin_ip_del_cliente(valor: Any) -> Any:
    """Quita, en cualquier nivel de `request` (encabezados, env), las claves que llevan la IP del cliente."""
    if isinstance(valor, dict):
        return {k: _sin_ip_del_cliente(v) for k, v in valor.items() if not _es_clave_con_ip(k)}
    if isinstance(valor, list | tuple):
        # Encabezados como lista de pares [nombre, valor].
        return [
            _sin_ip_del_cliente(v)
            for v in valor
            if not (isinstance(v, list | tuple) and len(v) == 2 and _es_clave_con_ip(v[0]))
        ]
    return valor


def _es_clave_con_ip(clave: Any) -> bool:
    return isinstance(clave, str) and _CLAVE_CON_IP.search(clave.lower()) is not None


def _normal(nombre: str) -> str:
    return nombre.lower().replace("_", "-")


def _es_el_secreto(valor: Any, secreto: bytes) -> bool:
    """Compara en tiempo constante, sin registrar nada del valor."""
    return isinstance(valor, str) and hmac.compare_digest(valor.encode("utf-8", "replace"), secreto)


def _sin_cabecera_secreta(valor: Any, nombre: str, secreto: bytes) -> Any:
    """Quita, en cualquier nivel, la cabecera de nombre `nombre` (el operador lo elige, ningún denylist lo conoce) y
    todo valor igual al secreto aunque venga bajo otro nombre."""
    if isinstance(valor, dict):
        return {
            k: _sin_cabecera_secreta(v, nombre, secreto)
            for k, v in valor.items()
            if not (isinstance(k, str) and _normal(k) == nombre) and not _es_el_secreto(v, secreto)
        }
    if isinstance(valor, list | tuple):
        return [
            _sin_cabecera_secreta(v, nombre, secreto)
            for v in valor
            if not (
                isinstance(v, list | tuple)
                and len(v) == 2
                and ((isinstance(v[0], str) and _normal(v[0]) == nombre) or _es_el_secreto(v[1], secreto))
            )
            and not _es_el_secreto(v, secreto)
        ]
    return valor


def _sin_cabeceras_por_nombre(valor: Any, nombres: frozenset[str]) -> Any:
    """Quita, en cualquier nivel, las claves y los pares `[nombre, valor]` de nombre (normalizado) en `nombres`."""
    if isinstance(valor, dict):
        return {
            k: _sin_cabeceras_por_nombre(v, nombres)
            for k, v in valor.items()
            if not (isinstance(k, str) and _normal(k) in nombres)
        }
    if isinstance(valor, list | tuple):
        return [
            _sin_cabeceras_por_nombre(v, nombres)
            for v in valor
            if not (isinstance(v, list | tuple) and len(v) == 2 and isinstance(v[0], str) and _normal(v[0]) in nombres)
        ]
    return valor


def _sin_query_del_pedido(evento: dict[str, Any]) -> None:
    """Quita el querystring del pedido y de las URLs del evento (`request`, breadcrumbs de pedidos HTTP).

    Los filtros por clave no alcanzan: una búsqueda (`?busqueda=<nombre>`, `?q=...`) lleva datos de la persona bajo
    cualquier nombre de parámetro. La ruta y el método alcanzan para diagnosticar.
    """
    pedido = evento.get("request")
    if isinstance(pedido, dict):
        pedido.pop("query_string", None)
        if isinstance(pedido.get("url"), str):
            pedido["url"] = pedido["url"].split("?", 1)[0].split("#", 1)[0]
    migas = evento.get("breadcrumbs")
    migas = migas.get("values") if isinstance(migas, dict) else migas
    for miga in migas if isinstance(migas, list) else []:
        datos = miga.get("data") if isinstance(miga, dict) else None
        if not isinstance(datos, dict):
            continue
        datos.pop("http.query", None)
        datos.pop("http.fragment", None)
        for clave in ("url", "http.url"):
            if isinstance(datos.get(clave), str):
                datos[clave] = datos[clave].split("?", 1)[0].split("#", 1)[0]


def sentry_before_send(
    evento: Any,
    hint: Any = None,
    *,
    cabecera_secreta: tuple[str, str] | None = None,
    cabeceras_ocultas: tuple[str, ...] = (),
) -> Any:
    """Copia del evento sin teléfono, nombre, channel_user_id ni cuerpos de mensajes (cualquier nivel), sin los
    encabezados del pedido que llevan la IP del cliente, y con teléfonos, emails e IPv4 dentro de textos reemplazados
    por '[filtrado]'. Con `cabecera_secreta=(nombre, valor)` quita además esa cabecera del pedido y todo valor igual
    al secreto. `cabeceras_ocultas` son nombres de cabeceras cuyo valor no se conoce de antemano (varía por cliente):
    se quitan del pedido por nombre. Un evento anidado más allá del límite de recursión se descarta (`None`)."""
    try:
        copia = copy.deepcopy(evento)
        if isinstance(copia, dict):
            _sin_query_del_pedido(copia)
        if isinstance(copia, dict) and "request" in copia:
            copia["request"] = _sin_ip_del_cliente(copia["request"])
            if cabecera_secreta:
                nombre, secreto = cabecera_secreta
                copia["request"] = _sin_cabecera_secreta(copia["request"], _normal(nombre), secreto.encode("utf-8"))
            if cabeceras_ocultas:
                copia["request"] = _sin_cabeceras_por_nombre(
                    copia["request"], frozenset(_normal(n) for n in cabeceras_ocultas)
                )
        return limpiar_valor(copia)
    except RecursionError:
        # Estructura tan anidada que no se puede recorrer: el evento se descarta antes que salir sin filtrar.
        return None


def iniciar_sentry(
    dsn: str | None,
    servicio: str,
    *,
    cuerpos_de_pedidos: bool = True,
    cabecera_secreta: tuple[str, str] | None = None,
    cabeceras_ocultas: tuple[str, ...] = (),
) -> bool:
    """Inicializa Sentry. Con DSN vacío no hace nada (dev/test). Devuelve si inicializó.

    Con `cuerpos_de_pedidos=False` el evento nunca lleva el cuerpo del pedido: un servicio público que recibe emails,
    códigos y tokens de captcha en el cuerpo no puede depender de que cada clave esté en `PII_CAMPOS`.

    `cabecera_secreta=(nombre, valor)` es la cabecera de origen exclusivo de Cloudflare: su nombre lo elige el operador,
    así que ninguna lista fija la cubre; `before_send` la quita del pedido (y todo valor igual al secreto).
    `cabeceras_ocultas` son nombres de cabeceras que el servicio recibe con un secreto distinto por cliente.
    """
    if not dsn:
        return False
    opciones: dict[str, Any] = {}
    filtro: Any = sentry_before_send
    if cabecera_secreta or cabeceras_ocultas:
        filtro = partial(sentry_before_send, cabecera_secreta=cabecera_secreta, cabeceras_ocultas=cabeceras_ocultas)
    if not cuerpos_de_pedidos:
        opciones["max_request_body_size"] = "never"
    sentry_sdk.init(
        dsn=dsn,
        send_default_pii=False,
        include_local_variables=False,
        before_send=filtro,
        server_name=servicio,
        **opciones,
    )
    return True


def reportar_a_sentry(descripcion: str, **etiquetas: Any) -> None:
    """Reporta un fallo a Sentry con etiquetas (ids internos como `tenant_id`, un motivo corto), nunca datos del
    cliente: ni el texto del aviso, ni el destinatario, ni el token."""
    with sentry_sdk.new_scope() as scope:
        for clave, valor in etiquetas.items():
            scope.set_tag(clave, str(valor))
        sentry_sdk.capture_message(descripcion, level="error")
