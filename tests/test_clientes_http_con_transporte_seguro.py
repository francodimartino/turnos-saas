"""Todo `httpx.AsyncClient(` de producción de las aplicaciones sale por un transporte seguro.

Análisis estático de los `.py` versionados de `apps/` (sin tests): cada llamada a `AsyncClient(` tiene que pasar el
argumento `transport=`, que arma `turnos_seguridad_http.transporte_seguro_para` o `TransporteSeguro`. Un cliente sin
transporte hablaría con cualquier host, también con una IP privada o de metadatos. Los clientes que reciben su
transporte por parámetro (inyectado desde afuera) lo declaran con el mismo argumento.
"""

import ast
from pathlib import Path

import pytest
from git_aislado import run_git

RAIZ = Path(__file__).resolve().parent.parent
APLICACIONES = ("bot", "enviador", "jobs", "dashboard-backend", "admin-backend", "web-backend", "shared")


def _produccion() -> list[Path]:
    salida = run_git("ls-files", "-z", "apps/*.py", cwd=RAIZ).stdout
    archivos = []
    for relativa in salida.split("\0"):
        partes = relativa.split("/")
        if not relativa or "tests" in partes or partes[-1].startswith(("test_", "soporte", "conftest")):
            continue
        if len(partes) > 1 and partes[1] in APLICACIONES and (RAIZ / relativa).is_file():
            archivos.append(RAIZ / relativa)
    return archivos


def _produccion_platform() -> list[Path]:
    salida = run_git("ls-files", "-z", "platform/*.py", cwd=RAIZ).stdout
    archivos = []
    for relativa in salida.split("\0"):
        partes = relativa.split("/")
        if not relativa or "tests" in partes or partes[-1].startswith(("test_", "soporte", "conftest")):
            continue
        if (RAIZ / relativa).is_file():
            archivos.append(RAIZ / relativa)
    return archivos


def _es_none(nodo: ast.expr) -> bool:
    return isinstance(nodo, ast.Constant) and nodo.value is None


def _es_cliente_async(nodo: ast.Call) -> bool:
    func = nodo.func
    return (isinstance(func, ast.Attribute) and func.attr == "AsyncClient") or (
        isinstance(func, ast.Name) and func.id == "AsyncClient"
    )


def test_el_analisis_ve_los_clientes_de_las_aplicaciones():
    nombres = {r.relative_to(RAIZ).as_posix() for r in _produccion()}
    assert "apps/bot/turnos_bot/compartido.py" in nombres
    assert "apps/dashboard-backend/dashboard_backend/calendario.py" in nombres
    assert "apps/enviador/enviador_app/app.py" in nombres
    assert "apps/jobs/jobs_purga/__main__.py" in nombres


SEGUROS = ("transporte_seguro_para", "TransporteSeguro")
INSEGUROS = ("AsyncHTTPTransport", "HTTPTransport", "MockTransport", "AsyncBaseTransport")


def _nombre(nodo: ast.expr) -> str:
    func = nodo.func if isinstance(nodo, ast.Call) else nodo
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _llama_a_seguro(arbol: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and _nombre(n) in SEGUROS for n in ast.walk(arbol))


def _problema_de_transporte(nodo: ast.Call, arbol: ast.AST, *, es_platform: bool) -> str | None:
    """Por qué el `transport=` de un `AsyncClient(` no es seguro, o None si lo es.

    Seguro: una llamada directa a `transporte_seguro_para` / `TransporteSeguro`; o un valor que no es `None` ni un
    transporte real construido a mano (nombre, atributo o método que llega de afuera), siempre que, en `apps/`, el
    mismo módulo arme `transporte_seguro_para`/`TransporteSeguro` (de donde sale el valor). En `platform/` el valor es
    inyectado: quien lo recibe lo exige no nulo (`ValueError`), y `platform/` no puede importar `turnos_seguridad_http`.
    """
    transporte = [k for k in nodo.keywords if k.arg == "transport"]
    if not transporte:
        return "sin transport="
    valor = transporte[0].value
    if isinstance(valor, ast.Constant) and valor.value is None:
        return "transport=None"
    if isinstance(valor, ast.Call) and _nombre(valor) in SEGUROS:
        return None
    if _nombre(valor) in INSEGUROS:
        return f"transport={_nombre(valor)}(...) sin validar el destino"
    if not isinstance(valor, ast.Name | ast.Attribute | ast.Call | ast.IfExp):
        return "transport= de un tipo no reconocido"
    if not es_platform and not _llama_a_seguro(arbol):
        return "transport= que no sale de transporte_seguro_para ni de TransporteSeguro en este módulo"
    return None


