"""El inventario de privilegios por rol: su formato, su comparación y su sincronía con el pgTAP de auditoría.

La comparación real contra la base (el archivo versionado contra lo que hay en Supabase local) está en
`tests/integracion/test_inventario_contra_la_base.py`.
"""

import importlib.util
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PGTAP = RAIZ / "supabase" / "tests" / "turnos_93_auditoria_catalogo.sql"
ARCHIVO = RAIZ / "supabase" / "inventario_privilegios.txt"


def _cargar_generador():
    spec = importlib.util.spec_from_file_location(
        "inventario_privilegios", RAIZ / "scripts" / "inventario_privilegios.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_dar_formato_ordena_y_termina_con_salto_de_linea():
    gen = _cargar_generador()
    filas = [
        ("enviador", "tabla", "public.tenants", "SELECT"),
        ("bot_service", "tabla", "public.end_customers", "INSERT,SELECT"),
        ("bot_service", "atributos", "-", "LOGIN"),
    ]
    texto = gen.dar_formato(filas)
    lineas = texto.splitlines()
    cuerpo = [x for x in lineas if not x.startswith("#")]
    assert cuerpo == [
        "bot_service | atributos | - | LOGIN",
        "bot_service | tabla | public.end_customers | INSERT,SELECT",
        "enviador | tabla | public.tenants | SELECT",
    ]
    assert texto.endswith("\n")
    assert lineas[0].startswith("#")


def test_dar_formato_sin_filas_deja_solo_el_encabezado():
    gen = _cargar_generador()
    texto = gen.dar_formato([])
    assert [x for x in texto.splitlines() if not x.startswith("#")] == []


def test_dar_formato_es_estable_con_privilegios_vacios():
    gen = _cargar_generador()
    cuerpo = [x for x in gen.dar_formato([("a", "miembro_de", "b", "")]).splitlines() if not x.startswith("#")]
    assert cuerpo == ["a | miembro_de | b |"]


def test_comparar_iguales_no_devuelve_diferencias():
    gen = _cargar_generador()
    assert gen.comparar("a\nb\n", "a\nb\n") == ""


def test_comparar_detecta_un_privilegio_de_mas_de_menos_y_un_archivo_vacio():
    gen = _cargar_generador()
    base = "bot_service | tabla | public.tenants | SELECT\n"
    de_mas = gen.comparar(base, base + "bot_service | tabla | public.tenants | SELECT,UPDATE\n")
    assert "+bot_service | tabla | public.tenants | SELECT,UPDATE" in de_mas
    de_menos = gen.comparar(base, "")
    assert "-bot_service | tabla | public.tenants | SELECT" in de_menos
    assert gen.comparar("", base) != ""


def test_comparar_detecta_una_diferencia_de_saltos_de_linea_finales():
    gen = _cargar_generador()
    assert gen.comparar("a\n", "a") != ""


def test_los_roles_ajenos_del_inventario_son_los_del_pgtap():
    gen = _cargar_generador()
    texto = PGTAP.read_text(encoding="utf-8")
    bloque = re.search(r"insert into roles_ajenos values(.*?);\n", texto, re.S)
    assert bloque is not None, "el pgTAP no declara los roles ajenos"
    del_pgtap = set(re.findall(r"\('([^']+)',", bloque.group(1)))
    assert del_pgtap == set(gen.ROLES_AJENOS)


def test_el_inventario_versionado_existe_y_tiene_el_formato_esperado():
    texto = ARCHIVO.read_text(encoding="utf-8")
    assert texto.endswith("\n")
    lineas = [x for x in texto.splitlines() if x and not x.startswith("#")]
    assert lineas, "el inventario no tiene ninguna línea"
    for linea in lineas:
        assert re.fullmatch(r"[a-z_0-9]+ \| [a-z_]+ \| .+", linea), f"línea con formato inesperado: {linea!r}"
