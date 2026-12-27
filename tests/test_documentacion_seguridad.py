"""La documentación de seguridad (`docs/seguridad/`) coincide con lo que declara `render.yaml`.

Verifica que el diagrama, el inventario de activos y el inventario de claves nombren exactamente los servicios y las
variables secretas del Blueprint: si alguien agrega, renombra o quita uno sin actualizar la documentación, falla.
"""

import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
DIRECTORIO = RAIZ / "docs" / "seguridad"
BLUEPRINT = yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))
SERVICIOS = {s["name"]: s for s in BLUEPRINT["services"]}

DOCUMENTOS = {
    "README.md",
    "diagrama.md",
    "inventario-activos.md",
    "mapa-datos.md",
    "modelo-amenazas.md",
    "plazos-correccion.md",
    "claves.md",
    "runbook-incidentes.md",
    "plantillas-aviso.md",
    "derechos-titulares.md",
}

# Variables con `sync: false` que no son secretas: direcciones, identificadores públicos y modos. No dan acceso a nada.
NO_SECRETAS = {
    "SUPABASE_URL",
    "SUPABASE_JWKS_URL",
    "ADMIN_ORIGIN",
    "DASHBOARD_ORIGIN",
    "WEB_ORIGIN",
    "EMAIL_REMITENTE",
    "LOGIN_IP_HEADER",
    "ORIGEN_CABECERA_NOMBRE",
    "CALENDAR_OAUTH_ENTORNO",
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION",
    "GOOGLE_OAUTH_REDIRECT_URI",
}


def _leer(nombre: str) -> str:
    return (DIRECTORIO / nombre).read_text(encoding="utf-8")


def _tabla_de(texto: str, titulo: str) -> list[list[str]]:
    """Filas (celdas sin formato) de la primera tabla Markdown que sigue al encabezado `titulo`."""
    despues = texto[texto.index(titulo) + len(titulo) :]
    filas: list[list[str]] = []
    for linea in despues.splitlines():
        if linea.startswith("|"):
            celdas = [c.strip() for c in linea.strip().strip("|").split("|")]
            if not set("".join(celdas)) <= set("-: "):
                filas.append(celdas)
        elif filas:
            break
    return filas[1:]  # sin el encabezado de la tabla


def _sin_formato(celda: str) -> str:
    return celda.replace("`", "")


def _secretas_del_blueprint() -> set[str]:
    claves = {e["key"] for s in SERVICIOS.values() for e in s["envVars"] if e.get("sync") is False}
    return claves - NO_SECRETAS


def test_existen_todos_los_documentos_de_seguridad():
    presentes = {p.name for p in DIRECTORIO.glob("*.md")}
    assert presentes >= DOCUMENTOS, sorted(DOCUMENTOS - presentes)


def test_el_diagrama_nombra_exactamente_los_servicios_de_render():
    texto = _leer("diagrama.md")
    bloques = re.findall(r"```mermaid\n(.*?)```", texto, re.S)
    assert len(bloques) == 1, "el diagrama es un único bloque Mermaid"
    nombrados = set(re.findall(r"\bturnos-[a-z]+(?:-[a-z]+)*", bloques[0]))
    assert nombrados == set(SERVICIOS), {
        "sobran": sorted(nombrados - set(SERVICIOS)),
        "faltan": sorted(set(SERVICIOS) - nombrados),
    }


def test_el_diagrama_tiene_limites_de_confianza_y_puntos_de_entrada():
    texto = _leer("diagrama.md")
    assert texto.count("subgraph ") >= 5
    assert "## Límites de confianza" in texto and "## Puntos de entrada" in texto


def test_el_inventario_de_servicios_coincide_con_render_yaml():
    filas = _tabla_de(_leer("inventario-activos.md"), "## Servicios de Render")
    inventario = {_sin_formato(f[0]): f for f in filas}
    assert set(inventario) == set(SERVICIOS), {
        "sobran": sorted(set(inventario) - set(SERVICIOS)),
        "faltan": sorted(set(SERVICIOS) - set(inventario)),
    }
    for nombre, servicio in SERVICIOS.items():
        fila = inventario[nombre]
        assert fila[1] == servicio["type"], nombre
        assert fila[2] == servicio["plan"], nombre
        assert fila[3] == servicio["region"], nombre


