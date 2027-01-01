"""Listas que se mantienen a mano en más de un lugar: cada una tiene un test que falla si difieren.

Cubiertas aquí: raíces de paquete de pyproject.toml, FRONTENDS (verificar.py / CI / dependabot), plantillas SQL de
`platform/infra/rls-policy-templates` contra `supabase/migrations`, campos de PII (Python / Sentry de los frontends)
y slugs reservados (base / código Python / web-frontend).
Cubiertas en otros tests: CAMPOS_EXTRA_PERMITIDOS, paquetes del pip install, módulos del import-check, allowlists
pgTAP, archivos .py de mypy `files`, contratos y permisos.
"""

import ast
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent


def _leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


# --- Raíces de paquete de pyproject.toml ---------------------------------------------------------------------------


def _lista_toml(texto: str, seccion: str, clave: str) -> list[str]:
    """Valores de `clave = [ ... ]` dentro de `[seccion]` (sin tomllib: el Python local puede ser < 3.11)."""
    m = re.search(rf"^\[{re.escape(seccion)}\]\n(.*?)(?=^\[|\Z)", texto, re.M | re.S)
    assert m, f"falta la sección [{seccion}]"
    c = re.search(rf"^{clave}\s*=\s*\[(.*?)\]", m.group(1), re.M | re.S)
    assert c, f"falta {clave} en [{seccion}]"
    sin_comentarios = re.sub(r"#[^\n]*", "", c.group(1))
    return re.findall(r'"([^"]+)"', sin_comentarios)


def _listas_de_paquetes(texto: str) -> dict[str, list[str]]:
    return {
        "packages.find.where": _lista_toml(texto, "tool.setuptools.packages.find", "where"),
        "pytest pythonpath": _lista_toml(texto, "tool.pytest.ini_options", "pythonpath"),
        "mypy mypy_path": _lista_toml(texto, "tool.mypy", "mypy_path"),
    }


def _raices_reales(raiz: Path) -> set[str]:
    """Carpetas de apps/* y platform/packages/* que contienen al menos un paquete Python (con __init__.py)."""
    candidatas = [*(raiz / "apps").glob("*"), *(raiz / "platform" / "packages").glob("*")]
    return {
        c.relative_to(raiz).as_posix()
        for c in candidatas
        if c.is_dir()
        and "node_modules" not in c.relative_to(raiz).parts
        and any(h.is_dir() and (h / "__init__.py").exists() for h in c.iterdir())
    }


def _diferencias_de_paquetes(texto: str, raiz: Path) -> list[str]:
    errores = []
    listas = _listas_de_paquetes(texto)
    base_nombre, base = next(iter(listas.items()))
    for nombre, lista in listas.items():
        if len(lista) != len(set(lista)):
            errores.append(f"{nombre} tiene entradas repetidas")
        if set(lista) != set(base):
            errores.append(f"{nombre} difiere de {base_nombre}: {sorted(set(lista) ^ set(base))}")
    reales = _raices_reales(raiz)
    for nombre, lista in listas.items():
        if sin_listar := sorted(reales - set(lista)):
            errores.append(f"{nombre}: raíces de paquete sin listar {sin_listar}")
        if inexistentes := sorted(r for r in lista if r not in reales):
            errores.append(f"{nombre}: listadas que no son raíz de paquete {inexistentes}")
    return errores


def test_listas_de_paquetes_de_pyproject_coinciden_entre_si_y_con_el_arbol():
    assert _diferencias_de_paquetes(_leer("pyproject.toml"), RAIZ) == []


def test_listas_de_paquetes_detecta_diferencia_entre_listas():
    texto = _leer("pyproject.toml")
    roto = texto.replace('    "apps/jobs",\n]\nasyncio_mode', "]\nasyncio_mode")
    assert roto != texto
    assert any("pytest pythonpath difiere" in e for e in _diferencias_de_paquetes(roto, RAIZ))


