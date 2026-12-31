"""Las cabeceras que manda cada frontend tienen que estar en el `allow_headers` del CORS de su backend.

Si una falta, el navegador hace el preflight, recibe un 400 y nunca manda el pedido real. Los tests de cada backend no
lo ven: mandan la cabecera sin pasar por un preflight.

El extractor lee el código de `src/` (sin tests, dobles de prueba ni el contrato generado). Cada aparición de la
palabra `headers` o `cabeceras` tiene que ser una de estas formas, y cualquier otra hace fallar el test:
- `headers: E` o `cabeceras: E`, donde `E` es `undefined`, un objeto literal, `(E)` o `prueba ? E : E` (con cualquier
  nivel de anidado). Cada miembro del objeto es `clave: valor` (clave con o sin comillas) o `...(E)`; el valor de una
  clave no se lee, solo su nombre. Un spread de un identificador, una clave abreviada o calculada, y una rama que no
  sea `undefined` ni un objeto literal (`extra ?? {}`, `Object.assign(...)`, una llamada) hacen fallar;
- `headers.set("X", ...)`, `headers.append("X", ...)` y `headers["X"] = ...` con el nombre literal;
- lecturas `headers.get(...)` y `headers.has(...)`, y el tipo `cabeceras?: ...`, que no arman nada.
También falla `new Headers(...)`.

Excepción declarada (`TOLERADOS`): en `apps/web-frontend/src/api/cliente.ts` y en
`apps/dashboard-frontend/src/api/cliente.ts`, `cabeceras` es el parámetro que reciben todos los llamadores, y cada
llamador se lee en su propio archivo con `cabeceras: { ... }`. Cada archivo admite solo las formas que se le declaran,
que son las que existen hoy:
- web: la desestructuración del parámetro (`{ ..., cabeceras, ... }: Tipo`), la comparación `cabeceras === undefined`
  y el spread `...cabeceras`;
- dashboard: lo mismo, más el parámetro tipado (`cabeceras: Readonly<Record<string, string>> = {}`), `cabeceras` como
  último argumento de una llamada y `cond ? cabeceras : {...}`.

Lo que no ve: cabeceras armadas con un nombre que no sea `headers` ni `cabeceras`, o fuera de `src/` (por ejemplo, el
valor de una clave que sea a su vez un objeto de cabeceras con otro nombre), y el contenido de los valores
(`"X": valor` cuenta como la cabecera `X` sin mirar `valor`).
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
CLAVE = re.compile(r"(?:([\"'])([^\"']+)\1|([A-Za-z_$][\w$]*))\s*:")
# Usos de `cabeceras` que el extractor deja pasar sin leer, por archivo (ver el docstring del módulo).
# Cada excepción es `nombre:forma`; las formas están descritas en el docstring del módulo.
FORMAS_DE_LA_WEB = frozenset({"cabeceras:desestructuracion", "cabeceras:comparacion", "cabeceras:spread"})
FORMAS_DEL_DASHBOARD = FORMAS_DE_LA_WEB | {"cabeceras:tipo", "cabeceras:argumento", "cabeceras:rama"}
TOLERADOS = {
    "apps/web-frontend/src/api/cliente.ts": FORMAS_DE_LA_WEB,
    "apps/dashboard-frontend/src/api/cliente.ts": FORMAS_DEL_DASHBOARD,
}
TIPO_DEL_PARAMETRO = re.compile(r"\s*\??:\s*Readonly<Record<string,\s*string>>(?:\s*=\s*\{\})?")
CIERRES = {"(": ")", "[": "]", "{": "}"}


class FormaDesconocida(AssertionError):
    pass


def sin_comentarios(codigo: str) -> str:
    codigo = re.sub(r"/\*.*?\*/", "", codigo, flags=re.S)
    return re.sub(r"(^|\s)//[^\n]*", r"\1", codigo)


def recorrer(texto: str):
    """(posición, carácter, profundidad) de cada carácter fuera de comillas; la profundidad es la de antes de él."""
    profundidad, comilla, i = 0, "", 0
    while i < len(texto):
        c = texto[i]
        if comilla:
            if c == "\\":
                i += 1
            elif c == comilla:
                comilla = ""
        elif c in "\"'`":
            comilla = c
        else:
            if c in ")]}":
                profundidad -= 1
            yield i, c, profundidad
            if c in "([{":
                profundidad += 1
        i += 1


def expresion_desde(codigo: str, inicio: int) -> str:
    """Texto de la expresión que empieza en `inicio`, hasta la coma o el cierre del nivel en que está."""
    for i, c, profundidad in recorrer(codigo[inicio:]):
        if profundidad < 0 or (c == "," and profundidad == 0):
            return codigo[inicio : inicio + i].strip()
    return codigo[inicio:].strip()


def separar_en_nivel_cero(texto: str, separador: str) -> list[str]:
    partes, desde = [], 0
    for i, c, profundidad in recorrer(texto):
        if c == separador and profundidad == 0:
            partes.append(texto[desde:i])
            desde = i + 1
    return [*partes, texto[desde:]]


def envuelto_en(texto: str, abre: str, cierra: str) -> bool:
    """`texto` es un solo bloque `abre ... cierra` (el que abre en el primer carácter cierra en el último)."""
    if not (texto.startswith(abre) and texto.endswith(cierra)):
        return False
    return all(profundidad > 0 for i, _, profundidad in recorrer(texto[:-1]) if i > 0) or len(texto) == 2


def ramas_de_condicional(texto: str) -> tuple[str, str] | None:
    """`(rama_si, rama_no)` si `texto` es `prueba ? a : b` en el nivel cero; `None` si no es un condicional."""
    pendientes, inicio = 0, None
    for i, c, profundidad in recorrer(texto):
        if profundidad != 0:
            continue
        if c == "?" and texto[i + 1 : i + 2] not in {"?", "."} and texto[i - 1 : i] != "?":
            if pendientes == 0:
                inicio = i
            pendientes += 1
        elif c == ":" and pendientes:
            pendientes -= 1
            if pendientes == 0 and inicio is not None:
                return texto[inicio + 1 : i], texto[i + 1 :]
    return None


def nombres_de_expresion(valor: str, origen: str, tolerados: frozenset[str]) -> set[str]:
    """Nombres de cabecera de `E` (ver el docstring del módulo); falla si alguna rama no es `undefined` ni un objeto."""
    valor = re.sub(r"`[^`]*`", '""', valor.strip())  # el `${x}` de una plantilla no es una clave
    if (ramas := ramas_de_condicional(valor)) is not None:
        return nombres_de_expresion(ramas[0], origen, tolerados) | nombres_de_expresion(ramas[1], origen, tolerados)
    if valor == "undefined" or f"{valor}:rama" in tolerados:
        return set()
    if envuelto_en(valor, "(", ")"):
        return nombres_de_expresion(valor[1:-1], origen, tolerados)
    if not envuelto_en(valor, "{", "}"):
        raise FormaDesconocida(f"{origen}: `{valor}` no es `undefined`, un objeto literal ni un condicional de esos")
    nombres: set[str] = set()
    for miembro in (m.strip() for m in separar_en_nivel_cero(valor[1:-1], ",")):
        if not miembro:
            continue
        if miembro.startswith("..."):
            operando = miembro[3:].strip()
            if f"{operando}:spread" in tolerados:
                continue
            if not (envuelto_en(operando, "(", ")") or envuelto_en(operando, "{", "}")):
                raise FormaDesconocida(f"{origen}: `{miembro}` expande algo que no es un objeto literal")
            nombres |= nombres_de_expresion(operando, origen, tolerados)
        elif clave := CLAVE.match(miembro):
            nombres.add((clave.group(2) or clave.group(3)).lower())
        else:
            raise FormaDesconocida(f"{origen}: el miembro `{miembro}` no es `clave: valor` ni `...(objeto)`")
    return nombres


def uso_tolerado(codigo: str, uso: re.Match[str], tolerados: frozenset[str]) -> bool:
    """Las únicas apariciones que hoy existen del nombre tolerado (ver `TOLERADOS`)."""
    nombre = uso.group(1)
    antes, despues = codigo[: uso.start()], codigo[uso.end() :]

    def permitido(forma: str) -> bool:
        return f"{nombre}:{forma}" in tolerados

    if permitido("spread") and re.search(r"\.\.\.\s*$", antes):  # `...cabeceras`
        return True
    if permitido("comparacion") and re.match(r"\s*(?:===|!==)\s*undefined\b", despues):
        return True
    if permitido("argumento") and re.search(r"[(,]\s*$", antes) and re.match(r"\s*\)", despues):
        return True  # `enviar(..., cabeceras)`
    if permitido("rama") and re.search(r"\?\s*$", antes) and re.match(r"\s*:", despues):
        return True  # `cond ? cabeceras : {...}`
    if permitido("desestructuracion") and re.search(r"[{,]\s*$", antes) and re.match(r"\s*[,}]", despues):
        apertura = antes.rindex("{")  # `{ ..., cabeceras, ... }: Tipo`
        for i, c, profundidad in recorrer(codigo[apertura:]):
            if c == "}" and profundidad == 0:
                return re.match(r"\s*:\s*[A-Z]", codigo[apertura + i + 1 :]) is not None
    return False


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
        if f"{uso.group(1)}:tipo" in tolerados and TIPO_DEL_PARAMETRO.match(resto):  # `cabeceras: Readonly<...> = {}`
            continue
        if (llamada := LLAMADA.match(resto)) or (llamada := ASIGNACION_CORCHETES.match(resto)):
            nombres.add(llamada.group(2).lower())
        elif re.match(r"\s*:", resto):
            valor = expresion_desde(codigo, uso.end() + resto.index(":") + 1)
            nombres |= nombres_de_expresion(valor, f"{origen}: {uso.group(1)}", tolerados)
        elif not uso_tolerado(codigo, uso, tolerados):
            raise FormaDesconocida(f"{origen}: uso de `{uso.group(1)}` que el extractor no lee: `{resto[:30].strip()}`")
    return nombres


def archivos_de(frontend: str) -> list[Path]:
    return [
        ruta
        for ruta in sorted((RAIZ / "apps" / frontend / "src").rglob("*.ts*"))
        if ruta.suffix in {".ts", ".tsx"}
        and not ({"generado", "test"} & set(ruta.relative_to(RAIZ).parts))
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
        "headers: { ...(token ? extra : {}) }",
        "headers: { ...(extra) }",
        "headers: { ...(token ? { ...extra } : {}) }",
        "headers: extra ?? {}",
        'headers: cond ? extra : { "X-Ok": "1" }',
        "headers: Object.assign({}, extra)",
        'headers: cond && { "X-Ok": "1" }',
        'headers: { "X-Ok": "1" } || extra',
        "headers: [extra]",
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
    assert cabeceras_de(cliente, tolerados=FORMAS_DE_LA_WEB) == {"x-a"}
    with pytest.raises(FormaDesconocida):
        cabeceras_de(cliente)
    with pytest.raises(FormaDesconocida):
        cabeceras_de("fetch(u, { headers })", tolerados=FORMAS_DE_LA_WEB)
    with pytest.raises(FormaDesconocida):
        cabeceras_de("headers: { ...extra }", tolerados=FORMAS_DE_LA_WEB)
    with pytest.raises(FormaDesconocida):
        cabeceras_de("headers: { ...extra, ...cabeceras }", tolerados=FORMAS_DE_LA_WEB)


CLIENTE_DE_LA_WEB = (
    "async function solicitar(ruta: string, { metodo = 'GET', cuerpo, cabeceras, consulta }: Opciones) {\n"
    "  const r = await fetch(url, {\n"
    "    headers: cuerpo === undefined && cabeceras === undefined ? undefined"
    ' : { ...(cuerpo === undefined ? {} : { "Content-Type": "application/json" }), ...cabeceras },\n'
    "  });\n"
    "}\n"
    "interface Opciones { cabeceras?: Readonly<Record<string, string>>; }\n"
)


def test_la_excepcion_de_cliente_ts_cubre_solo_las_formas_que_existen_hoy():
    tolerados = FORMAS_DE_LA_WEB
    assert cabeceras_de(CLIENTE_DE_LA_WEB, tolerados=tolerados) == {"content-type"}
    for agregado in (
        'cabeceras = { ...cabeceras, "X-Nueva": "1" };',
        'const otras = { ...cabeceras, "X-Nueva": "1" }; fetch(u, { cabeceras });',
        "solicitar(ruta, { metodo, cabeceras });",
        "usar(cabeceras);",
        "const h = cond ? cabeceras : otra;",
    ):
        with pytest.raises(FormaDesconocida):
            cabeceras_de(CLIENTE_DE_LA_WEB + agregado, tolerados=tolerados)


CLIENTE_DEL_DASHBOARD = (
    "async function enviar(ruta: string, cuerpo: unknown, cabeceras: Readonly<Record<string, string>> = {}) {\n"
    "  return fetch(url, {\n"
    '    headers: cuerpo === undefined ? cabeceras : { ...cabeceras, "Content-Type": "application/json" },\n'
    "  });\n"
    "}\n"
    "async function ejecutar(ruta: string, cuerpo: unknown, cabeceras?: Readonly<Record<string, string>>) {\n"
    "  return await enviar(ruta, cuerpo, cabeceras);\n"
    "}\n"
    "export async function solicitar(ruta: string, { cuerpo, cabeceras }: Opciones = {}) {\n"
    "  return await ejecutar(ruta, cuerpo, cabeceras);\n"
    "}\n"
)


def test_la_excepcion_del_cliente_del_dashboard_cubre_solo_las_formas_que_existen_hoy():
    tolerados = FORMAS_DEL_DASHBOARD
    assert cabeceras_de(CLIENTE_DEL_DASHBOARD, tolerados=tolerados) == {"content-type"}
    for agregado in (
        'cabeceras = { ...cabeceras, "X-Nueva": "1" };',
        "fetch(u, { cabeceras });",
        'fetch(u, { headers: cond ? extra : { "X-Ok": "1" } });',
        "const h = cabeceras;",
    ):
        with pytest.raises(FormaDesconocida):
            cabeceras_de(CLIENTE_DEL_DASHBOARD + agregado, tolerados=tolerados)


def test_cada_archivo_solo_tiene_las_formas_que_se_le_declararon():
    with pytest.raises(FormaDesconocida):
        cabeceras_de(CLIENTE_DEL_DASHBOARD, tolerados=FORMAS_DE_LA_WEB)
