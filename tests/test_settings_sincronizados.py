"""Las reglas de `tenants.settings` del dominio coinciden con las que hace cumplir el trigger de la base.

La validación vive en dos lugares (`turnos_dominio.settings_tenant` y la función de trigger `tenants_validar_settings`
de la última migración que la define). Este test lee la migración vigente y compara claves, rangos, formato de color y
forma del logo; si alguien cambia una sola punta, falla. Las reglas se prueban contra la base en el pgTAP de settings.
"""

import re
from pathlib import Path

from turnos_dominio import settings_tenant as dominio

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"


def _funcion_vigente() -> str:
    """Cuerpo de `tenants_validar_settings` en la última migración que la redefine."""
    definiciones = [
        m
        for m in sorted(MIGRACIONES.glob("*.sql"))
        if "create or replace function public.tenants_validar_settings" in m.read_text(encoding="utf-8")
    ]
    assert definiciones, "ninguna migración define tenants_validar_settings"
    return definiciones[-1].read_text(encoding="utf-8")


def test_los_rangos_enteros_son_los_de_la_base():
    sql = _funcion_vigente()
    en_base = {
        clave: (int(minimo), int(maximo)) for clave, minimo, maximo in re.findall(r"\('([a-z_]+)', (\d+), (\d+)\)", sql)
    }
    assert en_base == dominio.RANGOS_ENTEROS_SETTINGS


def test_el_plazo_de_cancelacion_tiene_el_rango_y_el_default_decididos():
    assert dominio.RANGOS_ENTEROS_SETTINGS[dominio.CLAVE_PLAZO_CANCELACION] == (0, 720)
    assert dominio.PLAZO_CANCELACION_DEFECTO_HORAS == 2


def test_la_documentacion_no_dice_que_el_plazo_de_cancelacion_por_defecto_es_24():
    # Cada "24 por defecto" se atribuye al último tema nombrado antes en el renglón: las horas de aprobación
    # (`booking_approval_timeout_hours`) sí valen 24 y no cuentan.
    afirma_24 = re.compile(r"24(?: horas)?\** por defecto|(?:por defecto|default|vac[ií]o ?[=:]) ?\**24\b", re.I)
    temas = re.compile(r"cancelacion_plazo_horas|cancelaci|cancelar|booking_approval_timeout_hours|aprobaci", re.I)
    raiz = Path(__file__).resolve().parents[1]
    documentos = [raiz / "ARCHITECTURE.md"]
    for carpeta in ("apps", "platform", "docs", "scripts", "supabase", "tests"):
        documentos += [
            d for d in (raiz / carpeta).rglob("README.md") if "node_modules" not in d.relative_to(raiz).parts
        ]
    documentos += [raiz / "README.md"] if (raiz / "README.md").exists() else []
    errores = []
    for documento in documentos:
        for numero, renglon in enumerate(documento.read_text(encoding="utf-8").splitlines(), 1):
            for afirmacion in afirma_24.finditer(renglon):
                previos = temas.findall(renglon[: afirmacion.start()])
                if previos and previos[-1].lower().startswith("cancel"):
                    errores.append(f"{documento.relative_to(raiz)}:{numero}")
    assert not errores, errores


def test_la_anticipacion_maxima_tiene_el_rango_y_el_default_decididos():
    assert dominio.RANGOS_ENTEROS_SETTINGS[dominio.CLAVE_ANTICIPACION_MAXIMA] == (1, 365)
    assert dominio.ANTICIPACION_MAXIMA_DEFECTO_DIAS == 90


def test_los_colores_son_las_mismas_claves_y_el_mismo_formato():
    sql = _funcion_vigente()
    claves = re.search(r"array\[([^\]]*)\]", sql)
    assert claves
    assert tuple(re.findall(r"'([a-z_]+)'", claves.group(1))) == dominio.CLAVES_COLOR
    patron_base = re.search(r"!~ '([^']*)'", sql)
    assert patron_base
    # La base ancla con `$` (en Postgres solo coincide al final del texto); el dominio, con el ancla final de Python.
    assert "^" + dominio.PATRON_COLOR.pattern.replace(chr(92) + "Z", "$") == patron_base.group(1)


def test_el_logo_es_la_misma_clave_el_mismo_nombre_y_las_mismas_extensiones():
    sql = _funcion_vigente()
    assert f"'{dominio.CLAVE_LOGO}'" in sql
    # La base exige el id del propio tenant y '/logo-<id del objeto>.<ext>'; el dominio, lo mismo.
    patron = re.search(r"new[.]id::text [|][|] '/logo-(\[0-9a-f\]\{32\})\[[.]\]\(([a-z|]+)\)[$]'", sql)
    assert patron, "la base no valida logo_ruta con el nombre único"
    assert patron.group(1) == dominio.PATRON_ID_OBJETO_LOGO
    assert tuple(patron.group(2).split("|")) == dominio.EXTENSIONES_LOGO


# Claves que valida el trigger, escritas a mano a propósito: si el trigger suma una, este test falla hasta que alguien
# la declare acá y la lleve al dominio y a `SettingsLocalOut`.
CLAVES_DEL_TRIGGER = {
    "booking_approval_timeout_hours",
    "booking_max_active_per_customer",
    "booking_max_advance_days",
    "booking_max_per_hour",
    "booking_min_notice_minutes",
    "cancelacion_plazo_horas",
    "color_principal",
    "color_secundario",
    "logo_ruta",
}


def _claves_del_sql(sql: str) -> set[str]:
    """Todas las claves que nombra el trigger: tuplas de enteros, arrays de textos y accesos a `new.settings`."""
    claves = set(re.findall(r"\('([a-z_]+)', \d+, \d+\)", sql))
    for contenido in re.findall(r"array\[([^\]]*)\]", sql):
        claves |= set(re.findall(r"'([a-z_]+)'", contenido))
    claves |= set(re.findall(r"new[.]settings (?:\?|->) '([a-z_]+)'", sql))
    return claves


def test_las_claves_validadas_en_la_base_son_las_declaradas_y_las_conocidas_por_el_dominio():
    en_base = _claves_del_sql(_funcion_vigente())
    assert en_base == CLAVES_DEL_TRIGGER
    en_dominio = set(dominio.RANGOS_ENTEROS_SETTINGS) | set(dominio.CLAVES_COLOR) | {dominio.CLAVE_LOGO}
    assert en_dominio == CLAVES_DEL_TRIGGER


def test_las_claves_conocidas_estan_en_el_modelo_de_respuesta_del_dashboard():
    from dashboard_backend.respuestas_settings import SettingsLocalOut

    assert set(SettingsLocalOut.model_fields) >= CLAVES_DEL_TRIGGER