def test_listas_de_paquetes_detecta_raiz_sin_listar_y_listada_inexistente(tmp_path):
    texto = _leer("pyproject.toml")
    # Árbol falso con una raíz real más que las listadas, y sin una de las listadas.
    reales = (_raices_reales(RAIZ) - {"apps/jobs"}) | {"apps/nueva"}
    for r in reales:
        (tmp_path / r / "paquete").mkdir(parents=True)
        (tmp_path / r / "paquete" / "__init__.py").write_text("")
    errores = _diferencias_de_paquetes(texto, tmp_path)
    assert any("sin listar ['apps/nueva']" in e for e in errores)
    assert any("que no son raíz de paquete ['apps/jobs']" in e for e in errores)


# --- FRONTENDS: verificar.py / matriz del CI / dependabot -----------------------------------------------------------


def _frontends_de_texto(fuente: str) -> set[str]:
    """`FRONTENDS` de scripts/verificar.py, evaluada sobre el texto (para probar versiones rotas del archivo)."""
    lista = re.search(r"^FRONTENDS\s*=\s*(\[.*?\])", fuente, re.MULTILINE | re.DOTALL)
    assert lista, "no se encontró FRONTENDS en scripts/verificar.py"
    return set(ast.literal_eval(lista.group(1)))


def _frontends_verificar() -> set[str]:
    spec = importlib.util.spec_from_file_location("verificar", RAIZ / "scripts" / "verificar.py")
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return set(modulo.FRONTENDS)


def _frontends_ci(texto_ci: str) -> set[str]:
    """Rutas de la matriz de frontends del CI: `apps/<app>`, o `platform/<app>` si la expresión del
    `working-directory` lo dice (`matrix.app == '<app>' && 'platform' || 'apps'`)."""
    job = yaml.safe_load(texto_ci)["jobs"]["frontends"]
    paso = next(p for p in job["steps"] if "working-directory" in p)
    en_platform = set(re.findall(r"matrix\.app == '([^']+)' && 'platform'", paso["working-directory"]))
    return {f"{'platform' if app in en_platform else 'apps'}/{app}" for app in job["strategy"]["matrix"]["app"]}


def _frontends_dependabot(texto: str) -> set[str]:
    return {u["directory"].strip("/") for u in yaml.safe_load(texto)["updates"] if u["package-ecosystem"] == "npm"}


def test_frontends_coinciden_en_verificar_ci_y_dependabot():
    esperados = _frontends_verificar()
    assert _frontends_ci(_leer(".github/workflows/ci.yml")) == esperados
    assert _frontends_dependabot(_leer(".github/dependabot.yml")) == esperados


def test_frontends_existen_en_disco():
    for ruta in _frontends_verificar():
        assert (RAIZ / ruta / "package.json").exists(), ruta


def test_frontends_detecta_un_frontend_que_falta_en_dependabot():
    texto = _leer(".github/dependabot.yml")
    roto = re.sub(r'  - package-ecosystem: npm\n    directory: "/apps/admin-frontend"\n(?:    [^\n]*\n)+', "", texto)
    assert roto != texto
    assert _frontends_dependabot(roto) != _frontends_verificar()


def test_frontends_detecta_un_frontend_que_falta_en_la_matriz_del_ci():
    ci = _leer(".github/workflows/ci.yml")
    roto = ci.replace(
        "app: [dashboard-frontend, admin-frontend, web-frontend]", "app: [dashboard-frontend, admin-frontend]"
    )
    assert roto != ci
    assert _frontends_ci(roto) != _frontends_verificar()


@pytest.mark.parametrize("quitar", ["verificar", "ci", "dependabot"])
def test_frontends_quitar_web_frontend_de_cualquiera_de_los_tres_lugares_rompe_la_sincronia(quitar):
    """Por separado: sacar `web-frontend` de FRONTENDS, de la matriz del CI o de dependabot deja de coincidir."""
    verificar = _leer("scripts/verificar.py")
    ci = _leer(".github/workflows/ci.yml")
    dependabot = _leer(".github/dependabot.yml")
    # La sincronía de partida vale (el test de arriba), y web-frontend está en los tres.
    assert "apps/web-frontend" in _frontends_de_texto(verificar)
    assert "apps/web-frontend" in _frontends_ci(ci)
    assert "apps/web-frontend" in _frontends_dependabot(dependabot)
    if quitar == "verificar":
        verificar_roto = verificar.replace(', "apps/web-frontend"]', "]")
        assert verificar_roto != verificar
        verificar = verificar_roto
    elif quitar == "ci":
        ci_roto = ci.replace("admin-frontend, web-frontend]", "admin-frontend]")
        assert ci_roto != ci
        ci = ci_roto
    else:
        dependabot_roto = re.sub(
            r'  - package-ecosystem: npm\n    directory: "/apps/web-frontend"\n(?:    [^\n]*\n)+', "", dependabot
        )
        assert dependabot_roto != dependabot
        dependabot = dependabot_roto
    tres = [_frontends_de_texto(verificar), _frontends_ci(ci), _frontends_dependabot(dependabot)]
    assert not all(lugar == tres[0] for lugar in tres)


