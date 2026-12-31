"""La documentación de los datos de la lista de espera, los enlaces, las notas y los envíos dice lo que hace el código.

Los plazos se leen de las funciones de poda de las migraciones y del panel, y los campos del job de vencimiento de su
propio código: si cambia un plazo, una ruta o un contador sin actualizar `ARCHITECTURE.md` o `docs/seguridad/`, falla.
"""

import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = sorted((RAIZ / "supabase" / "migrations").glob("*.sql"))
ARQUITECTURA = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
MAPA = (RAIZ / "docs" / "seguridad" / "mapa-datos.md").read_text(encoding="utf-8")
DERECHOS = (RAIZ / "docs" / "seguridad" / "derechos-titulares.md").read_text(encoding="utf-8")


def _funcion_vigente(nombre: str) -> str:
    """El cuerpo de la última definición de `public.<nombre>` en las migraciones."""
    patron = re.compile(rf"create (?:or replace )?function public\.{nombre}\(.*?\bas \$\$(.*?)\$\$;", re.DOTALL)
    definiciones = [m for sql in MIGRACIONES for m in patron.findall(sql.read_text(encoding="utf-8"))]
    assert definiciones, f"no hay ninguna definición de {nombre}"
    return definiciones[-1]


def _fila_de_clientes(tabla: str) -> str:
    """La fila de "Datos de clientes finales" que describe `tabla`."""
    seccion = MAPA.split("## Datos de clientes finales")[1].split("\n## ")[0]
    filas = [f for f in seccion.splitlines() if f.startswith("|") and f"(`{tabla}`)" in f.split("|")[1]]
    assert len(filas) == 1, f"{tabla}: {len(filas)} filas en el mapa de datos"
    return filas[0]


@pytest.mark.parametrize(
    ("tabla", "poda", "en_el_sql", "en_el_documento"),
    [
        ("lista_espera", "podar_lista_espera_vencida", r"date - (\d+);", "{} días"),
        ("avisos_hueco", "podar_lista_espera_vencida", r"date - (\d+);", "{} días"),
        ("enlaces_turno", "podar_enlaces_turno_vencidos", r"date - (\d+)\)", "{} días"),
        ("confirmaciones_turno", "podar_enlaces_turno_vencidos", r"date - (\d+)\)", "{} días"),
        ("envios_manuales", "podar_envios_manuales_vencidos", r"interval '(\d+) months'", "{} meses"),
    ],
)
def test_el_mapa_de_datos_dice_el_plazo_que_ejecuta_la_poda(tabla, poda, en_el_sql, en_el_documento):
    plazo = re.search(en_el_sql, _funcion_vigente(poda))
    assert plazo, f"no se encontró el plazo en {poda}"
    fila = _fila_de_clientes(tabla)
    assert en_el_documento.format(plazo[1]) in fila.split("|")[-2], fila
    assert "anonimizar" in fila, fila


def test_el_plazo_de_la_solicitud_de_cambio_de_email_es_el_del_panel_mas_la_poda():
    panel = (RAIZ / "apps" / "dashboard-backend" / "dashboard_backend" / "cambio_email.py").read_text(encoding="utf-8")
    vigencia = int(re.search(r"^VIGENCIA_HORAS = (\d+)", panel, re.MULTILINE)[1])
    poda = _funcion_vigente("podar_datos_web_vencidos")
    despues = int(re.search(r"expira_at < now\(\) - interval '(\d+) hours'", poda)[1])
    fila = next(f for f in MAPA.splitlines() if f.startswith("| Solicitud de cambio de email"))
    assert f"Vence a las {vigencia} horas" in fila
    assert f"como mucho {vigencia + despues} horas desde el pedido" in fila


def test_architecture_nombra_cada_contador_del_job_de_vencimiento():
    codigo = (RAIZ / "apps" / "jobs" / "jobs_vencimiento" / "proceso.py").read_text(encoding="utf-8")
    registro = codigo.split('"vencimiento_terminado",')[1].split("return r")[0]
    contadores = re.findall(r'"(\w+)": r\.', registro)
    assert contadores
    parrafo = ARQUITECTURA.split("La corrida loguea `vencimiento_terminado` con ")[1].split("sin datos personales")[0]
    assert [c for c in contadores if f"`{c}`" not in parrafo] == []


def test_architecture_nombra_las_rutas_del_panel_para_agenda_espera_mensajes_y_hoy():
    contrato = json.loads((RAIZ / "contratos" / "dashboard-backend.openapi.json").read_text(encoding="utf-8"))
    rutas = [r for r in contrato["paths"] if r.split("/")[1] in {"agenda", "lista-espera", "mensajes", "hoy"}]
    assert rutas
    # los borradores se citan juntos: `/mensajes/borradores/recordatorio`, `/cambio`, ...
    cortos = {r: f"`/{r.rsplit('/', 1)[1]}`" for r in rutas if r.startswith("/mensajes/borradores/")}
    assert [r for r in rutas if r not in ARQUITECTURA and cortos.get(r, r) not in ARQUITECTURA] == []


def test_el_procedimiento_de_derechos_dice_que_las_notas_las_entrega_el_negocio_a_mano():
    linea = next(f for f in DERECHOS.splitlines() if "**Notas internas:**" in f)
    assert "no las ve en la web" in linea
    assert "el negocio se las entrega a mano" in linea


def test_la_documentacion_no_niega_las_notas_ni_arrastra_texto_reemplazado():
    assert "no tiene un campo de notas" not in MAPA
    assert "ni notas internas del negocio sobre terceros" not in DERECHOS
