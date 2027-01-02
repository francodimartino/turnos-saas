"""`end_customers` ya no tiene las columnas `channel` y `channel_user_id`: el canal de chat vive en `canales_cliente`.

Ninguna sentencia SQL del repo (código, tests, pgTAP) puede usarlas, y ninguna migración posterior a la que las borra.
El detector distingue las columnas de `end_customers` de los homónimos que sí existen:

- `bot_sessions`, `notification_outbox`, `notifications_log`, `inbound_messages` tienen su propia `channel`
  (y `bot_sessions`, también `channel_user_id`);
- las funciones `release_expired_pending_overlaps` y `resolve_outbox_delivery` devuelven campos con esos nombres;
- el alias `as channel` de las respuestas de la API.

Lo que NO se puede distinguir sin un parser de SQL completo: una sentencia que junta `end_customers` con una de esas
tablas y usa `channel` sin calificar. Ahí solo se detecta el uso calificado (`ec.channel`, `end_customers.channel`) y la
lista de columnas de un `insert into end_customers (...)`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from git_aislado import run_git

RAIZ = Path(__file__).resolve().parents[1]
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION_QUE_BORRA = "20260103004600_borrar_canal_viejo_de_end_customers.sql"
MIGRACION_QUE_ANOTA_CALENDAR = "20260103005840_calendar_id_nuevo_al_retirar.sql"

COLUMNAS = r"(?:channel_user_id|channel)"

# Uso calificado con el nombre de la tabla o con `ec` (el alias de casi todo el repo); los demás alias se resuelven
# leyendo la sentencia: `from|join|update|using|into end_customers [as] alias`.
_CALIFICADA = re.compile(rf"\b(?:ec|end_customers)\.{COLUMNAS}\b", re.I)
_NO_ES_ALIAS = (
    "where|set|on|join|left|right|inner|cross|full|natural|lateral|using|values|returning|order|group|limit|offset|"
    "for|union|select|having|window|except|intersect|do|when|then|and|or"
)
_ALIAS_DE_END_CUSTOMERS = re.compile(
    rf"\b(?:from|join|update|using|into)\s+(?:public\.)?end_customers\b(?:\s+(?:as\s+)?(?!(?:{_NO_ES_ALIAS})\b)(\w+))?",
    re.I,
)
_LITERAL = re.compile(r"'(?:[^']|'')*'")
# Excepción explícita y acotada: la etiqueta `channel_user_id` que la auditoría de la anonimización deja en la lista de
# campos anonimizados (`fields_anonymized`) es un nombre de campo del registro, no una columna de `end_customers`.
_ETIQUETA_DE_AUDITORIA = re.compile(r"""(['"])channel_user_id\1""")
_INSERT = re.compile(r"insert\s+into\s+(?:public\.)?end_customers\s*\(([^)]*)\)", re.I)
_SIN_CALIFICAR = re.compile(rf"(?<![\w.]){COLUMNAS}\b(?!\s*\()", re.I)
_ALIAS_DE_SALIDA = re.compile(rf"\bas\s+{COLUMNAS}\b", re.I)
# Tablas y funciones que tienen sus propios `channel` / `channel_user_id`: con una de ellas en la sentencia, una columna
# sin calificar es ambigua y no se la cuenta.
_DUENOS_DE_CHANNEL = re.compile(
    r"\b(?:bot_sessions|notification_outbox|notifications_log|inbound_messages|processed_webhook_events"
    r"|claim_notification_outbox|enqueue_notification|record_notification_attempt|release_expired_pending_overlaps"
    r"|resolve_outbox_delivery|reclamar_avisos_telegram)\b",
    re.I,
)
# Aserciones de que las columnas ya no están: nombran la tabla y la columna a propósito.
_AUSENCIA = re.compile(r"\bhasnt_column\b", re.I)


def _sin_comentarios_sql(texto: str) -> str:
    return "\n".join(re.sub(r"--.*$", "", linea) for linea in texto.splitlines())


def _alias_de_end_customers(sentencia: str) -> set[str]:
    return {m.group(1) for m in _ALIAS_DE_END_CUSTOMERS.finditer(sentencia) if m.group(1)}


def usos_en_sentencia(sentencia: str) -> list[str]:
    """Usos de las columnas borradas de `end_customers` dentro de UNA sentencia SQL."""
    if _AUSENCIA.search(sentencia):
        return []
    if re.search(r"\baudit_log", sentencia, re.I):
        sentencia = _ETIQUETA_DE_AUDITORIA.sub("''", sentencia)
    usos = [m.group(0) for m in _CALIFICADA.finditer(sentencia)]
    for alias in _alias_de_end_customers(sentencia) - {"ec", "end_customers"}:
        usos += [m.group(0) for m in re.finditer(rf"\b{re.escape(alias)}\.{COLUMNAS}\b", sentencia, re.I)]
    for m in _INSERT.finditer(sentencia):
        usos += [c.strip() for c in m.group(1).split(",") if re.fullmatch(COLUMNAS, c.strip(), re.I)]
    # los literales no cuentan para decidir si hay otra tabla: nombrarla dentro de un texto no apaga la detección
    if re.search(r"\bend_customers\b", sentencia, re.I) and not _DUENOS_DE_CHANNEL.search(
        _LITERAL.sub("''", sentencia)
    ):
        sin_alias = _ALIAS_DE_SALIDA.sub("", sentencia)
        usos += [m.group(0) for m in _SIN_CALIFICAR.finditer(sin_alias)]
    return usos


def usos_en_sql(texto: str) -> list[str]:
    usos: list[str] = []
    for sentencia in _sin_comentarios_sql(texto).split(";"):
        usos += usos_en_sentencia(sentencia)
    return usos


def _cadenas_de_python(codigo: str) -> list[str]:
    """Cada literal de texto del módulo; de un f-string, sus partes literales con `{}` por cada campo."""
    cadenas: list[str] = []
    partes_de_f_string: set[int] = set()
    for nodo in ast.walk(ast.parse(codigo)):
        if isinstance(nodo, ast.JoinedStr):
            partes_de_f_string.update(id(v) for v in nodo.values)
            cadenas.append(
                "".join(
                    v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}" for v in nodo.values
                )
            )
        elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in partes_de_f_string:
            cadenas.append(nodo.value)
    return cadenas


def usos_en_python(codigo: str) -> list[str]:
    usos = [m.group(0) for m in _CALIFICADA.finditer(codigo)]
    for cadena in _cadenas_de_python(codigo):
        for sentencia in cadena.split(";"):
            usos += usos_en_sentencia(sentencia)
    return usos


# --- El detector en sí: distingue lo borrado de los homónimos --------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "select ec.channel_user_id from public.end_customers ec where ec.id = $1",
        "select c.channel_user_id from public.end_customers c where c.id = $1",
        "select c.channel from public.end_customers as c",
        "select e.channel_user_id from public.bookings b join public.end_customers e on e.id = b.end_customer_id",
        "update public.end_customers x set name = null from public.bookings b where x.channel = 'telegram'",
        "delete from public.bot_sessions bs using public.end_customers cli where cli.channel_user_id = bs.channel",
        "select 'notification_outbox' as t, channel_user_id from public.end_customers",
        "select id from public.end_customers where name = 'bot_sessions' and channel = 'telegram'",
        "select ec.channel from public.end_customers ec",
        "insert into public.end_customers (id, tenant_id, channel, channel_user_id) values ($1, $2, 'telegram', 'x')",
        "insert into end_customers (tenant_id, channel_user_id) values ($1, $2)",
        "update public.end_customers set deleted_at = now(), channel = null, channel_user_id = null where id = $1",
        "select channel_user_id from public.end_customers where id = $1",
        "select channel, name from public.end_customers where tenant_id = $1",
        "select * from public.end_customers where tenant_id = $1 and channel_user_id = $2",
        "select ec.id from public.end_customers ec join public.bot_sessions bs on bs.channel = ec.channel",
        "select o.id from public.notification_outbox o join public.end_customers ec on ec.id = o.end_customer_id "
        "where ec.channel_user_id is not null",
    ],
)
def test_detecta_el_uso_real_de_las_columnas_borradas(sql):
    assert usos_en_sentencia(sql), sql


