"""Ningún backend consulta un destino fuera de la lista permitida ni una URL que venga de afuera sin validarla.

Es un análisis estático del código de producción (sin tests, scripts ni herramientas):

- todo literal `http(s)://` es de un host permitido (Google, Telegram, Resend, Turnstile; el de Supabase sale de la
  configuración y se valida al arrancar);
- ninguna librería HTTP aparte de `httpx` y ningún `follow_redirects=True` (una redirección a un host no permitido o a
  una IP interna no se seguiría);
- toda función con un parámetro que es una URL y que hace un pedido HTTP valida el destino con `validar_destino` o
  `validar_url`, o está en la lista de las auditadas: arman la URL a partir de constantes y de la configuración, no de
  datos del usuario.
"""

import ast
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from git_aislado import run_git
from turnos_seguridad_http import HOSTS_EXTERNOS_FIJOS, DestinoProhibido, validar_url

RAIZ = Path(__file__).resolve().parent.parent
METODOS_HTTP = {"get", "post", "put", "patch", "delete", "head", "request", "stream", "send"}
LIBRERIAS_PROHIBIDAS = {"requests", "aiohttp", "urllib3", "urllib.request", "http.client", "pycurl", "httplib2"}
NOMBRE_DE_URL = re.compile(r"(url|uri|href|enlace)\w*|\w*_(url|uri)")
VALIDADORES = {"validar_destino", "validar_url"}
# (archivo, función) cuya URL se arma con constantes y configuración de despliegue, nunca con datos del usuario.
AUDITADAS = {
    # `url` es la ruta que arma el propio cliente de Storage sobre su URL base configurada.
    ("apps/shared/turnos_almacenamiento/cliente.py", "_pedir"),
}

# (archivo, host) de direcciones que se le entregan a una persona para que las abra en su navegador: el servidor no las
# consulta, así que no van a la lista de destinos permitidos.
ENLACES_PARA_PERSONAS = {
    # enlace que abre WhatsApp con el mensaje escrito
    ("apps/dashboard-backend/dashboard_backend/textos_mensajes.py", "wa.me"),
    # origen de la web pública (configurable con WEB_ORIGIN) para los enlaces que van dentro del mensaje
    ("apps/dashboard-backend/dashboard_backend/config.py", "agendemos.ar"),
    # la misma, para el enlace del aviso de cambio de persona que manda el enviador
    ("apps/enviador/enviador_app/config.py", "agendemos.ar"),
}


def _produccion() -> list[Path]:
    salida = run_git("ls-files", "-z", "*.py", cwd=RAIZ).stdout
    archivos = []
    for relativa in salida.split("\0"):
        partes = relativa.split("/")
        nombre = partes[-1]
        if not relativa or partes[0] in ("tests", "scripts", "tools") or "tests" in partes:
            continue
        if nombre.startswith(("test_", "soporte", "conftest")):
            continue
        if (RAIZ / relativa).is_file():
            archivos.append(RAIZ / relativa)
    return archivos


def _relativa(ruta: Path) -> str:
    return ruta.relative_to(RAIZ).as_posix()


def _docstrings(arbol: ast.AST) -> set[int]:
    ids = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            primero = nodo.body[0] if nodo.body else None
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant):
                ids.add(id(primero.value))
    return ids


def test_el_analisis_ve_codigo_de_produccion():
    nombres = {_relativa(r) for r in _produccion()}
    assert "apps/shared/turnos_email/cliente.py" in nombres
    assert "platform/packages/platform_calendar/platform_calendar/google.py" in nombres
    assert not any("/tests/" in n for n in nombres)


def test_todo_literal_de_url_apunta_a_un_host_permitido():
    prohibidos = []
    vistos = 0
    for ruta in _produccion():
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        docs = _docstrings(arbol)
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in docs:
                for url in re.findall(r"https?://[^\s\"'<>]+", nodo.value):
                    vistos += 1
                    host = (urlsplit(url).hostname or "").lower()
                    if host not in HOSTS_EXTERNOS_FIJOS and (_relativa(ruta), host) not in ENLACES_PARA_PERSONAS:
                        prohibidos.append(f"{_relativa(ruta)}:{nodo.lineno} {host}")
    assert vistos >= 5
    assert not prohibidos, "URL fija a un host fuera de la lista permitida: " + ", ".join(prohibidos)


