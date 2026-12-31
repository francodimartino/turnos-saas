"""Toda acción y entidad que el código escribe en `audit_log` tiene nombre visible en el panel de administración.

Las fuentes son las llamadas a `platform_audit.registrar` (y sus envoltorios) de `apps/` y `platform/`, y las escrituras
SQL de las migraciones. Un valor que este test no pueda resolver también lo hace fallar: así un envoltorio nuevo no
deja códigos sin revisar.
"""

import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NOMBRES_TS = RAIZ / "apps/admin-frontend/src/compartido/nombresAuditoria.ts"

# envoltorio -> posición del argumento con la acción (None: no la recibe o usa una constante propia)
ENVOLTORIOS = {"_auditar": 1, "auditar": 0, "auditar_aparte": 2, "auditar_con_tokens": 1, "_auditar_aparte": 4}
# nombres de parámetro por los que un envoltorio reenvía la acción (su valor se ve en quien lo llama)
PARAMETROS = {"accion", "accion_audit", "auditoria"}


def _fuentes() -> list[Path]:
    return [
        ruta
        for base in ("apps", "platform")
        for ruta in (RAIZ / base).rglob("*.py")
        if not {"tests", "node_modules", ".venv"} & set(ruta.relative_to(RAIZ).parts)
        and not ruta.name.startswith("test_")
    ]


def _constantes(arbol: ast.Module) -> dict[str, str]:
    return {
        destino.id: nodo.value.value
        for nodo in arbol.body
        if isinstance(nodo, ast.Assign) and isinstance(nodo.value, ast.Constant) and isinstance(nodo.value.value, str)
        for destino in nodo.targets
        if isinstance(destino, ast.Name)
    }


def _codigos_del_archivo(
    ruta: Path, arbol: ast.Module, globales: dict[str, str]
) -> tuple[set[str], set[str], list[str]]:
    constantes = {**globales, **_constantes(arbol)}
    usa_auditoria = "from platform_audit import" in ruta.read_text(encoding="utf-8")
    acciones: set[str] = set()
    entidades: set[str] = set()
    sin_resolver: list[str] = []

    def valores(nodo: ast.expr | None) -> set[str] | None:
        if isinstance(nodo, ast.Constant):
            return set() if nodo.value is None else {nodo.value}
        if isinstance(nodo, ast.IfExp):
            a, b = valores(nodo.body), valores(nodo.orelse)
            return None if a is None or b is None else a | b
        if isinstance(nodo, ast.Name) and nodo.id in constantes:
            return {constantes[nodo.id]}
        if isinstance(nodo, ast.Name) and nodo.id in PARAMETROS:
            return set()
        return None

    def sumar(destino: set[str], nodo: ast.expr) -> None:
        encontrados = valores(nodo)
        if encontrados is None:
            sin_resolver.append(f"{ruta.relative_to(RAIZ)}:{nodo.lineno}: {ast.unparse(nodo)}")
        else:
            destino.update(encontrados)

    for nodo in ast.walk(arbol):
        # _TRANSICIONES: acción del panel -> (código de auditoría, ...)
        if isinstance(nodo, ast.Assign) and any(getattr(t, "id", "") == "_TRANSICIONES" for t in nodo.targets):
            for tupla in nodo.value.values:
                sumar(acciones, tupla.elts[0])
        if not isinstance(nodo, ast.Call):
            continue
        nombre = getattr(nodo.func, "id", getattr(nodo.func, "attr", ""))
        claves = {k.arg: k.value for k in nodo.keywords}
        if "accion_audit" in claves:
            sumar(acciones, claves["accion_audit"])
        if nombre == "registrar" and usa_auditoria and len(nodo.args) >= 2:
            sumar(acciones, nodo.args[1])
            entidad = nodo.args[2] if len(nodo.args) > 2 else claves.get("entity")
            if entidad is not None:
                sumar(entidades, entidad)
        posicion = ENVOLTORIOS.get(nombre)
        if posicion is not None and len(nodo.args) > posicion:
            argumento = nodo.args[posicion]
            # el `_auditar` del bot para Calendar recibe el negocio, no la acción
            if not (isinstance(argumento, ast.Name) and argumento.id == "tenant_id"):
                sumar(acciones, argumento)

    return acciones, entidades, sin_resolver


def codigos_de_python() -> tuple[set[str], set[str]]:
    arboles = {ruta: ast.parse(ruta.read_text(encoding="utf-8")) for ruta in _fuentes()}
    globales: dict[str, str] = {}
    for arbol in arboles.values():
        globales.update(_constantes(arbol))
    acciones: set[str] = set()
    entidades: set[str] = set()
    sin_resolver: list[str] = []
    for ruta, arbol in arboles.items():
        propias, de_entidad, dudosas = _codigos_del_archivo(ruta, arbol, globales)
        acciones |= propias
        entidades |= de_entidad
        sin_resolver += dudosas

    assert not sin_resolver, "acciones o entidades de auditoría que este test no sabe leer:\n" + "\n".join(sin_resolver)
    return acciones, entidades