@pytest.mark.parametrize(
    "sql",
    [
        "insert into public.bot_sessions (tenant_id, channel, channel_user_id) values ($1, 'telegram', $2)",
        "select state from public.bot_sessions where tenant_id = $1 and channel = $2 and channel_user_id = $3",
        "select channel, status from public.notification_outbox where end_customer_id = $1",
        "select channel from public.notifications_log where end_customer_id = $1",
        "select channel, channel_user_id from public.resolve_outbox_delivery($1)",
        "select * from public.release_expired_pending_overlaps($1, $2)",
        "select ec.id, ec.name from public.end_customers ec where ec.id = $1",
        "select channel_user_hash from public.end_customers where id = $1",
        "select c.channel_user_hash, c.name from public.end_customers c where c.id = $1",
        "select o.channel from public.notification_outbox o join public.end_customers c on c.id = o.end_customer_id",
        "select jsonb_build_array('channel_user_id') from public.end_customers e join public.audit_log a on true",
        "insert into public.end_customers (id, tenant_id, channel_user_hash, deleted_at) values ($1, $2, $3, now())",
        "select id, (select cc.canal from public.canales_cliente cc where cc.end_customer_id = end_customers.id "
        "limit 1) as channel from public.end_customers",
        "select hasnt_column('public', 'end_customers', 'channel', 'end_customers ya no tiene channel')",
        "select public.pseudonymize_channel_user($1, 'telegram', $2)",
        "select set_config('app.requesting_channel_user_id', $1, true)",
    ],
)
def test_no_confunde_las_columnas_borradas_con_homonimos(sql):
    assert usos_en_sentencia(sql) == [], sql


