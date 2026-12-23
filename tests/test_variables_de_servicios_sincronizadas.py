"""Las variables de entorno del web-backend y del enviador están sincronizadas en cuatro lugares.

Para cada servicio, el conjunto de variables que lee su `config.py` es el mismo que el de su `.env.example`, el de su
sección de `docs/deploy.md` y, salvo las que la fila de la doc marca "no está en el Blueprint", el de `render.yaml`.
Si alguien agrega, quita o renombra una variable en un solo lugar, un test falla.
"""

import ast
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
BLUEPRINT = {s["name"]: s for s in yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))["services"]}
DEPLOY = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")

NOMBRE_DE_VARIABLE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
MARCA_FUERA_DEL_BLUEPRINT = "no está en el Blueprint"

SERVICIOS: dict[str, dict[str, Any]] = {
    "turnos-web-backend": {
        "config": "apps/web-backend/web_backend/config.py",
        "env_example": "apps/web-backend/.env.example",
        # `LOGIN_IP_HEADER` la lee `turnos_config.encabezado_ip` y las de origen `turnos_seguridad_http.ConfigOrigen`,
        # no el `config.py` del servicio.
        "fuera_de_config": {"LOGIN_IP_HEADER", "ORIGEN_CABECERA_NOMBRE", "ORIGEN_CABECERA_SECRETO"},
    },
    "turnos-enviador": {
        "config": "apps/enviador/enviador_app/config.py",
        "env_example": "apps/enviador/.env.example",
        # La lee `platform_notifications.base_url_api`, no el `config.py`; solo existe para un simulador local.
        "fuera_de_config": {"TELEGRAM_API_BASE_URL"},
    },
}


def _constantes(arbol: ast.AST) -> dict[str, str]:
    return {
        nodo.targets[0].id: nodo.value.value
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Assign)
        and len(nodo.targets) == 1
        and isinstance(nodo.targets[0], ast.Name)
        and isinstance(nodo.value, ast.Constant)
        and isinstance(nodo.value.value, str)
    }


def variables_de_config(texto: str) -> set[str]:
    """Todo literal de texto con forma de variable de entorno (la doc del módulo no cuenta: no es una sola palabra)."""
    arbol = ast.parse(texto)
    return {
        n.value
        for n in ast.walk(arbol)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and NOMBRE_DE_VARIABLE.fullmatch(n.value)
    }


def obligatorias_de_config(texto: str) -> set[str]:
    """Variables que `config.py` pide con `obligatoria(entorno, <nombre>)` o `remitente_email(entorno, <nombre>)` (que
    también la exige), con el nombre literal o una constante."""
    arbol = ast.parse(texto)
    constantes = _constantes(arbol)
    nombres = set()
    for nodo in ast.walk(arbol):
        if (
            isinstance(nodo, ast.Call)
            and getattr(nodo.func, "id", None) in ("obligatoria", "remitente_email")
            and len(nodo.args) >= 2
        ):
            arg = nodo.args[1]
            if isinstance(arg, ast.Constant):
                nombres.add(arg.value)
            elif isinstance(arg, ast.Name):
                nombres.add(constantes[arg.id])
    return nombres


def variables_de_env_example(texto: str) -> set[str]:
    """Nombres de las líneas `NOMBRE=` (con o sin `#` delante: las opcionales van comentadas)."""
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)=", texto, re.M))


def seccion_de_servicio(doc: str, servicio: str) -> str:
    m = re.search(rf"^### {re.escape(servicio)}\n(.*?)(?=^#{{2,3}} |\Z)", doc, re.M | re.S)
    assert m, f"docs/deploy.md no tiene la sección '### {servicio}'"
    return m.group(1)


def filas_de_variables(seccion: str) -> dict[str, str]:
    """Para cada variable que abre una fila de la tabla (primera columna), el texto de la fila."""
    filas = {}
    for linea in seccion.splitlines():
        if not linea.startswith("|"):
            continue
        primera = linea.split("|")[1]
        for nombre in NOMBRE_DE_VARIABLE.findall(primera):
            filas[nombre] = linea
    return filas


