"""La versión de la política que conoce el servicio es la que declara el frontend."""

import re
from pathlib import Path

from web_backend import acceso, consultas_acceso, consultas_reservas
from web_backend.politica import MAX_LARGO_VERSION, VERSION_POLITICA

FRONTEND = Path(__file__).resolve().parents[3] / "web-frontend" / "src" / "politica.ts"


def test_la_version_del_servicio_es_la_del_frontend():
    fuente = FRONTEND.read_text(encoding="utf-8")
    declaradas = re.findall(r'export const VERSION_POLITICA\s*=\s*"([^"]+)"', fuente)
    assert declaradas == [VERSION_POLITICA]


def test_la_version_cabe_en_la_columna():
    assert 1 <= len(VERSION_POLITICA) <= MAX_LARGO_VERSION
    assert VERSION_POLITICA.strip() == VERSION_POLITICA


# --- Los plazos que promete la política de privacidad son los del servicio -----------------------------------------


def _plazos_del_frontend() -> dict[str, int]:
    fuente = FRONTEND.read_text(encoding="utf-8")
    bloque = re.search(r"export const PLAZOS = \{(.*?)\} as const;", fuente, re.DOTALL)
    assert bloque is not None
    pares = re.findall(r"^\s*(\w+):\s*(\d+),", bloque.group(1), re.MULTILINE)
    return {nombre: int(valor) for nombre, valor in pares}


def _minutos(texto: str) -> int:
    cantidad, unidad = texto.split()
    factor = {"minute": 1, "minutes": 1, "hour": 60, "hours": 60, "day": 1440, "days": 1440}[unidad]
    return int(cantidad) * factor


def test_los_plazos_de_la_politica_son_los_del_servicio():
    plazos = _plazos_del_frontend()
    assert set(plazos) == {
        "codigoVigenciaMinutos",
        "topesConservacionMinutos",
        "sesionDias",
        "sesionInactividadDias",
        "verificacionRecienteMinutos",
    }
    assert plazos["codigoVigenciaMinutos"] == acceso.VIGENCIA_CODIGO_MIN
    assert plazos["codigoVigenciaMinutos"] == _minutos(consultas_acceso.VIGENCIA_CODIGO)
    assert plazos["topesConservacionMinutos"] == _minutos(consultas_acceso.VENTANA_TOPES)
    assert plazos["topesConservacionMinutos"] == _minutos(consultas_reservas.VENTANA_TOPE_IP)
    assert plazos["sesionDias"] * 24 * 3600 == acceso.VIGENCIA_SESION_SEG
    assert plazos["sesionDias"] * 1440 == _minutos(consultas_acceso.VIGENCIA_SESION)
    assert plazos["sesionInactividadDias"] * 24 * 3600 == acceso.INACTIVIDAD_SESION_SEG
    assert plazos["sesionInactividadDias"] * 1440 == _minutos(consultas_acceso.INACTIVIDAD_SESION)
    assert plazos["verificacionRecienteMinutos"] * 60 == acceso.VIGENCIA_VERIFICACION_SEG


def test_quien_acepto_una_version_anterior_no_coincide_con_la_vigente():
    # La versión provisoria que se aceptó antes ya no es la vigente: el servicio vuelve a pedir el consentimiento.
    assert VERSION_POLITICA != "provisoria-1"


MIGRACION_DURACION = (
    Path(__file__).resolve().parents[4] / "supabase" / "migrations" / "20260103004890_duracion_sesion_web.sql"
)


def test_la_funcion_de_la_base_usa_las_mismas_duraciones_que_el_servicio():
    fuente = MIGRACION_DURACION.read_text(encoding="utf-8")
    sin_uso = re.findall(r"p_ultimo_uso_at \+ interval '([^']+)'", fuente)
    desde_creacion = re.findall(r"p_created_at \+ interval '([^']+)'", fuente)
    assert sin_uso == [consultas_acceso.INACTIVIDAD_SESION]
    assert desde_creacion == [consultas_acceso.VIGENCIA_SESION]


def test_la_duracion_de_la_sesion_es_la_que_describe_la_arquitectura():
    fuente = (Path(__file__).resolve().parents[4] / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert f"**{acceso.INACTIVIDAD_SESION_SEG // 86400} días sin uso**" in fuente
    assert f"**{acceso.VIGENCIA_SESION_SEG // 86400} días desde que se creó**" in fuente
