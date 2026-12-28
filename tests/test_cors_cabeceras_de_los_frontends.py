"""Las cabeceras que manda cada frontend tienen que estar en el `allow_headers` del CORS de su backend.

Si una falta, el navegador hace el preflight, recibe un 400 y nunca manda el pedido real. Los tests de cada backend no
lo ven: mandan la cabecera sin pasar por un preflight.

El extractor lee el código de `src/` (sin tests, dobles de prueba ni el contrato generado) y entiende estas formas:
- `headers: <expresión>` y `cabeceras: <expresión>`, con ternarios y objetos anidados; la expresión tiene que ser
  `undefined` o llevar un objeto literal con claves fijas (con o sin comillas);
- `headers.set("X", ...)`, `headers.append("X", ...)` y `headers["X"] = ...`;
- lecturas (`headers.get(...)`, `headers.has(...)`) y el tipo `cabeceras?: ...`, que no arman nada.

Falla (en vez de pasar sin mirar) ante `new Headers(...)`, claves calculadas o abreviadas dentro del objeto, un
spread de un identificador (`{ ...extra }`) y cualquier otro uso de las palabras `headers` o `cabeceras`
(propiedad abreviada `{ headers }`, argumento, comparación...). La única excepción declarada son los usos de
`cabeceras` en
`apps/web-frontend/src/api/cliente.ts` (`TOLERADOS`): ahí es el parámetro que reciben todos los llamadores, y cada
llamador se lee en su propio archivo con `cabeceras: { ... }`.

Lo que no ve: cabeceras armadas con un nombre distinto de `headers` y `cabeceras`, o fuera de `src/`.
"""

import ast
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
APPS = (
    ("web-frontend", "web-backend/web_backend/app.py"),
    ("dashboard-frontend", "dashboard-backend/dashboard_backend/app.py"),
    ("admin-frontend", "admin-backend/admin_backend/app.py"),
)
# Lo que el navegador agrega solo y el CORS siempre admite: no hace falta listarlo.
SEGURAS = {"accept", "accept-language", "content-language"}

USO = re.compile(r"\b(headers|cabeceras)\b")
LECTURA = re.compile(r"\s*\??\.\s*(?:get|has)\s*\(")
LLAMADA = re.compile(r"\s*\.\s*(?:set|append)\s*\(\s*([\"'])([^\"']+)\1")
ASIGNACION_CORCHETES = re.compile(r"\s*\[\s*([\"'])([^\"']+)\1\s*\]\s*=(?!=)")
CLAVE_DE_OBJETO = re.compile(r"[{,]\s*(?:([\"'])([^\"']+)\1|([A-Za-z_$][\w$]*))\s*:")
CLAVE_SIN_VALOR = re.compile(r"[{,]\s*[A-Za-z_$][\w$]*\s*[,}]")
CLAVE_CALCULADA = re.compile(r"[{,]\s*\[")
SPREAD_DE_IDENTIFICADOR = re.compile(r"\.\.\.\s*([A-Za-z_$][\w$]*)")
# Usos de `cabeceras` que el extractor deja pasar sin leer, por archivo (ver el docstring del módulo).
TOLERADOS = {"apps/web-frontend/src/api/cliente.ts": frozenset({"cabeceras"})}
CIERRES = {"(": ")", "[": "]", "{": "}"}


class FormaDesconocida(AssertionError):
    pass


def sin_comentarios(codigo: str) -> str:
    codigo = re.sub(r"/\*.*?\*/", "", codigo, flags=re.S)
    return re.sub(r"(^|\s)//[^\n]*", r"\1", codigo)