def _leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def _de_la_config(nombre: str) -> set[str]:
    return variables_de_config(_leer(SERVICIOS[nombre]["config"])) | SERVICIOS[nombre]["fuera_de_config"]


def _del_blueprint(nombre: str) -> set[str]:
    return {v["key"] for v in BLUEPRINT[nombre]["envVars"]} - {"PYTHON_VERSION"}


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_la_config_tiene_variables_y_las_obligatorias_estan_en_el_blueprint(nombre):
    assert _de_la_config(nombre)
    obligatorias = obligatorias_de_config(_leer(SERVICIOS[nombre]["config"]))
    assert obligatorias and obligatorias <= _del_blueprint(nombre), obligatorias - _del_blueprint(nombre)


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_el_blueprint_no_declara_variables_que_la_config_no_lee(nombre):
    sobran = _del_blueprint(nombre) - _de_la_config(nombre)
    assert not sobran, f"render.yaml declara {sorted(sobran)} en {nombre} y su config.py no las lee"


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_env_example_lista_las_mismas_variables_que_la_config(nombre):
    ejemplo = variables_de_env_example(_leer(SERVICIOS[nombre]["env_example"]))
    assert ejemplo == _de_la_config(nombre), sorted(ejemplo ^ _de_la_config(nombre))


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_la_doc_tiene_una_fila_por_variable_de_la_config(nombre):
    filas = filas_de_variables(seccion_de_servicio(DEPLOY, nombre))
    assert set(filas) == _de_la_config(nombre), sorted(set(filas) ^ _de_la_config(nombre))


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_la_doc_marca_fuera_del_blueprint_exactamente_lo_que_no_esta_en_render_yaml(nombre):
    filas = filas_de_variables(seccion_de_servicio(DEPLOY, nombre))
    marcadas = {v for v, fila in filas.items() if MARCA_FUERA_DEL_BLUEPRINT in fila}
    assert marcadas == _de_la_config(nombre) - _del_blueprint(nombre), sorted(
        marcadas ^ (_de_la_config(nombre) - _del_blueprint(nombre))
    )


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_la_doc_marca_como_secreto_lo_que_el_blueprint_carga_sin_valor(nombre):
    filas = filas_de_variables(seccion_de_servicio(DEPLOY, nombre))
    for variable in BLUEPRINT[nombre]["envVars"]:
        clave = variable["key"]
        if variable.get("sync") is False and re.search(r"SECRET|KEY|PASSWORD|DATABASE_URL|DSN|HMAC", clave):
            assert filas[clave].rstrip().endswith("| Sí |"), f"{clave} debe figurar como secreto en la doc"


# --- Cómo falla la comparación (los tests de arriba usarían estas mismas funciones) -------------------------------


def test_se_detecta_una_variable_agregada_solo_en_la_config():
    config = 'obligatoria(entorno, "WEB_DATABASE_URL")\ntexto_opcional(entorno, "WEB_NUEVA_VARIABLE")\n'
    assert variables_de_config(config) == {"WEB_DATABASE_URL", "WEB_NUEVA_VARIABLE"}
    assert variables_de_config(config) != _de_la_config("turnos-web-backend")


def test_se_resuelve_una_obligatoria_dada_por_una_constante():
    texto = 'VARIABLE_DSN = "ENVIADOR_DATABASE_URL"\nx = obligatoria(entorno, VARIABLE_DSN)\n'
    assert obligatorias_de_config(texto) == {"ENVIADOR_DATABASE_URL"}


def test_la_doc_de_ejemplo_se_lee_por_filas():
    doc = (
        "### turnos-x\n\n| `A_B` | para qué | No |\n| `C_D`, `E_F` | otra | Sí |\n\n### turnos-y\n| `G_H` | x | No |\n"
    )
    assert set(filas_de_variables(seccion_de_servicio(doc, "turnos-x"))) == {"A_B", "C_D", "E_F"}