def test_ningun_cliente_async_de_produccion_se_arma_sin_transporte_seguro():
    mal = []
    vistos = 0
    for ruta in _produccion():
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Call) and _es_cliente_async(nodo):
                vistos += 1
                problema = _problema_de_transporte(nodo, arbol, es_platform=False)
                if problema:
                    mal.append(f"{ruta.relative_to(RAIZ).as_posix()}:{nodo.lineno} ({problema})")
    assert vistos >= 6, "el análisis dejó de ver los clientes: revisar el filtro de archivos"
    assert not mal, f"clientes HTTP sin transporte seguro: {mal}"


def _fuente(codigo: str) -> tuple[ast.Call, ast.AST]:
    arbol = ast.parse(codigo)
    return next(n for n in ast.walk(arbol) if isinstance(n, ast.Call) and _es_cliente_async(n)), arbol


@pytest.mark.parametrize(
    "codigo",
    [
        "httpx.AsyncClient()",
        "httpx.AsyncClient(timeout=1)",
        "httpx.AsyncClient(transport=None)",
        "httpx.AsyncClient(transport=httpx.AsyncHTTPTransport())",
        "httpx.AsyncClient(transport=httpx.MockTransport(f))",
        "httpx.AsyncClient(transport=transporte)  # el módulo no usa transporte_seguro_para",
    ],
)
def test_el_analisis_rechaza_los_clientes_inseguros(codigo):
    cliente, arbol = _fuente(codigo)
    assert _problema_de_transporte(cliente, arbol, es_platform=False) is not None


@pytest.mark.parametrize(
    "codigo",
    [
        "httpx.AsyncClient(transport=transporte_seguro_para(url))",
        "httpx.AsyncClient(transport=TransporteSeguro(real))",
        "transporte = transporte_seguro_para(url)\nhttpx.AsyncClient(transport=transporte)",
    ],
)
def test_el_analisis_acepta_los_clientes_con_transporte_seguro(codigo):
    cliente, arbol = _fuente(codigo)
    assert _problema_de_transporte(cliente, arbol, es_platform=False) is None


def test_platform_no_arma_clientes_http_sin_transporte_seguro_ni_con_transport_none():
    """`platform/` recibe su transporte inyectado: todo `AsyncClient(` que arme lleva un `transport=` no literal."""
    mal = []
    archivos = _produccion_platform()
    assert any(r.name == "telegram.py" for r in archivos), "el análisis dejó de ver platform/"
    assert any(r.name == "jwks.py" for r in archivos), "el análisis dejó de ver platform/"
    for ruta in archivos:
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Call) and _es_cliente_async(nodo):
                problema = _problema_de_transporte(nodo, arbol, es_platform=True)
                if problema:
                    mal.append(f"{ruta.relative_to(RAIZ).as_posix()}:{nodo.lineno} ({problema})")
    assert not mal, f"clientes HTTP de platform/ sin transporte seguro: {mal}"


def _construcciones(nombre: str) -> list[tuple[str, ast.Call]]:
    encontradas = []
    for ruta in _produccion() + _produccion_platform() + [RAIZ / "scripts" / "rotar_secretos_webhook.py"]:
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if not isinstance(nodo, ast.Call):
                continue
            f = nodo.func
            llamado = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if llamado == nombre or (nombre == "SupabaseAuthAdmin" and llamado == "desde_entorno"):
                encontradas.append((f"{ruta.relative_to(RAIZ).as_posix()}:{nodo.lineno}", nodo))
    return encontradas


def test_todo_telegram_adapter_de_produccion_recibe_un_cliente_inyectado():
    construcciones = _construcciones("TelegramAdapter")
    assert construcciones, "el análisis dejó de ver las construcciones de TelegramAdapter"
    for lugar, nodo in construcciones:
        cliente = (
            nodo.args[1] if len(nodo.args) > 1 else next((k.value for k in nodo.keywords if k.arg == "cliente"), None)
        )
        assert cliente is not None and not _es_none(cliente), f"TelegramAdapter sin cliente seguro en {lugar}"


def test_todo_supabase_auth_admin_de_produccion_recibe_un_cliente_http_inyectado():
    construcciones = [
        (lugar, nodo)
        for lugar, nodo in _construcciones("SupabaseAuthAdmin")
        if not (isinstance(nodo.func, ast.Attribute) and not _es_supabase(nodo))
    ]
    assert construcciones, "el análisis dejó de ver las construcciones de SupabaseAuthAdmin"
    for lugar, nodo in construcciones:
        http = next((k.value for k in nodo.keywords if k.arg == "http"), None)
        assert http is not None and not _es_none(http), f"SupabaseAuthAdmin sin http inyectado en {lugar}"


def _es_supabase(nodo: ast.Call) -> bool:
    f = nodo.func
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "SupabaseAuthAdmin"