def expresion_desde(codigo: str, inicio: int) -> str:
    """Texto de la expresión que empieza en `inicio`, hasta la coma o el cierre del nivel en que está."""
    profundidad, i, comilla = 0, inicio, ""
    while i < len(codigo):
        c = codigo[i]
        if comilla:
            if c == "\\":
                i += 1
            elif c == comilla:
                comilla = ""
        elif c in "\"'`":
            comilla = c
        elif c in CIERRES:
            profundidad += 1
        elif c in ")]}":
            if profundidad == 0:
                break
            profundidad -= 1
        elif c == "," and profundidad == 0:
            break
        i += 1
    return codigo[inicio:i].strip()


def cabeceras_de(codigo: str, origen: str = "<código>", tolerados: frozenset[str] = frozenset()) -> set[str]:
    """Nombres (en minúscula) de las cabeceras que arma `codigo`; falla si encuentra una forma que no sabe leer."""
    codigo = sin_comentarios(codigo)
    if re.search(r"\bnew\s+Headers\b", codigo):
        raise FormaDesconocida(f"{origen}: usa `new Headers(...)`, que el extractor no lee")
    nombres: set[str] = set()
    for uso in USO.finditer(codigo):
        resto = codigo[uso.end() :]
        if LECTURA.match(resto) or re.match(r"\s*\?\s*:", resto):  # `.get(...)` lee; `cabeceras?:` es un tipo
            continue
        if (llamada := LLAMADA.match(resto)) or (llamada := ASIGNACION_CORCHETES.match(resto)):
            nombres.add(llamada.group(2).lower())
        elif re.match(r"\s*:", resto):
            valor = expresion_desde(codigo, uso.end() + resto.index(":") + 1)
            valor = re.sub(r"`[^`]*`", '""', valor)  # el `${x}` de una plantilla no es una clave
            if valor == "undefined":
                continue
            if any(n not in tolerados for n in SPREAD_DE_IDENTIFICADOR.findall(valor)):
                raise FormaDesconocida(f"{origen}: `{uso.group(1)}: {valor}` expande un identificador sin leerlo")
            if "{" not in valor or CLAVE_CALCULADA.search(valor) or CLAVE_SIN_VALOR.search(valor):
                raise FormaDesconocida(f"{origen}: `{uso.group(1)}: {valor}` no es un objeto literal con claves fijas")
            for _, comillada, sin_comillas in CLAVE_DE_OBJETO.findall(valor):
                nombres.add((comillada or sin_comillas).lower())
        elif uso.group(1) not in tolerados:
            raise FormaDesconocida(f"{origen}: uso de `{uso.group(1)}` que el extractor no lee: `{resto[:30].strip()}`")
    return nombres


def archivos_de(frontend: str) -> list[Path]:
    return [
        ruta
        for ruta in sorted((RAIZ / "apps" / frontend / "src").rglob("*.ts*"))
        if ruta.suffix in {".ts", ".tsx"}
        and not ({"generado", "test"} & set(ruta.parts))
        and not re.search(r"\.(test|spec)\.", ruta.name)
    ]


def cabeceras_que_manda(frontend: str) -> set[str]:
    nombres: set[str] = set()
    for ruta in archivos_de(frontend):
        relativa = ruta.relative_to(RAIZ).as_posix()
        nombres |= cabeceras_de(ruta.read_text(encoding="utf-8"), relativa, TOLERADOS.get(relativa, frozenset()))
    return nombres


def allow_headers_del_cors(app_py: str) -> set[str]:
    arbol = ast.parse((RAIZ / "apps" / app_py).read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.keyword) and nodo.arg == "allow_headers":
            return {str(v).lower() for v in ast.literal_eval(nodo.value)}
    raise AssertionError(f"{app_py} no declara allow_headers")


@pytest.mark.parametrize(("frontend", "_app"), APPS)
def test_el_extractor_ve_el_content_type_del_cliente_de_cada_frontend(frontend, _app):
    # Guarda: si el extractor deja de ver lo que ya se sabe que se manda, la comparación de abajo no prueba nada.
    ruta = RAIZ / "apps" / frontend / "src" / "api" / "cliente.ts"
    relativa = ruta.relative_to(RAIZ).as_posix()
    assert "content-type" in cabeceras_de(
        ruta.read_text(encoding="utf-8"), relativa, TOLERADOS.get(relativa, frozenset())
    )