def test_cada_carpeta_con_package_json_tiene_su_entrada_en_dependabot_y_en_verificar():
    """Todo frontend de `apps/` está en los tres lugares; la plantilla del admin es copia y no tiene entrada."""
    en_disco = {p.parent.relative_to(RAIZ).as_posix() for p in (RAIZ / "apps").glob("*/package.json")}
    assert en_disco  # hay frontends
    assert en_disco == _frontends_verificar()
    assert en_disco == _frontends_dependabot(_leer(".github/dependabot.yml"))


def _corte_franja_pantalla(tsx: str) -> str:
    """Hora en la que termina la franja "Mañana" del selector de horarios, como HH:00."""
    m = re.search(r'\{\s*nombre:\s*"Mañana",\s*hasta:\s*(\d+)', tsx)
    assert m, "falta la franja Mañana en SelectorDeHorarios.tsx"
    return f"{int(m.group(1)):02d}:00"


def _corte_franja_base(sql: str) -> str:
    m = re.search(r"c_corte constant time := '(\d{2}:\d{2})'", sql)
    assert m, "falta c_corte en lista_espera_fijar_franja"
    return m.group(1)


def _migracion_de_franja() -> str:
    """La última migración que define el disparador de la franja: es la que queda en la base."""
    definen = [
        sql
        for ruta in sorted((RAIZ / "supabase/migrations").glob("*.sql"))
        if "function public.lista_espera_fijar_franja" in (sql := ruta.read_text(encoding="utf-8"))
    ]
    assert definen, "ninguna migración define lista_espera_fijar_franja"
    return definen[-1]


def test_corte_entre_manana_y_tarde_coincide_en_pantalla_y_base():
    pantalla = _leer("apps/web-frontend/src/compartido/horarios/SelectorDeHorarios.tsx")
    assert _corte_franja_pantalla(pantalla) == _corte_franja_base(_migracion_de_franja())


def test_corte_entre_manana_y_tarde_detecta_una_diferencia():
    pantalla = '{ nombre: "Mañana", hasta: 13 },'
    assert _corte_franja_pantalla(pantalla) != _corte_franja_base(_migracion_de_franja())


def test_dependabot_cubre_python_con_un_solo_pyproject_y_grupos_de_minor_y_patch():
    """Hay un único `pyproject.toml` (todas las apps y paquetes Python se instalan desde él) y dependabot lo
    cubre en `/`; si apareciera otro, hace falta otra entrada con su directorio."""
    manifiestos = {
        p.parent.relative_to(RAIZ).as_posix()
        for p in RAIZ.rglob("pyproject.toml")
        if not {"node_modules", ".venv", ".git", ".local"} & set(p.relative_to(RAIZ).parts)
    }
    config = yaml.safe_load(_leer(".github/dependabot.yml"))
    pip = {u["directory"].strip("/") or "." for u in config["updates"] if u["package-ecosystem"] == "pip"}
    assert manifiestos == pip
    for u in config["updates"]:
        assert set(next(iter(u["groups"].values()))["update-types"]) == {"minor", "patch"}, u["directory"]


# --- Checks requeridos de los frontends: matriz del CI vs AGENTS.md y ARCHITECTURE.md -------------------------