def test_las_urls_fijas_de_los_clientes_externos_pasan_la_validacion():
    from platform_calendar import google
    from platform_notifications.telegram import BASE_URL_OFICIAL
    from turnos_email import ConfigEmail
    from turnos_proteccion_login.turnstile import SITEVERIFY_URL

    for url in (
        SITEVERIFY_URL,
        BASE_URL_OFICIAL,
        ConfigEmail.__dataclass_fields__["url_base"].default,
        google.URL_AUTORIZACION,
        google.URL_TOKEN,
        google.URL_REVOCACION,
        google.URL_EVENTOS,
    ):
        validar_url(url)


def test_el_buscador_rechaza_un_host_no_listado():
    with pytest.raises(DestinoProhibido):
        validar_url("https://evil.example/siteverify")


def test_solo_httpx_y_sin_seguir_redirecciones():
    hallazgos = []
    for ruta in _produccion():
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            modulos = []
            if isinstance(nodo, ast.Import):
                modulos = [a.name for a in nodo.names]
            elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                modulos = [nodo.module] + [f"{nodo.module}.{a.name}" for a in nodo.names]
            if any(m in LIBRERIAS_PROHIBIDAS or m.split(".")[0] in LIBRERIAS_PROHIBIDAS for m in modulos):
                hallazgos.append(f"{_relativa(ruta)}:{nodo.lineno} librería HTTP no admitida")
            es_redireccion = isinstance(nodo, ast.keyword) and nodo.arg == "follow_redirects"
            if es_redireccion and not (isinstance(nodo.value, ast.Constant) and nodo.value.value is False):
                hallazgos.append(f"{_relativa(ruta)}:{nodo.value.lineno} follow_redirects distinto de False")
    assert not hallazgos, "; ".join(hallazgos)


def _llama(funcion: ast.AST, nombres: set[str]) -> bool:
    for nodo in ast.walk(funcion):
        if isinstance(nodo, ast.Call):
            f = nodo.func
            nombre = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if nombre in nombres:
                return True
    return False


def funciones_con_url_que_piden(codigo: str) -> list[str]:
    """Nombres de las funciones con un parámetro-URL, que hacen un pedido HTTP y no validan el destino."""
    arbol = ast.parse(codigo)
    if not any(
        (isinstance(n, ast.Import) and any(a.name == "httpx" for a in n.names))
        or (isinstance(n, ast.ImportFrom) and n.module == "httpx")
        for n in ast.walk(arbol)
    ):
        return []
    sin_validar = []
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        parametros = [a.arg for a in nodo.args.args + nodo.args.kwonlyargs]
        if not any(NOMBRE_DE_URL.fullmatch(p) for p in parametros):
            continue
        if _llama(nodo, METODOS_HTTP) and not _llama(nodo, VALIDADORES):
            sin_validar.append(nodo.name)
    return sin_validar


def test_detecta_una_funcion_que_consulta_una_url_sin_validarla():
    peligrosa = (
        "import httpx\n"
        "async def traer(url):\n"
        "    async with httpx.AsyncClient() as c:\n"
        "        return await c.get(url)\n"
    )
    segura = (
        "import httpx\n"
        "from turnos_seguridad_http import validar_destino\n"
        "async def traer(url):\n"
        "    await validar_destino(url)\n"
        "    async with httpx.AsyncClient() as c:\n"
        "        return await c.get(url)\n"
    )
    sin_http = "def normalizar(url):\n    return url.strip()\n"
    assert funciones_con_url_que_piden(peligrosa) == ["traer"]
    assert funciones_con_url_que_piden(segura) == []
    assert funciones_con_url_que_piden(sin_http) == []


def test_ninguna_funcion_consulta_una_url_externa_sin_validarla():
    hallazgos = []
    for ruta in _produccion():
        for nombre in funciones_con_url_que_piden(ruta.read_text(encoding="utf-8")):
            if (_relativa(ruta), nombre) not in AUDITADAS:
                hallazgos.append(f"{_relativa(ruta)}::{nombre}")
    assert not hallazgos, "Función que consulta una URL recibida sin `validar_destino`: " + ", ".join(hallazgos)


def test_las_funciones_auditadas_siguen_existiendo():
    # Evita que la lista de excepciones acumule nombres de funciones que ya no están.
    existentes = set()
    for ruta in _produccion():
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
                existentes.add((_relativa(ruta), nodo.name))
    assert existentes >= AUDITADAS