def _argumentos(texto: str, desde: int) -> list[str]:
    """Argumentos de primer nivel de la llamada SQL cuyo paréntesis abre en `desde - 1`."""
    argumentos, actual, nivel, comillas = [], "", 0, False
    for c in texto[desde:]:
        if c == "'":
            comillas = not comillas
        elif not comillas and c == "(":
            nivel += 1
        elif not comillas and c == ")":
            if nivel == 0:
                break
            nivel -= 1
        elif not comillas and c == "," and nivel == 0:
            argumentos.append(actual.strip())
            actual = ""
            continue
        actual += c
    return [*argumentos, actual.strip()]


def codigos_de_sql() -> tuple[set[str], set[str]]:
    acciones: set[str] = set()
    entidades: set[str] = set()
    for ruta in sorted((RAIZ / "supabase/migrations").glob("*.sql")):
        texto = re.sub(r"--[^\n]*", "", ruta.read_text(encoding="utf-8"))
        llamadas = r"(?:perform|select|return|:=)\s+(?:public\.)?(audit_log_append|write_audit_log)\s*\("
        for m in re.finditer(llamadas, texto):
            args = _argumentos(texto, m.end())
            i = 3 if m.group(1) == "audit_log_append" else 0
            accion, entidad = args[i], args[i + 1]
            if accion.startswith("'"):
                acciones.add(accion.strip("'"))
            else:
                assert accion == "p_action", f"{ruta.name}: acción de auditoría no literal: {accion}"
            # `v_recurso` (borrados reaplicados) solo admite `end_customers` y `tenants`, ya cubiertas
            if entidad.startswith("'"):
                entidades.add(entidad.strip("'"))
        # inserciones directas en bloque: select v.tenant_id, 'system', '<acción>', '<entidad>', ...
        for m in re.finditer(r"select\s+v\.tenant_id,\s*'system',\s*'(\w+)',\s*'(\w+)'", texto):
            acciones.add(m.group(1))
            entidades.add(m.group(2))
    return acciones, entidades


def _nombres_del_panel(mapa: str) -> set[str]:
    texto = NOMBRES_TS.read_text(encoding="utf-8")
    bloque = re.search(rf"export const {mapa}\b.*?= \{{(.*?)\n\}};", texto, re.S)
    assert bloque, mapa
    return set(re.findall(r"^\s+(\w+):", bloque.group(1), re.M))


def _sql_sin_comentarios() -> str:
    rutas = sorted((RAIZ / "supabase/migrations").glob("*.sql"))
    return "\n".join(re.sub(r"--[^\n]*", "", ruta.read_text(encoding="utf-8")) for ruta in rutas)


def test_todo_paso_de_purga_tiene_nombre_visible():
    texto = (RAIZ / "platform/packages/platform_admin/platform_admin/purga.py").read_text(encoding="utf-8")
    declarados = dict(re.findall(r'^(PASO_\w+) = "(\w+)"', texto, re.M))
    escritos = {declarados[n] for n in re.findall(r'"step": (PASO_\w+)', texto)}
    escritos |= set(re.findall(r"'step',\s*'(\w+)'", _sql_sin_comentarios()))
    assert {"calendar_scrub", "delete_logo", "collect_auth_users"} <= escritos
    assert not escritos - _nombres_del_panel("PASOS_PURGA"), sorted(escritos - _nombres_del_panel("PASOS_PURGA"))


def test_toda_clave_del_detalle_que_escribe_el_sql_tiene_nombre_visible():
    texto = _sql_sin_comentarios()
    claves: set[str] = set()
    for m in re.finditer(r"(?:perform|select|return|:=)\s+(?:public\.)?(audit_log_append|write_audit_log)\s*\(", texto):
        metadata = _argumentos(texto, m.end())[6 if m.group(1) == "audit_log_append" else 3]
        for objeto in re.finditer(r"jsonb_build_object\s*\(", metadata):
            claves |= {c.strip("'") for c in _argumentos(metadata, objeto.end())[::2]}
    assert {"step", "count", "fields_anonymized", "integration_type"} <= claves
    assert not claves - _nombres_del_panel("CLAVES"), sorted(claves - _nombres_del_panel("CLAVES"))


def test_toda_accion_de_auditoria_tiene_nombre_visible():
    acciones = codigos_de_python()[0] | codigos_de_sql()[0]
    assert {"tenant_create", "tenant_suspend", "booking_approved", "auth_logged_out", "booking_expired"} <= acciones
    assert not acciones - _nombres_del_panel("ACCIONES"), sorted(acciones - _nombres_del_panel("ACCIONES"))


def test_toda_entidad_de_auditoria_tiene_nombre_visible():
    entidades = codigos_de_python()[1] | codigos_de_sql()[1]
    assert {"tenants", "bookings", "tenant_integrations", "auth"} <= entidades
    assert not entidades - _nombres_del_panel("ENTIDADES"), sorted(entidades - _nombres_del_panel("ENTIDADES"))