def test_el_detector_de_python_lee_literales_concatenados_y_f_strings():
    codigo = (
        'SQL = ("select channel_user_id "\n'
        '       "from public.end_customers where id = $1")\n'
        'OTRA = f"select {COLS} from public.end_customers where channel = $1"\n'
        'OK = "select channel from public.bot_sessions"\n'
    )
    assert len(usos_en_python(codigo)) == 2


# --- El repo -----------------------------------------------------------------------------------------------------

_RAICES = ("apps", "platform", "scripts", "tests", "supabase/tests", "local")
_EXCLUIDOS = (
    # copia de migraciones históricas (un test la compara con supabase/migrations)
    "platform/infra/rls-policy-templates/",
    "node_modules/",
    "/.venv/",
    "tests/test_end_customers_sin_canal_viejo.py",
    # recrea las columnas a propósito para probar la migración que las borra sobre datos previos
    "tests/integracion/test_borrar_canal_viejo_migracion.py",
)


def archivos_versionados(raiz: Path, sufijos: tuple[str, ...], carpetas: tuple[str, ...]) -> list[Path]:
    """Archivos que git versiona (`git ls-files`) bajo `carpetas` y con algún `sufijo`, ordenados y sin repetir.

    Lo ignorado por git (copias locales que arma el CI, cachés) no se recorre: no es parte del repo.
    """
    salida = run_git(
        "ls-files", "-z", "--cached", "--", *(carpeta or "." for carpeta in carpetas), cwd=raiz, check=False, text=False
    )
    if salida.returncode != 0:
        raise RuntimeError(f"git ls-files falló en {raiz}: {salida.stderr.decode('utf-8', 'replace').strip()}")
    rutas = {r for r in salida.stdout.decode("utf-8").split("\0") if r}
    return sorted(raiz / r for r in rutas if r.endswith(sufijos) and (raiz / r).is_file())


def _archivos(sufijo: str) -> list[Path]:
    return [
        ruta
        for ruta in archivos_versionados(RAIZ, (sufijo,), _RAICES)
        if not any(
            x in f"/{ruta.relative_to(RAIZ).as_posix()}" or ruta.relative_to(RAIZ).as_posix().startswith(x)
            for x in _EXCLUIDOS
        )
    ]


def _git(cwd: Path, *args: str) -> None:
    run_git(*args, cwd=cwd)