def test_el_inventario_incluye_a_los_proveedores_externos():
    filas = _tabla_de(_leer("inventario-activos.md"), "## Proveedores y servicios externos")
    nombres = {f[0] for f in filas}
    esperados = {
        "Supabase", "Render", "Vercel", "Cloudflare", "Cloudflare R2", "Resend", "Telegram",
        "Google Calendar", "Sentry", "UptimeRobot", "GitHub", "NIC Argentina",
    }  # fmt: skip
    assert esperados <= nombres, sorted(esperados - nombres)
    for fila in filas:
        assert len(fila) == 6 and all(fila), fila  # datos, permisos y plan de salida: ninguna celda vacía


def test_el_inventario_de_claves_cubre_cada_variable_secreta_del_blueprint():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    documentadas = {_sin_formato(f[0]) for f in filas}
    faltan = _secretas_del_blueprint() - documentadas
    assert not faltan, sorted(faltan)
    for fila in filas:
        assert all(fila), fila  # rotación, frecuencia y revocación siempre definidas


def test_el_inventario_de_claves_no_inventa_variables():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    todas = {e["key"] for s in SERVICIOS.values() for e in s["envVars"]}
    desconocidas = {_sin_formato(f[0]) for f in filas} - todas
    assert not desconocidas, sorted(desconocidas)


def test_los_servicios_de_cada_clave_son_los_que_la_declaran_en_render_yaml():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    for fila in filas:
        variable = _sin_formato(fila[0])
        declaran = {
            n.removeprefix("turnos-") for n, s in SERVICIOS.items() if any(e["key"] == variable for e in s["envVars"])
        }
        documentados = {s.strip() for s in fila[2].split(",")}
        assert documentados == declaran, variable


def test_el_modelo_de_amenazas_cubre_los_flujos_criticos():
    texto = _leer("modelo-amenazas.md")
    for flujo in ("Login", "Reserva por la web", "Bot de Telegram", "Panel del negocio", "Panel de administración",
                  "Enviador", "Backup"):  # fmt: skip
        assert re.search(rf"^## \d+\. .*{flujo}", texto, re.M), flujo
    for letra in "STRIDE":
        assert f"| {letra} |" in texto, letra


def test_los_plazos_de_correccion_son_los_acordados():
    texto = _leer("plazos-correccion.md")
    filas = {f[0]: f[1] for f in _tabla_de(texto, "## Plazos por severidad")}
    assert filas["Crítica"] == "**48 horas**"
    assert filas["Alta"] == "**7 días**"
    assert filas["Media"] == "**30 días**"


def test_el_runbook_cubre_los_tres_incidentes_con_responsable():
    texto = _leer("runbook-incidentes.md")
    for seccion in ("## 1. Clave o credencial filtrada", "## 2. Caída", "## 3. Fuga de datos"):
        assert seccion in texto, seccion
    assert "Responsable de todo el runbook: Franco" in texto


@pytest.mark.parametrize("nombre", ["plantillas-aviso.md", "derechos-titulares.md", "mapa-datos.md", "README.md"])
def test_lo_legal_lleva_la_nota_de_revision_por_un_abogado(nombre):
    assert "a revisar por un abogado" in _leer(nombre).lower()


def test_derechos_cita_los_plazos_de_la_ley():
    texto = _leer("derechos-titulares.md")
    assert "10 días corridos" in texto and "5 días hábiles" in texto
    assert "Ley 25.326" in texto


def test_las_plantillas_tienen_aviso_a_afectados_y_a_la_aaip():
    texto = _leer("plantillas-aviso.md")
    assert "## Plantilla 1: aviso a las personas afectadas" in texto
    assert "## Plantilla 3: notificación a la AAIP" in texto
