"""La lista de funciones que cruzan negocios (FORCE ROW LEVEL SECURITY) es la misma en la migración, en el pgTAP y en
`docs/force-rls.md`, y cada entrada apunta a algo que existe.

Tres copias de la misma lista (la migración la aplica, el pgTAP `turnos_94_force_rls.sql` la compara con la base y la
documentación explica el motivo de cada función) tienen que coincidir. Una función o una tabla que está en una y no
en otra rompe este test; el pgTAP falla además si la base tiene una función con la capacidad que no figura
en la lista.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004880_force_rls.sql"
PGTAP = RAIZ / "supabase" / "tests" / "turnos_94_force_rls.sql"
DOCUMENTO = RAIZ / "docs" / "force-rls.md"
CAPACIDADES = {"purga", "vencimiento", "outbox", "resolucion", "plataforma"}


def _texto(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _lista(texto: str) -> list[str]:
    return re.findall(r"'(\w+)'", texto)


def _con_las_posteriores(de_force: dict[str, str]) -> dict[str, str]:
    """La lista de FORCE más las funciones que una migración posterior crea ya con su capacidad
    (`set application_name`), menos las que una posterior borra (`drop function`) sin volver a crearlas."""
    resultado = dict(de_force)
    borradas: set[str] = set()
    for migracion in sorted(MIGRACIONES.glob("*.sql")):
        if migracion.name <= MIGRACION.name:
            continue
        sql = re.sub(
            r"\s+", " ", "\n".join(x for x in _texto(migracion).splitlines() if not x.lstrip().startswith("--"))
        )
        patron = r"drop function (?:if exists )?public\.(\w+)|create (?:or replace )?function public\.(\w+)\((.*?)\$\$"
        for borrada, nombre, resto in re.findall(patron, sql, re.I):
            if borrada:
                borradas.add(borrada)
                continue
            borradas.discard(nombre)
            if capacidad := re.search(r"set application_name = 'cruza_negocios:(\w+)'", resto):
                resultado[nombre] = capacidad.group(1)
    return {f: c for f, c in resultado.items() if f not in borradas}


def _funciones_migracion() -> dict[str, str]:
    de_force = dict(re.findall(r"^\s+\('(\w+)', '(\w+)'\),?$", _texto(MIGRACION), re.M))
    return _con_las_posteriores(de_force)


def _funciones_pgtap() -> dict[str, str]:
    return {f: c for f, c, _ in re.findall(r"^  \('(\w+)', '(\w+)', '(.*?)'\)[,;]$", _texto(PGTAP), re.M)}


def _seccion_de_funciones() -> str:
    return _texto(DOCUMENTO).split("## Tablas con policy de cruce")[0]


def _funciones_documento() -> dict[str, str]:
    filas = re.findall(r"^\| `(\w+)` \| (\w+) \| (.+) \|$", _seccion_de_funciones(), re.M)
    return {f: c for f, c, _ in filas if c in CAPACIDADES}


def _tablas_migracion() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    patron = r"^\s+\('(\w+)', array\[(.*?)\], array\[(.*?)\](?:::text\[\])?\),?$"
    return {
        t: (tuple(_lista(caps)), tuple(_lista(lectura)))
        for t, caps, lectura in re.findall(patron, _texto(MIGRACION), re.M)
    }


def _tablas_posteriores() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    """Tablas que una migración posterior a la de FORCE abre con su propia policy `dueno_cruza_negocios`."""
    resultado = {}
    for migracion in sorted(MIGRACIONES.glob("*.sql")):
        if migracion.name <= MIGRACION.name:
            continue
        sql = re.sub(
            r"\s+", " ", "\n".join(x for x in _texto(migracion).splitlines() if not x.lstrip().startswith("--"))
        )
        for tabla, resto in re.findall(r"create policy dueno_cruza_negocios on public\.(\w+) (.*?);", sql, re.I):
            capacidades = re.findall(r"\{([^}]*)\}'::text\[\]", resto)
            assert capacidades, f"{migracion.name}: la policy de {tabla} no declara capacidades"
            resultado[tabla] = (tuple(c.removeprefix("cruza_negocios:") for c in capacidades[0].split(",")), ())
    return resultado


def _tablas_con_cruce() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    return {**_tablas_migracion(), **_tablas_posteriores()}


def _tablas_pgtap() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    patron = r"^  \('(\w+)', array\[(.*?)\], (array\[.*?\]|'\{\}')\)[,;]$"
    resultado = {}
    for tabla, caps, lectura in re.findall(patron, _texto(PGTAP), re.M):
        resultado[tabla] = (tuple(_lista(caps)), tuple(_lista(lectura)) if lectura.startswith("array") else ())
    return resultado


def _tablas_documento() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    resultado = {}
    tablas = _texto(DOCUMENTO).split("## Tablas con policy de cruce")[1]
    for tabla, caps, lectura in re.findall(r"^\| `(\w+)` \| ([a-z, ]*) \| ([a-z, ]*) \|$", tablas, re.M):
        resultado[tabla] = (
            tuple(c.strip() for c in caps.split(",") if c.strip()),
            tuple(c.strip() for c in lectura.split(",") if c.strip()),
        )
    return resultado


def _sql_de_migraciones() -> str:
    return "\n".join(_texto(m) for m in sorted(MIGRACIONES.glob("*.sql")))


def test_la_migracion_lleva_el_numero_fijado_y_no_pisa_otro():
    numeros = [m.name.split("_", 1)[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count("20260103004880") == 1
    assert "20260103004690" not in numeros


def test_la_lista_de_funciones_es_la_misma_en_la_migracion_el_pgtap_y_el_documento():
    migracion = _funciones_migracion()
    assert migracion, "no se encontró la lista de funciones de la migración"
    assert migracion == _funciones_pgtap()
    assert migracion == _funciones_documento()


def test_toda_capacidad_es_una_de_las_cinco_y_todas_se_usan():
    capacidades = set(_funciones_migracion().values())
    assert capacidades == CAPACIDADES


def test_cada_funcion_de_la_lista_tiene_un_motivo_en_el_documento_y_en_el_pgtap():
    motivos_pgtap = {f: m for f, _, m in re.findall(r"^  \('(\w+)', '(\w+)', '(.*?)'\)[,;]$", _texto(PGTAP), re.M)}
    motivos_documento = {
        f: m
        for f, c, m in re.findall(r"^\| `(\w+)` \| (\w+) \| (.+) \|$", _seccion_de_funciones(), re.M)
        if c in CAPACIDADES
    }
    for funcion in _funciones_migracion():
        assert len(motivos_pgtap[funcion].strip()) > 20, f"{funcion}: motivo vacío en el pgTAP"
        assert motivos_documento[funcion] == motivos_pgtap[funcion], (
            f"{funcion}: el motivo difiere entre pgTAP y documento"
        )


def test_las_tablas_con_policy_de_cruce_son_las_mismas_en_la_migracion_el_pgtap_y_el_documento():
    migracion = _tablas_con_cruce()
    assert migracion, "no se encontró la lista de tablas de la migración"
    assert migracion == _tablas_pgtap()
    assert migracion == _tablas_documento()


def test_las_capacidades_de_las_tablas_son_conocidas():
    for tabla, (caps, lectura) in _tablas_con_cruce().items():
        assert set(caps) | set(lectura) <= CAPACIDADES, tabla
        assert caps or lectura, tabla


def test_cada_funcion_de_la_lista_se_crea_como_security_definer_en_alguna_migracion():
    sql = _sql_de_migraciones()
    for funcion in _funciones_migracion():
        creaciones = re.findall(
            rf"create\s+(?:or\s+replace\s+)?function\s+public\.{funcion}\s*\(.*?\$(\w*)\$.*?\$\1\$",
            sql,
            re.S | re.I,
        )
        assert creaciones, f"{funcion}: no se crea en ninguna migración"
        ultima = list(
            re.finditer(
                rf"create\s+(?:or\s+replace\s+)?function\s+public\.{funcion}\s*\(.*?\$(\w*)\$.*?\$\1\$",
                sql,
                re.S | re.I,
            )
        )[-1].group(0)
        assert re.search(r"security\s+definer", ultima, re.I), f"{funcion}: no es SECURITY DEFINER"


def test_cada_tabla_de_la_lista_existe():
    sql = _sql_de_migraciones()
    for tabla in _tablas_con_cruce():
        assert re.search(rf"create\s+table\s+(?:if\s+not\s+exists\s+)?public\.{tabla}\b", sql, re.I), tabla


def test_toda_tabla_con_rls_creada_en_las_migraciones_esta_cubierta_por_force():
    # FORCE se aplica a todas las tablas con RLS por catálogo; acá se verifica que el recorrido existe y que ninguna
    # migración posterior desactiva FORCE
    sql = _texto(MIGRACION)
    assert "force row level security" in sql
    for migracion in sorted(MIGRACIONES.glob("*.sql")):
        if migracion.name > MIGRACION.name:
            assert not re.search(r"\bno\s+force\s+row\s+level\s+security", _texto(migracion), re.I), migracion.name


def test_ninguna_funcion_ni_tabla_se_repite_en_las_listas():
    funciones = re.findall(r"^\s+\('(\w+)', '\w+'\),?$", _texto(MIGRACION), re.M)
    assert len(funciones) == len(set(funciones))
    tablas = re.findall(r"^\s+\('(\w+)', array\[", _texto(MIGRACION), re.M)
    assert len(tablas) == len(set(tablas))
    pgtap = re.findall(r"^  \('(\w+)', '\w+', '", _texto(PGTAP), re.M)
    assert len(pgtap) == len(set(pgtap))


def test_las_funciones_definer_que_no_cruzan_son_las_mismas_en_el_pgtap_y_el_documento():
    pgtap = _texto(PGTAP)
    bloque = pgtap[
        pgtap.index("create temp table definer_sin_cruce") : pgtap.index("create temp view definer_sin_declarar")
    ]
    en_pgtap = dict(re.findall(r"^  \('(\w+)', '(.*?)'\)[,;]$", bloque, re.M))
    documento = (
        _texto(DOCUMENTO).split("## Funciones SECURITY DEFINER que no cruzan negocios")[1].split("## Qué hay")[0]
    )
    en_documento = dict(re.findall(r"^\| `(\w+)` \| (.+) \|$", documento, re.M))
    assert en_pgtap
    assert en_pgtap == en_documento
    assert not set(en_pgtap) & set(_funciones_migracion())


def test_la_poda_de_nonces_esta_declarada_como_purga():
    assert _funciones_migracion()["consume_oauth_state_nonce"] == "purga"
    assert _tablas_migracion()["oauth_state_nonces"] == (("purga",), ())


def test_el_registro_de_conexiones_de_calendar_lo_lee_la_purga():
    assert _tablas_posteriores()["calendar_conexiones"] == (("purga",), ())
