"""Cada `.env.example` tiene las variables que lee el código de su servicio: ni faltan ni sobran.

Las variables salen del código (`variables_de_entorno.py` en los servicios Python; `import.meta.env` y `process.env` en
los frontends). Una variable se lista con una línea `NOMBRE=`, comentada si es opcional.
"""

import re
from pathlib import Path

import pytest
from variables_de_entorno import SERVICIOS, variables_leidas

RAIZ = Path(__file__).resolve().parent.parent

EJEMPLOS = {
    "apps/bot": ("bot",),
    "apps/dashboard-backend": ("dashboard-backend",),
    "apps/admin-backend": ("admin-backend",),
    "apps/web-backend": ("web-backend",),
    "apps/enviador": ("enviador",),
    "apps/jobs": ("job-purga", "job-vencimiento"),
}
FRONTENDS = (
    "apps/dashboard-frontend",
    "apps/admin-frontend",
    "apps/web-frontend",
    "platform/admin-frontend-template",
)
DE_DESARROLLO = {"PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO", "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"}
# Se leen pero no hay que cargarlas en ese servicio: el ejemplo las nombra en un comentario, sin línea `NOMBRE=`.
# - la clave del `state` de OAuth la lee la configuración de Google si existe, y solo la debe tener quien inicia OAuth;
# - `CALENDAR_OAUTH_ENTORNO` en un servicio sin Calendar se mira solo como señal de que está en producción.
SOLO_NOMBRADAS = {
    "apps/bot": {"CALENDAR_OAUTH_STATE_SECRET"},
    "apps/enviador": {"CALENDAR_OAUTH_STATE_SECRET"},
    "apps/jobs": {"CALENDAR_OAUTH_STATE_SECRET"},
    "apps/admin-backend": {"CALENDAR_OAUTH_ENTORNO"},
    "apps/web-backend": {"CALENDAR_OAUTH_ENTORNO"},
}
LINEA = re.compile(r"^#?[ \t]*([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)=(.*)$", re.M)
SECRETA = re.compile(r"SECRET|_KEY$|HMAC|PASSWORD|_CLAVE$|DSN$")


def _ejemplo(carpeta: str) -> str:
    return (RAIZ / carpeta / ".env.example").read_text(encoding="utf-8")


def _listadas(texto: str) -> set[str]:
    return {nombre for nombre, _ in LINEA.findall(texto)}


def _del_codigo(carpeta: str) -> set[str]:
    return set().union(*(variables_leidas(servicio) for servicio in EJEMPLOS[carpeta]))


@pytest.mark.parametrize("carpeta", EJEMPLOS)
def test_no_falta_ninguna_variable_del_servicio(carpeta):
    texto = _ejemplo(carpeta)
    solo_nombradas = DE_DESARROLLO | SOLO_NOMBRADAS.get(carpeta, set())
    faltan = {v for v in _del_codigo(carpeta) - _listadas(texto) if v not in solo_nombradas or v not in texto}
    assert not faltan, f"faltan en {carpeta}/.env.example: {sorted(faltan)}"


@pytest.mark.parametrize("carpeta", EJEMPLOS)
def test_no_sobra_ninguna_variable_que_nadie_lea(carpeta):
    sobran = _listadas(_ejemplo(carpeta)) - _del_codigo(carpeta)
    assert not sobran, f"sobran en {carpeta}/.env.example: {sorted(sobran)}"


def _del_frontend(carpeta: str) -> set[str]:
    raiz = RAIZ / carpeta
    fuentes = [*raiz.glob("*.ts"), *(raiz / "src").rglob("*.ts"), *(raiz / "src").rglob("*.tsx")]
    texto = "\n".join(f.read_text(encoding="utf-8") for f in fuentes if ".test." not in f.name)
    leidas = re.findall(r"(?:import\.meta\.env|process\.env)\.([A-Z][A-Z0-9_]*)", texto)
    return set(leidas) - {"VERCEL"}  # la pone el hosting


@pytest.mark.parametrize("carpeta", FRONTENDS)
def test_el_ejemplo_de_cada_frontend_tiene_exactamente_lo_que_lee(carpeta):
    leidas = _del_frontend(carpeta)
    assert leidas and _listadas(_ejemplo(carpeta)) == leidas, sorted(_listadas(_ejemplo(carpeta)) ^ leidas)


def test_el_ejemplo_de_la_raiz_no_tiene_variables_que_nadie_lea():
    """Es el de los tests de integración y `scripts/setup_proyecto.py`; las `SETUP_PASSWORD_<ROL>` las compara
    `test_roles_de_login_sincronizados.py`."""
    carpetas = ("apps", "platform", "scripts", "tests")
    codigo = "\n".join(f.read_text(encoding="utf-8") for c in carpetas for f in (RAIZ / c).rglob("*.py"))
    nombres = {v for v in _listadas(_ejemplo(".")) if not v.startswith("SETUP_PASSWORD_")}
    assert nombres and not {v for v in nombres if v not in codigo}


@pytest.mark.parametrize("carpeta", [".", *EJEMPLOS, *FRONTENDS])
def test_las_claves_van_vacias_o_con_un_marcador(carpeta):
    for nombre, valor in LINEA.findall(_ejemplo(carpeta)):
        if SECRETA.search(nombre):
            assert valor.strip() == "" or re.fullmatch(r"<[^<>]+>", valor.strip()), f"{carpeta}: {nombre}"


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_el_extractor_encuentra_la_conexion_a_la_base_de_cada_servicio(servicio):
    assert any(v.endswith("_DATABASE_URL") for v in variables_leidas(servicio))