def _checks_del_ci() -> set[str]:
    """Nombre de cada check que publica el CI (los de matriz, uno por elemento), sin el job auxiliar de cambios."""
    jobs = yaml.safe_load(_leer(".github/workflows/ci.yml"))["jobs"]
    checks: set[str] = set()
    for clave, job in jobs.items():
        if clave == "cambios":
            continue
        apps = job.get("strategy", {}).get("matrix", {}).get("app")
        if apps:
            checks |= {f"{job['name']} ({app})" for app in apps}
        else:
            checks.add(job["name"])
    return checks


def _checks_listados(doc: str, marcador: str) -> set[str]:
    """Los nombres entre comillas invertidas de la oración que sigue a `marcador`, hasta el primer punto."""
    texto = _leer(doc)
    assert texto.count(marcador) == 1, (doc, marcador)
    oracion = re.split(r"\.(?:\s|$)", texto.split(marcador, 1)[1], maxsplit=1)[0]
    return set(re.findall(r"`([^`]+)`", oracion))


@pytest.mark.parametrize(
    ("doc", "marcador"),
    [("AGENTS.md", "Checks: "), ("ARCHITECTURE.md", "Checks que deben estar en verde antes de mergear: ")],
)
def test_los_checks_requeridos_de_la_documentacion_son_exactamente_los_del_ci(doc, marcador):
    assert _checks_listados(doc, marcador) == _checks_del_ci()


def test_la_lista_de_checks_detecta_un_check_que_falta_o_sobra():
    ci = _checks_del_ci()
    assert "Lint y typecheck (frontends) (web-frontend)" in ci
    assert _checks_listados("AGENTS.md", "Checks: ") - {"Escaneo de secretos"} != ci


def test_los_checks_de_cada_frontend_figuran_en_la_lista_de_checks_requeridos():
    job = yaml.safe_load(_leer(".github/workflows/ci.yml"))["jobs"]["frontends"]
    for app in job["strategy"]["matrix"]["app"]:
        check = f"`{job['name']} ({app})`"
        for doc in ("AGENTS.md", "ARCHITECTURE.md"):
            assert check in _leer(doc), f"{doc} no lista el check {check}"


# --- Plantillas SQL vs migraciones -------------------------------------------------------------------------------


def _lineas_sql(texto: str) -> list[str]:
    """Líneas con contenido (sin comentarios `--`, sin vacías, con espacios normalizados)."""
    salida = []
    for linea in texto.splitlines():
        limpia = re.sub(r"\s+", " ", linea.split("--", 1)[0]).strip()
        if limpia:
            salida.append(limpia)
    return salida


def _plantilla_contenida_en(plantilla: str, migracion: str) -> bool:
    """Equivalente: todo el contenido de la plantilla está, en orden, en la migración (que puede sumar lo de
    turnos, ya que la plantilla solo trae la parte de plataforma)."""
    resto = iter(_lineas_sql(migracion))
    return all(linea in resto for linea in _lineas_sql(plantilla))


def test_cada_plantilla_tiene_su_migracion_equivalente():
    plantillas = sorted((RAIZ / "platform" / "infra" / "rls-policy-templates").glob("*.sql"))
    assert plantillas
    for p in plantillas:
        m = RAIZ / "supabase" / "migrations" / p.name
        assert m.exists(), f"{p.name}: sin migración en supabase/migrations"
        assert _plantilla_contenida_en(p.read_text(encoding="utf-8"), m.read_text(encoding="utf-8")), (
            f"{p.name}: la migración no contiene el contenido de la plantilla"
        )


def test_plantilla_detecta_contenido_distinto():
    p = next((RAIZ / "platform" / "infra" / "rls-policy-templates").glob("*_platform_core.sql"))
    texto = p.read_text(encoding="utf-8")
    assert _plantilla_contenida_en(texto, texto)
    linea = next(x for x in texto.splitlines() if x.strip() and not x.strip().startswith("--"))
    assert not _plantilla_contenida_en(texto, texto.replace(linea, linea + " /* distinto */ x", 1))
    assert not _plantilla_contenida_en(texto, "")


# --- Campos de PII: filtro de Python vs beforeSend de cada frontend -------------------------------------------------


def _sentry_de_frontends() -> dict[str, Path]:
    """Cada `observabilidad/sentry.ts` bajo apps/* y platform/* (tolera cambios de nombre de carpeta)."""
    rutas = [
        *(RAIZ / "apps").glob("*/src/observabilidad/sentry.ts"),
        *(RAIZ / "platform").glob("*/src/observabilidad/sentry.ts"),
    ]
    return {r.relative_to(RAIZ).as_posix(): r for r in rutas}