def _repo_de_prueba(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("supabase/tests/platform_*.sql\n", encoding="utf-8")
    (tmp_path / "supabase" / "tests").mkdir(parents=True)
    (tmp_path / "supabase" / "tests" / "platform_copia.sql").write_text("select channel from end_customers;", "utf-8")
    (tmp_path / "supabase" / "tests" / "turnos_ok.sql").write_text("select 1;", encoding="utf-8")
    (tmp_path / "supabase" / "tests" / "turnos_viejo.sql").write_text(
        "select ec.channel from end_customers ec;", "utf-8"
    )
    (tmp_path / "con espacio.sql").write_text("select 2;", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    return tmp_path


def test_un_archivo_ignorado_con_el_patron_viejo_no_se_recorre(tmp_path):
    repo = _repo_de_prueba(tmp_path)
    nombres = {r.relative_to(repo).as_posix() for r in archivos_versionados(repo, (".sql",), ("supabase/tests",))}
    assert "supabase/tests/platform_copia.sql" not in nombres
    assert nombres == {"supabase/tests/turnos_ok.sql", "supabase/tests/turnos_viejo.sql"}


def test_un_archivo_versionado_con_el_patron_viejo_si_se_detecta(tmp_path):
    repo = _repo_de_prueba(tmp_path)
    archivos = archivos_versionados(repo, (".sql",), ("supabase/tests",))
    hallazgos = {r.name: usos_en_sql(r.read_text(encoding="utf-8")) for r in archivos}
    assert hallazgos["turnos_ok.sql"] == [] and hallazgos["turnos_viejo.sql"] != []


def test_sin_archivos_versionados_o_con_raiz_inexistente_devuelve_vacio(tmp_path):
    _git(tmp_path, "init", "-q")
    assert archivos_versionados(tmp_path, (".sql",), ("supabase/tests",)) == []
    assert archivos_versionados(tmp_path, (".sql",), ("no_existe",)) == []


def test_un_archivo_borrado_del_disco_pero_versionado_no_rompe(tmp_path):
    repo = _repo_de_prueba(tmp_path)
    (repo / "con espacio.sql").unlink()
    assert [r.name for r in archivos_versionados(repo, (".sql",), ("",))].count("con espacio.sql") == 0


def test_fuera_de_un_repo_git_falla_con_un_error_claro(tmp_path):
    with pytest.raises(RuntimeError, match="git ls-files"):
        archivos_versionados(tmp_path, (".sql",), ("supabase/tests",))


def test_el_repo_tiene_archivos_para_revisar():
    assert len(_archivos(".py")) > 100 and len(_archivos(".sql")) > 20


def test_ningun_python_usa_las_columnas_borradas_de_end_customers():
    hallazgos = {
        ruta.relative_to(RAIZ).as_posix(): usos
        for ruta in _archivos(".py")
        if (usos := usos_en_python(ruta.read_text(encoding="utf-8")))
    }
    assert hallazgos == {}


def test_ningun_sql_de_pruebas_usa_las_columnas_borradas_de_end_customers():
    hallazgos = {
        ruta.relative_to(RAIZ).as_posix(): usos
        for ruta in _archivos(".sql")
        if (usos := usos_en_sql(ruta.read_text(encoding="utf-8")))
    }
    assert hallazgos == {}


def test_ninguna_migracion_posterior_a_la_que_borra_las_usa():
    posteriores = [m for m in sorted(MIGRACIONES.glob("*.sql")) if m.name > MIGRACION_QUE_BORRA]
    hallazgos = {m.name: usos for m in posteriores if (usos := usos_en_sql(m.read_text(encoding="utf-8")))}
    assert hallazgos == {}


def _funciones_vigentes() -> dict[str, tuple[str, str]]:
    """Última definición de cada función tras aplicar las migraciones en orden: nombre -> (migración, cuerpo)."""
    definiciones: dict[str, tuple[str, str]] = {}
    patron = re.compile(r"create\s+(?:or\s+replace\s+)?function\s+([\w.]+)\s*\(.*?\$(\w*)\$(.*?)\$\2\$", re.S | re.I)
    borrar = re.compile(r"drop\s+function\s+(?:if\s+exists\s+)?([\w.]+)", re.I)
    for migracion in sorted(MIGRACIONES.glob("*.sql")):
        texto = migracion.read_text(encoding="utf-8")
        for m in borrar.finditer(texto):
            definiciones.pop(m.group(1), None)
        for m in patron.finditer(texto):
            definiciones[m.group(1)] = (migracion.name, m.group(3))
    return definiciones


def test_ninguna_funcion_vigente_usa_las_columnas_borradas():
    vigentes = _funciones_vigentes()
    assert "public.anonymize_end_customer_core" in vigentes and "public.unir_end_customers_core" in vigentes
    hallazgos = {
        nombre: (migracion, usos) for nombre, (migracion, cuerpo) in vigentes.items() if (usos := usos_en_sql(cuerpo))
    }
    assert hallazgos == {}


def test_las_funciones_que_recreaba_la_migracion_estan_en_su_ultima_version():
    vigentes = _funciones_vigentes()
    recreadas = (
        "public.anonymize_end_customer_core",
        "public.release_expired_pending_overlaps",
        "public.find_dormant_end_customer",
        "public.reactivate_end_customer",
    )
    esperadas = {n: MIGRACION_QUE_BORRA for n in recreadas}
    # La anonimización se volvió a definir después, a partir de esa versión: tiene que seguir sin las columnas viejas.
    esperadas["public.anonymize_end_customer_core"] = MIGRACION_QUE_ANOTA_CALENDAR
    assert {n: vigentes[n][0] for n in recreadas} == esperadas
    assert usos_en_sql(vigentes["public.anonymize_end_customer_core"][1]) == []
    assert "public.reflejar_canal_en_end_customer" not in vigentes


# --- La migración que las borra ---------------------------------------------------------------------------------


def _migracion_sin_comentarios() -> str:
    return _sin_comentarios_sql((MIGRACIONES / MIGRACION_QUE_BORRA).read_text(encoding="utf-8")).lower()


def test_la_migracion_no_toca_permisos_y_recrea_con_create_or_replace():
    sql = _migracion_sin_comentarios()
    # create or replace conserva los grants de cada función: una migración que los reescribe puede quitarle roles
    assert not re.search(r"\b(grant|revoke)\b", sql)
    assert not re.search(r"\bdrop\s+function\s+public\.(?!reflejar_canal_en_end_customer)", sql)
    for nombre in (
        "anonymize_end_customer_core",
        "unir_end_customers_core",
        "release_expired_pending_overlaps",
        "find_dormant_end_customer",
        "reactivate_end_customer",
    ):
        assert f"create or replace function public.{nombre}(" in sql


def test_la_verificacion_y_el_borrado_van_en_el_mismo_bloque_y_conservan_lo_que_corresponde():
    sql = _migracion_sin_comentarios()
    bloque = sql[sql.index("do $$") :]
    assert bloque.index("lock table public.end_customers") < bloque.index("raise exception")
    assert bloque.index("raise exception") < bloque.index("drop column if exists channel;")
    assert "drop column if exists channel_user_id;" in bloque
    assert "drop column channel_user_hash" not in sql  # el pseudónimo del recontacto se conserva
    assert "bot_sessions" not in bloque  # sus columnas no se tocan
    assert (
        "cc.identificador = ec.channel_user_id" in bloque
        and "execute $q$" in bloque
        and "cc.end_customer_id = ec.id" in bloque
    )


# --- reclamar_avisos_telegram: borrada con las columnas viejas -------------------------------------------------------


def test_la_migracion_borra_reclamar_avisos_telegram_y_ya_no_existe_ni_se_llama():
    sql = _migracion_sin_comentarios()
    assert "drop function if exists public.reclamar_avisos_telegram(integer, integer, integer);" in sql
    assert "public.reclamar_avisos_telegram" not in _funciones_vigentes()
    llamadores = []
    carpetas = ("apps", "platform", "scripts", "tests", "supabase/tests", "docs", "ARCHITECTURE.md", "AGENTS.md")
    for ruta in archivos_versionados(RAIZ, (".py", ".sql", ".md"), carpetas):
        rel = ruta.relative_to(RAIZ).as_posix()
        if (
            "node_modules" in rel
            or "rls-policy-templates" in rel
            or rel
            in {
                "tests/test_end_customers_sin_canal_viejo.py",
                "tests/test_migracion_outbox_multicanal.py",  # leen migraciones históricas
                "tests/test_migracion_scheduler_job_recorte.py",
                "supabase/tests/turnos_83_borrar_canal_viejo.sql",
                "tests/integracion/test_borrar_canal_viejo_migracion.py",  # la recrea a propósito
                "docs/deploy.md",  # avisa que la migración la borra
            }
        ):
            continue
        if "reclamar_avisos_telegram" in ruta.read_text(encoding="utf-8", errors="ignore"):
            llamadores.append(rel)
    assert llamadores == []