def test_el_extractor_ve_la_clave_de_idempotencia_de_la_reserva_de_la_web():
    ruta = RAIZ / "apps" / "web-frontend" / "src" / "api" / "reservas.ts"
    assert "idempotency-key" in cabeceras_de(ruta.read_text(encoding="utf-8"), str(ruta))


@pytest.mark.parametrize(("frontend", "app_py"), APPS)
def test_el_cors_admite_todas_las_cabeceras_que_manda_el_frontend(frontend, app_py):
    faltan = cabeceras_que_manda(frontend) - SEGURAS - allow_headers_del_cors(app_py)
    assert not faltan, f"{frontend} manda {sorted(faltan)} y el CORS de {app_py} no las admite: el preflight daría 400"


@pytest.mark.parametrize(
    ("codigo", "esperadas"),
    [
        ('fetch(u, { headers: cond ? undefined : { "X-Nueva": "1" } })', {"x-nueva"}),
        (
            'headers: a === undefined ? undefined : { ...(b ? {} : { "X-Anidada": "1" }), ...(c ? {} : {}) }',
            {"x-anidada"},
        ),
        ('headers: { "Content-Type": `Bearer ${token}`, "X-Despues": "1" }', {"content-type", "x-despues"}),
        ("headers: { Authorization: token }", {"authorization"}),
        ('cabeceras: { "Idempotency-Key": clave }', {"idempotency-key"}),
        ('headers.set("X-Set", valor); headers.append("X-Append", valor)', {"x-set", "x-append"}),
        ('headers["X-Corchetes"] = valor', {"x-corchetes"}),
        ('const r = res.headers.get("Retry-After"); // headers: { "X-Comentada": "1" }', set()),
        ("headers: undefined", set()),
    ],
)
def test_el_extractor_lee_cada_forma_de_armar_cabeceras(codigo, esperadas):
    assert cabeceras_de(codigo) == esperadas


@pytest.mark.parametrize(
    "codigo",
    [
        "headers: opciones.headers",
        "const h = new Headers(base)",
        "headers: { [nombre]: valor }",
        "headers: { Authorization }",
        "headers: construirCabeceras(token)",
        "headers.forEach(f)",
        'const headers = { "X-Nueva": "1" }; fetch(u, { headers })',
        'const cabeceras = { "X-Nueva": "1" }; solicitar(ruta, { metodo: "POST", cabeceras })',
        "fetch(u, { metodo, headers, cuerpo })",
        "headers: { ...extra }",
        "cabeceras: { ...extra, ...otras }",
        'headers: cond ? undefined : { "X-Ok": "1", ...extra }',
        "const h = cabeceras === undefined",
    ],
)
def test_el_extractor_falla_ante_una_forma_que_no_sabe_leer(codigo):
    with pytest.raises(FormaDesconocida):
        cabeceras_de(codigo)


def test_la_excepcion_declarada_solo_cubre_el_nombre_tolerado():
    cliente = (
        "headers: a === undefined && cabeceras === undefined ? undefined"
        ' : { ...(a ? {} : { "X-A": "1" }), ...cabeceras }'
    )
    assert cabeceras_de(cliente, tolerados=frozenset({"cabeceras"})) == {"x-a"}
    with pytest.raises(FormaDesconocida):
        cabeceras_de(cliente)
    with pytest.raises(FormaDesconocida):
        cabeceras_de("fetch(u, { headers })", tolerados=frozenset({"cabeceras"}))
    with pytest.raises(FormaDesconocida):
        cabeceras_de("headers: { ...extra }", tolerados=frozenset({"cabeceras"}))
    with pytest.raises(FormaDesconocida):
        cabeceras_de("headers: { ...extra, ...cabeceras }", tolerados=frozenset({"cabeceras"}))