def _campos_pii_ts(texto: str) -> set[str]:
    m = re.search(r"export const CAMPOS_PII[^=]*=\s*\[(.*?)\]", texto, re.S)
    assert m, "falta CAMPOS_PII"
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def test_campos_pii_de_python_coinciden_con_el_before_send_de_cada_frontend():
    from turnos_observabilidad.pii import PII_CAMPOS

    frontends = _sentry_de_frontends()
    assert len(frontends) >= 4, f"se esperaban los sentry.ts de los 4 frontends: {sorted(frontends)}"
    for nombre, ruta in frontends.items():
        assert _campos_pii_ts(ruta.read_text(encoding="utf-8")) == set(PII_CAMPOS), nombre


def test_campos_pii_detecta_diferencia():
    from turnos_observabilidad.pii import PII_CAMPOS

    texto = next(iter(_sentry_de_frontends().values())).read_text(encoding="utf-8")
    roto = texto.replace('"phone",', "", 1)
    assert roto != texto
    assert _campos_pii_ts(roto) != set(PII_CAMPOS)


def test_campos_pii_de_la_web_incluyen_email_codigo_token_e_ip():
    ruta = RAIZ / "apps" / "web-frontend" / "src" / "observabilidad" / "sentry.ts"
    assert {"email", "codigo", "token", "ip"} <= _campos_pii_ts(ruta.read_text(encoding="utf-8"))


# --- Slugs reservados: base / código Python / web-frontend ------------------------------------------------------------


def _reservados_web(texto: str) -> list[str]:
    m = re.search(r"export const SLUGS_RESERVADOS[^=]*=\s*\[(.*?)\]", texto, re.S)
    assert m, "falta SLUGS_RESERVADOS"
    return re.findall(r'"([^"]+)"', m.group(1))


def _reservados_migracion() -> set[str]:
    """La lista vigente: la de la última migración que define `slug_reservado` (la lista crece con otra migración)."""
    definiciones = [
        re.sub(r"--[^\n]*", "", f.read_text(encoding="utf-8"))
        for f in sorted((RAIZ / "supabase" / "migrations").glob("*.sql"))
    ]
    sql = [d for d in definiciones if re.search(r"create (or replace )?function public\.slug_reservado", d)][-1]
    m = re.search(r"create (?:or replace )?function public\.slug_reservado.*?array\[(.*?)\]::text\[\]", sql, re.S)
    assert m, "no se encontró la lista en slug_reservado"
    return set(re.findall(r"'([^']+)'", m.group(1)))


def test_slugs_reservados_del_web_frontend_coinciden_con_la_base_y_con_python():
    from platform_admin.slugs_reservados import SLUGS_RESERVADOS

    web = _reservados_web(_leer("apps/web-frontend/src/slugs/reservados.ts"))
    assert len(web) == len(set(web)), "SLUGS_RESERVADOS del web-frontend tiene repetidos"
    assert set(web) == _reservados_migracion()
    assert set(web) == set(SLUGS_RESERVADOS)


def test_slugs_reservados_detecta_diferencia():
    texto = _leer("apps/web-frontend/src/slugs/reservados.ts")
    roto = re.sub(r'  "www",\r?\n', "", texto, count=1)
    assert roto != texto
    assert set(_reservados_web(roto)) != _reservados_migracion()


def _regla_de_slug_web(texto: str) -> tuple[str, int]:
    patron = re.search(r"const FORMATO_SLUG = /\^(.*?)\$/;", texto)
    largo = re.search(r"export const MAX_LARGO_SLUG = (\d+);", texto)
    assert patron and largo, "faltan FORMATO_SLUG o MAX_LARGO_SLUG en reservados.ts"
    return patron.group(1), int(largo.group(1))


def _regla_de_slug_backend(texto: str) -> tuple[str, int]:
    patron = re.search(r'PATRON_SLUG = re\.compile\(r"(.*?)\\Z"\)', texto)
    largo = re.search(r"MAX_LARGO_SLUG = (\d+)", texto)
    assert patron and largo, "faltan PATRON_SLUG o MAX_LARGO_SLUG en negocio.py"
    return patron.group(1).replace("(?:", "("), int(largo.group(1))


