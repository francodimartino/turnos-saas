"""Soporte de la matriz de autorización: carga `contratos/autorizacion.json` y arma pedidos de prueba desde OpenAPI.

La matriz es un archivo de datos con, por servicio, cada endpoint (`"MÉTODO /ruta"`) y quién puede llamarlo. Los
roles son cuatro:

  - `anonimo`      sin credenciales.
  - `cliente_web`  cliente final con una sesión vigente (cookie) del negocio de la ruta.
  - `staff`        personal del negocio con sesión vigente; si el endpoint declara `permiso`, solo el que lo tiene.
  - `owner`        dueño del negocio.

Un endpoint puede declarar además `permiso` (una clave de `platform_auth.Permiso`) y `nota`. Quien no está en `acceso`
tiene que recibir 401, 403 o 404 y un cuerpo sin datos. Un servicio nuevo se agrega a `contratos/autorizacion.json` y a
`SERVICIOS` de `tests/test_matriz_autorizacion.py` (una clase que arma su app de prueba y sabe llamar como cada
rol); los tests parametrizados lo recorren sin más cambios.
"""

import json
import re
import uuid
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = RAIZ / "contratos" / "autorizacion.json"
ROLES = ("anonimo", "cliente_web", "staff", "owner")
CODIGOS_DE_RECHAZO = (401, 403, 404)
CLAVES_DEL_ERROR_DE_DOMINIO = {"detail"}
_METODOS = ("get", "post", "put", "patch", "delete")


def cargar_matriz() -> dict[str, Any]:
    return json.loads(ARCHIVO.read_text(encoding="utf-8"))


def endpoints_de(app: Any) -> set[str]:
    """Cada ruta publicada por la app como `"MÉTODO /ruta"` (las apps no sirven `/openapi.json`: se arma en proceso)."""
    return {
        f"{metodo.upper()} {ruta}"
        for ruta, operaciones in app.openapi()["paths"].items()
        for metodo in operaciones
        if metodo in _METODOS
    }


def _resolver(esquema: dict, documento: dict) -> dict:
    while "$ref" in esquema:
        esquema = documento["components"]["schemas"][esquema["$ref"].rsplit("/", 1)[1]]
    return esquema


def ejemplo(esquema: dict, documento: dict, profundidad: int = 0, nombre: str = "") -> Any:
    """Un valor válido y mínimo para el esquema: lo justo para que el pedido pase la validación del cuerpo."""
    esquema = _resolver(esquema, documento)
    if "anyOf" in esquema or "oneOf" in esquema:
        opciones = [o for o in esquema.get("anyOf", esquema.get("oneOf")) if o.get("type") != "null"]
        return ejemplo(opciones[0], documento, profundidad, nombre) if opciones else None
    if "allOf" in esquema:
        return ejemplo(esquema["allOf"][0], documento, profundidad, nombre)
    if "enum" in esquema:
        return esquema["enum"][0]
    if "const" in esquema:
        return esquema["const"]
    tipo = esquema.get("type")
    if tipo == "object" or "properties" in esquema:
        if profundidad > 4:
            return {}
        propiedades = esquema.get("properties", {})
        return {
            campo: ejemplo(propiedades[campo], documento, profundidad + 1, campo)
            for campo in esquema.get("required", [])
            if campo in propiedades
        }
    if tipo == "array":
        minimo = esquema.get("minItems", 0)
        return [ejemplo(esquema.get("items", {}), documento, profundidad + 1) for _ in range(minimo)]
    if tipo == "string":
        formato = esquema.get("format")
        if formato == "uuid":
            return str(uuid.uuid4())
        if formato == "date-time":
            return "2031-03-04T13:00:00+00:00"
        if formato == "date":
            return "2031-03-04"
        if formato == "email" or "email" in nombre:
            return "ana@ejemplo.test"
        if "pattern" in esquema:
            return _desde_patron(esquema["pattern"])
        return "x" * max(esquema.get("minLength", 1), 1)
    if tipo == "integer":
        return int(
            esquema.get("minimum", esquema.get("exclusiveMinimum", 0) + 1 if "exclusiveMinimum" in esquema else 1)
        )
    if tipo == "number":
        return float(esquema.get("minimum", 1))
    if tipo == "boolean":
        return True
    return None


def _desde_patron(patron: str) -> str:
    """Valores para los patrones que usan los esquemas del proyecto (teléfonos, horas, códigos de 6 dígitos)."""
    conocidos = {r"^([01]\d|2[0-3]):[0-5]\d$": "10:00", r"^\+[1-9]\d{7,14}$": "+5491155500101"}
    if patron in conocidos:
        return conocidos[patron]
    digitos = re.fullmatch(r"\^\[0-9\]\{(\d+)\}\$", patron)
    if digitos:
        return "1" * int(digitos.group(1))
    if re.search(r"\\d", patron):
        return "123456"
    return "x"


def pedido_de(app: Any, clave: str, valores: dict[str, str], cuerpo: Any = None) -> dict[str, Any]:
    """`url`, `params` y `json` de un pedido que pasa la validación de forma: solo la autorización puede rechazarlo.

    `valores` completa los parámetros de la ruta por nombre; los que falten reciben un uuid nuevo. `cuerpo` reemplaza al
    que arma el esquema cuando este no alcanza (reglas que el esquema no expresa).
    """
    metodo, ruta = clave.split(" ", 1)
    documento = app.openapi()
    operacion = documento["paths"][ruta][metodo.lower()]
    url = re.sub(r"\{([^}]+)\}", lambda m: valores.get(m.group(1), str(uuid.uuid4())), ruta)
    params = {
        p["name"]: ejemplo(p.get("schema", {}), documento)
        for p in operacion.get("parameters", [])
        if p["in"] == "query" and p.get("required")
    }
    contenido = operacion.get("requestBody", {}).get("content", {})
    if cuerpo is None and "application/json" in contenido:
        cuerpo = ejemplo(contenido["application/json"]["schema"], documento)
    return {"url": url, "params": params or None, "json": cuerpo}


def sin_datos(respuesta: Any) -> bool:
    """El rechazo no devuelve datos: cuerpo vacío o el error de dominio (`{"detail": {codigo, mensaje}}`)."""
    if not respuesta.content:
        return True
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return False
    if not isinstance(cuerpo, dict) or set(cuerpo) - CLAVES_DEL_ERROR_DE_DOMINIO:
        return False
    detalle = cuerpo.get("detail")
    return isinstance(detalle, str) or (isinstance(detalle, dict) and set(detalle) <= {"codigo", "mensaje"})


def endpoints_de_la_matriz(servicio: str) -> dict[str, dict]:
    return cargar_matriz()["servicios"][servicio]["endpoints"]


def diferencias(servicio: str, app: Any) -> tuple[list[str], list[str]]:
    """`(sin_matriz, sin_ruta)`: rutas de la app que no están en la matriz y entradas de la matriz que ya no existen."""
    reales = endpoints_de(app)
    declarados = set(endpoints_de_la_matriz(servicio))
    return sorted(reales - declarados), sorted(declarados - reales)