def test_regla_de_formato_del_slug_del_web_frontend_coincide_con_el_web_backend():
    web = _regla_de_slug_web(_leer("apps/web-frontend/src/slugs/reservados.ts"))
    backend = _regla_de_slug_backend(_leer("apps/web-backend/web_backend/negocio.py"))
    assert web == backend


def test_regla_de_slug_detecta_diferencia():
    texto = _leer("apps/web-frontend/src/slugs/reservados.ts")
    roto = texto.replace("MAX_LARGO_SLUG = 100", "MAX_LARGO_SLUG = 40")
    assert roto != texto
    backend = _regla_de_slug_backend(_leer("apps/web-backend/web_backend/negocio.py"))
    assert _regla_de_slug_web(roto) != backend


# --- Plantillas de turno del CHECK del outbox -------------------------------------------------------------------------


# La última migración que redefine el CHECK de plantillas del outbox: es el vigente.
MIGRACION_DEL_CHECK_DE_PLANTILLAS = "supabase/migrations/20260103005660_reasignacion_de_turnos.sql"


def _plantillas_de_turno_del_check() -> frozenset[str]:
    """Las plantillas del cliente del CHECK de `notification_outbox`, sin las de cambio de horario."""
    sql = re.sub(r"--[^\n]*", "", _leer(MIGRACION_DEL_CHECK_DE_PLANTILLAS))
    check = re.search(r"destino = 'cliente' and template in \(([^)]*)\)", sql)
    assert check, "falta el CHECK de plantillas del cliente"
    del_cliente = frozenset(re.findall(r"'([a-z_]+)'", check.group(1)))
    return frozenset(p for p in del_cliente if not p.startswith("cambio_horario_"))


def test_las_plantillas_de_turno_del_check_de_la_tabla_coinciden_con_las_conocidas():
    from turnos_negocio import plantillas_conocidas

    assert _plantillas_de_turno_del_check() == plantillas_conocidas()


def test_las_plantillas_y_canales_de_los_avisos_coinciden_con_el_check_de_la_tabla():
    """Las plantillas de `turnos_negocio` y los canales de `turnos_dominio` son los que admite el CHECK del outbox."""
    from turnos_dominio.avisos import CANALES_DE_AVISO
    from turnos_negocio import plantillas_cliente, plantillas_negocio

    # el CHECK de plantillas vigente es el de la última migración que lo redefine; el de canales, el de la original
    sql = re.sub(r"--[^\n]*", "", _leer(MIGRACION_DEL_CHECK_DE_PLANTILLAS))
    sql_canales = re.sub(r"--[^\n]*", "", _leer("supabase/migrations/20260103004000_outbox_multicanal.sql"))
    cliente = re.search(r"destino = 'cliente' and template in \(([^)]*)\)", sql)
    negocio = re.search(r"destino = 'negocio' and template in \(([^)]*)\)", sql)
    canales = re.search(r"channel is not null and channel in \(([^)]*)\)", sql_canales)
    assert cliente and negocio and canales, "faltan los CHECK de plantillas o de canal del outbox"

    def _valores(texto: str) -> frozenset[str]:
        return frozenset(re.findall(r"'([a-z_]+)'", texto))

    assert _valores(cliente.group(1)) == plantillas_cliente()
    assert _valores(negocio.group(1)) - {"sincronizacion_calendar"} == plantillas_negocio()
    assert _valores(canales.group(1)) == CANALES_DE_AVISO


# --- Avisos que encola el job de vencimiento ------------------------------------------------------------------------


def _migracion_de_vencimiento() -> str:
    return re.sub(r"--[^\n]*", "", _leer("supabase/migrations/20260103004500_vencimiento_encola_para_todo_canal.sql"))


def test_las_plantillas_que_encola_el_job_de_vencimiento_son_las_de_turnos_negocio():
    """Las dos funciones SQL escriben el nombre de la plantilla a mano: tiene que ser el de `turnos_negocio`."""
    from turnos_negocio import PLANTILLA_CAMBIO_HORARIO_VENCIDO, PLANTILLA_VENCIMIENTO, plantillas_cliente

    encoladas = re.findall(r"d\.canal_origen, '([a-z_]+)'", _migracion_de_vencimiento())
    assert encoladas == [PLANTILLA_VENCIMIENTO, PLANTILLA_CAMBIO_HORARIO_VENCIDO]
    assert set(encoladas) <= plantillas_cliente()


def test_el_canal_de_origen_que_elige_el_job_de_vencimiento_es_el_de_la_regla_compartida_del_dominio():
    """Orden de preferencia de canales (Telegram, WhatsApp, email) igual en el SQL del job y en `turnos_dominio`."""
    from turnos_dominio.avisos import SQL_FICHA_PARA_AVISO

    patron = r"case \w+\.canal when 'telegram' then 0 when 'whatsapp' then 1 else 2 end"
    assert len(re.findall(patron, _migracion_de_vencimiento())) == 2  # una por función
    assert len(re.findall(patron, SQL_FICHA_PARA_AVISO)) == 1


def test_la_migracion_de_vencimiento_encola_solo_fichas_vigentes_y_tenants_activos_con_primer_intento_inmediato():
    sql = _migracion_de_vencimiento()
    assert sql.count("t.status = 'active'") == 2 and sql.count("ec.deleted_at is null") == 2
    assert sql.count("cc.verificado_at is not null") == 2
    assert len(re.findall(r"now\(\)\s+from destinos d", sql)) == 2  # sin demora: lo envía el enviador, no el job


# --- Actions de Turnstile: backends contra frontends ---------------------------------------------------------------


def _actions_de_turnstile_en_backends() -> set[str]:
    """Las actions con que cada backend pide verificar el captcha (cadenas en `rutas_auth`, `rutas_acceso`, ...)."""
    rutas = {
        "apps/shared/turnos_sesion/rutas_auth.py": r'ACCION_TURNSTILE_LOGIN = "(\w+)"',
        "apps/dashboard-backend/dashboard_backend/rutas_auth.py": r'exigir_turnstile\([^)]*"(\w+)"\)',
        "apps/dashboard-backend/dashboard_backend/rutas_recuperacion.py": r'ACCION_TURNSTILE_\w+ = "(\w+)"',
        "apps/web-backend/web_backend/rutas_acceso.py": r'verificar_captcha\([^)]*"(\w+)"\)',
        "apps/web-backend/web_backend/rutas_reportes.py": r'verificar_captcha\([^)]*"(\w+)"\)',
    }
    encontradas: set[str] = set()
    for ruta, patron in rutas.items():
        coincidencias = re.findall(patron, _leer(ruta))
        assert coincidencias, f"{ruta}: no se encontró la action de Turnstile"
        encontradas.update(coincidencias)
    return encontradas


def _actions_de_turnstile_en_frontends() -> set[str]:
    """Las actions que declaran los widgets: `useTurnstile("...")` del dashboard y la web, `ACCION_LOGIN` del admin."""
    encontradas = set(
        re.findall(r'ACCION_LOGIN = "(\w+)"', _leer("apps/admin-frontend/src/compartido/WidgetTurnstile.tsx"))
    )
    for app in ("dashboard-frontend", "web-frontend"):
        for archivo in (RAIZ / "apps" / app / "src").rglob("*.tsx"):
            if ".test." not in archivo.name:
                encontradas.update(re.findall(r'useTurnstile\("(\w+)"\)', archivo.read_text(encoding="utf-8")))
    return encontradas


def test_las_actions_de_turnstile_de_los_backends_son_las_de_los_frontends():
    backends = _actions_de_turnstile_en_backends()
    assert backends == {
        "login",
        "aceptar_invitacion",
        "recuperar_contrasena",
        "nueva_contrasena",
        "pedir_codigo",
        "denunciar",
    }
    assert _actions_de_turnstile_en_frontends() == backends


def test_las_actions_de_turnstile_son_validas_para_cloudflare():
    # Cloudflare admite hasta 32 caracteres: letras, números, guion y guion bajo.
    for accion in _actions_de_turnstile_en_backends():
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,32}", accion), accion
