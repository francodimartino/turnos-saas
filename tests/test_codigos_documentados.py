"""Los códigos de error y los eventos que citan los documentos existen en el código.

Un documento que nombra `409 `cambio_concurrente`` o un evento que ya no se emite engaña a quien integra el servicio.
El chequeo es de existencia, no de significado: cada código HTTP y cada evento de seguridad citado tiene que aparecer
como texto literal en el código de producción (Python, SQL o TypeScript fuera de los tests).
"""

import re
from functools import lru_cache
from pathlib import Path

from git_aislado import run_git
from turnos_observabilidad import TipoEvento

RAIZ = Path(__file__).resolve().parent.parent

# Un código de error se cita como estado HTTP y código, de dos formas: 502 `sesiones_no_cerradas` (el código solo entre
# comillas invertidas) o `502 sesiones_no_cerradas` (todo dentro). Después puede seguir una lista: 409 `a` / `b`.
CODIGO_CITADO = re.compile(
    r"(?:\b[45]\d\d\s+`|`[45]\d\d\s+)([a-z][a-z0-9_]*)`((?:\s*(?:/|,|o|y)\s*`[a-z][a-z0-9_]*`)*)"
)
# Las tablas de errores: "| 422 | `parametros_invalidos`, `otro` | cuándo |".
CODIGO_EN_TABLA = re.compile(r"^\|\s*[45]\d\d\s*\|\s*((?:`[a-z][a-z0-9_]*`(?:\s*[,/]\s*)?)+)\s*\|", re.M)
# Una enumeración de eventos de seguridad: lo que va entre paréntesis después de `TipoEvento`:.
EVENTOS_DEL_CATALOGO = re.compile(r"`TipoEvento`:\s*([^)]*)\)")
TOKEN = re.compile(r"`([a-z][a-z0-9_]*)`")
# Las listas de eventos que emite cada servicio (README: "Emite: `a`, `b` y `c` ...") y las acciones que quedan en el
# `audit_log`, que se reconocen por su prefijo.
EMITE = re.compile(r"Emite:(.*?)(?:\.\s|\n\n)", re.S)
ACCION_DE_AUDITORIA = re.compile(r"`((?:owner_totp_|auth_)[a-z0-9_]*|tenant_slug_change|tenant_purge_step|reaplicado)`")

# Citas que no son un literal del código: el estado y el motivo los ponen el proxy o la plataforma, no el servicio.
SIN_LITERAL_EN_EL_CODIGO: frozenset[str] = frozenset()


def _versionados() -> list[str]:
    salida = run_git("-C", str(RAIZ), "ls-files", "-z", text=False).stdout.decode("utf-8")
    return sorted(ruta for ruta in salida.split("\x00") if ruta)


def _es_documento(ruta: str) -> bool:
    if not ruta.endswith(".md") or "node_modules" in ruta:
        return False
    return ruta in ("README.md", "AGENTS.md", "ARCHITECTURE.md") or ruta.startswith(("docs/", "apps/", "platform/"))


def _es_codigo_de_produccion(ruta: str) -> bool:
    partes = ruta.split("/")
    nombre = partes[-1]
    if "node_modules" in partes or "tests" in partes or "test" in partes:
        return False
    if nombre.startswith(("test_", "conftest")) or ".test." in nombre or nombre.endswith(".d.ts"):
        return False
    return nombre.endswith((".py", ".sql", ".ts", ".tsx"))


@lru_cache(maxsize=1)
def _texto_del_codigo() -> str:
    trozos = []
    for ruta in _versionados():
        if _es_codigo_de_produccion(ruta) and (RAIZ / ruta).is_file():
            trozos.append((RAIZ / ruta).read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(trozos)


def _existe_como_literal(nombre: str) -> bool:
    patron = rf"""["'`]{re.escape(nombre)}["'`]"""
    return re.search(patron, _texto_del_codigo()) is not None


def _documentos() -> list[str]:
    return [ruta for ruta in _versionados() if _es_documento(ruta)]


def _codigos_citados() -> dict[str, list[str]]:
    citados: dict[str, list[str]] = {}
    for ruta in _documentos():
        texto = (RAIZ / ruta).read_text(encoding="utf-8")
        for codigo, resto in CODIGO_CITADO.findall(texto):
            for nombre in [codigo, *TOKEN.findall(resto)]:
                citados.setdefault(nombre, []).append(ruta)
        for celda in CODIGO_EN_TABLA.findall(texto):
            for nombre in TOKEN.findall(celda):
                citados.setdefault(nombre, []).append(ruta)
    return citados


def _eventos_citados() -> dict[str, list[str]]:
    citados: dict[str, list[str]] = {}
    for ruta in _documentos():
        texto = (RAIZ / ruta).read_text(encoding="utf-8")
        for enumeracion in EVENTOS_DEL_CATALOGO.findall(texto):
            for evento in TOKEN.findall(enumeracion):
                citados.setdefault(evento, []).append(ruta)
    return citados


def _eventos_emitidos_por_los_servicios() -> dict[str, list[str]]:
    """Los eventos de las listas "Emite:" de los README y de la tabla de eventos del web-backend."""
    citados: dict[str, list[str]] = {}
    for ruta in _documentos():
        texto = (RAIZ / ruta).read_text(encoding="utf-8").replace("\r\n", "\n")
        tokens = [t for lista in EMITE.findall(texto) for t in TOKEN.findall(lista)]
        if "| Evento | Cuándo |" in texto:
            tabla = texto[texto.index("| Evento | Cuándo |") :].split("\n\n")[0]
            for fila in tabla.splitlines()[2:]:
                primera = fila.split("|")[1] if fila.count("|") >= 2 else ""
                tokens += TOKEN.findall(primera.split("(")[0])
        for token in tokens:
            citados.setdefault(token, []).append(ruta)
    return citados


def _acciones_de_auditoria_citadas() -> dict[str, list[str]]:
    citadas: dict[str, list[str]] = {}
    for ruta in _documentos():
        for accion in ACCION_DE_AUDITORIA.findall((RAIZ / ruta).read_text(encoding="utf-8")):
            citadas.setdefault(accion, []).append(ruta)
    return citadas


def test_el_chequeo_encuentra_codigos_y_documentos():
    citados = _codigos_citados()
    assert "sesiones_no_cerradas_tras_borrar" in citados
    assert "parametros_invalidos" in citados
    assert "ARCHITECTURE.md" in {ruta for rutas in citados.values() for ruta in rutas}


def test_cada_codigo_de_error_citado_existe_en_el_codigo():
    inexistentes = {
        codigo: sorted(set(rutas))
        for codigo, rutas in _codigos_citados().items()
        if codigo not in SIN_LITERAL_EN_EL_CODIGO and not _existe_como_literal(codigo)
    }
    assert not inexistentes, inexistentes


def test_cada_evento_del_catalogo_citado_existe():
    catalogo = {tipo.value for tipo in TipoEvento}
    citados = _eventos_citados()
    assert citados, "ARCHITECTURE.md enumera el catálogo con `TipoEvento`:"
    inexistentes = {evento: sorted(set(rutas)) for evento, rutas in citados.items() if evento not in catalogo}
    assert not inexistentes, inexistentes


def test_cada_evento_del_catalogo_esta_documentado():
    texto = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    faltan = sorted(tipo.value for tipo in TipoEvento if f"`{tipo.value}`" not in texto)
    assert not faltan, faltan


def test_el_detector_de_codigos_no_acepta_uno_inventado():
    assert not _existe_como_literal("codigo_que_nadie_define_jamas")
    assert _existe_como_literal("sesiones_no_cerradas")


def test_los_patrones_reconocen_las_citas_de_los_documentos():
    assert [c for c, _ in CODIGO_CITADO.findall("falla con 502 `sesiones_no_cerradas` o 409 `x_y`; 12 `no`")] == [
        "sesiones_no_cerradas",
        "x_y",
    ]
    assert [c for c, _ in CODIGO_CITADO.findall("- `502 sesiones_no_cerradas`: falló")] == ["sesiones_no_cerradas"]
    assert TOKEN.findall(EVENTOS_DEL_CATALOGO.findall("(`TipoEvento`: `login_ok`, `baja_staff`). Más")[0]) == [
        "login_ok",
        "baja_staff",
    ]


def test_los_eventos_que_emite_cada_servicio_existen():
    catalogo = {tipo.value for tipo in TipoEvento}
    citados = _eventos_emitidos_por_los_servicios()
    assert {"login_ok", "acceso_admin_negocio", "fallo_integracion"} <= set(citados)
    inexistentes = {
        e: sorted(set(rutas)) for e, rutas in citados.items() if e not in catalogo and not _existe_como_literal(e)
    }
    assert not inexistentes, inexistentes


def test_las_acciones_de_auditoria_citadas_existen_en_el_codigo():
    citadas = _acciones_de_auditoria_citadas()
    assert {"owner_totp_reset", "owner_totp_reset_failed", "reaplicado"} <= set(citadas)
    inexistentes = {a: sorted(set(rutas)) for a, rutas in citadas.items() if not _existe_como_literal(a)}
    assert not inexistentes, inexistentes


def test_un_codigo_renombrado_en_los_documentos_se_detecta(tmp_path):
    """Las dos formas de cita, y una lista, con un código que no existe: el chequeo lo marca; con uno real, no."""
    texto = "- `502 codigo_que_nadie_define_jamas`: x\n- 409 `sesiones_no_cerradas` / `otro_inventado_jamas`: y\n"
    nombres = [c for c, resto in CODIGO_CITADO.findall(texto)] + [
        t for _, resto in CODIGO_CITADO.findall(texto) for t in TOKEN.findall(resto)
    ]
    assert nombres == ["codigo_que_nadie_define_jamas", "sesiones_no_cerradas", "otro_inventado_jamas"]
    assert [n for n in nombres if not _existe_como_literal(n)] == [
        "codigo_que_nadie_define_jamas",
        "otro_inventado_jamas",
    ]


def test_un_evento_inventado_en_una_lista_emite_se_detecta():
    lista = EMITE.findall("obligatoria). Emite: `login_ok`, `evento_inventado` y `fallo_integracion`. Las respuestas")
    assert TOKEN.findall(lista[0]) == ["login_ok", "evento_inventado", "fallo_integracion"]
    assert not _existe_como_literal("evento_inventado")


def test_el_aviso_del_bot_no_se_dice_repetido_por_telegram_con_email_verificado():
    """Con origen `bot` y un email verificado, `outbox_destinatarios` excluye el Telegram: la arquitectura no puede
    decir que ese aviso llega dos veces; la repetición queda para la ficha sin email verificado."""
    texto = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "ese mensaje puede llegar dos veces" not in texto
    assert "Solo puede llegar dos veces por Telegram un aviso de origen `bot` a una ficha sin email verificado" in texto
    migracion = (RAIZ / "supabase/migrations/20260103004930_origen_del_aviso.sql").read_text(encoding="utf-8")
    assert "o.origen = 'bot' and cc.canal = 'telegram'" in migracion


def test_las_tablas_de_errores_se_leen_y_un_codigo_inventado_se_detecta():
    tabla = (
        "| 422 | `parametros_invalidos` | x |\n"
        "| 409 | `horario_ocupado`, `codigo_de_tabla_inventado` | y |\n"
        "| 200 | `ok_no_error` | z |\n"
    )
    nombres = [n for celda in CODIGO_EN_TABLA.findall(tabla) for n in TOKEN.findall(celda)]
    assert nombres == ["parametros_invalidos", "horario_ocupado", "codigo_de_tabla_inventado"]
    assert [n for n in nombres if not _existe_como_literal(n)] == ["codigo_de_tabla_inventado"]
    assert "parametros_invalidos" in _codigos_citados()
    assert "apps/web-backend/README.md" in _codigos_citados()["parametros_invalidos"]


# Qué servicio es cada carpeta, con las palabras con que lo nombran ARCHITECTURE.md y el docstring de `avisos.py`.
SERVICIOS_QUE_ENCOLAN = {
    "apps/bot/": "bot",
    "apps/dashboard-backend/": "dashboard",
    "apps/web-backend/": "web de reservas",
}


def _servicios_que_llaman(funcion: str) -> set[str]:
    """Los servicios cuyo código de producción hace `await funcion(...)` (se deriva del código, no de una lista)."""
    patron = re.compile(rf"await\s+{funcion}\(")
    servicios = set()
    for ruta in _versionados():
        if not (_es_codigo_de_produccion(ruta) and ruta.endswith(".py")):
            continue
        for carpeta, nombre in SERVICIOS_QUE_ENCOLAN.items():
            if ruta.startswith(carpeta) and patron.search((RAIZ / ruta).read_text(encoding="utf-8")):
                servicios.add(nombre)
    return servicios


# Dónde empieza lo que ARCHITECTURE.md dice de cada función (el final es el siguiente punto o el comienzo de otra).
INICIO_EN_ARQUITECTURA = {
    "encolar_aviso_segun_canales": "el bot, el dashboard y la web de reservas (`reservas.py`",
    "encolar_avisos_liberados": "el aviso de vencimiento de los pendientes liberados",
    "encolar_aviso_negocio": "`encolar_aviso_negocio(conn, *, plantilla",
}


def _vineta_del_docstring(docstring: str, funcion: str) -> str:
    """La viñeta de `funcion` en el docstring de `avisos.py`: de "- `funcion(" hasta la viñeta siguiente."""
    inicio = docstring.index(f"- `{funcion}(")
    fin = docstring.find("\n- `", inicio + 1)
    return docstring[inicio : fin if fin != -1 else len(docstring)]


def _frase_de_arquitectura(texto: str, funcion: str) -> str:
    """Lo que ARCHITECTURE.md dice de `funcion`: desde su anclaje hasta el punto o hasta donde empieza otra función."""
    inicio = texto.index(INICIO_EN_ARQUITECTURA[funcion])
    fin = texto.index(". ", inicio)
    for otra, ancla in INICIO_EN_ARQUITECTURA.items():
        posicion = texto.find(ancla, inicio + 1)
        if otra != funcion and posicion != -1:
            fin = min(fin, posicion)
    return texto[inicio:fin]


def _servicios_sin_nombrar(texto: str, servicios: set[str]) -> set[str]:
    return {servicio for servicio in servicios if servicio not in texto.lower()}


def test_la_documentacion_nombra_a_todos_los_que_encolan_avisos():
    """Cada función de `avisos.py` tiene, en su viñeta del docstring y en su frase de ARCHITECTURE.md, a todos los
    servicios que la llaman (se deriva del código)."""
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    inicio = arquitectura.index("Quién llama hoy a las funciones de `turnos_dominio.avisos`")
    parrafo = arquitectura[inicio : inicio + 4000]
    docstring = (RAIZ / "apps/shared/turnos_dominio/avisos.py").read_text(encoding="utf-8")
    docstring = docstring[: docstring.index('"""', 3)]
    for funcion in INICIO_EN_ARQUITECTURA:
        llamadores = _servicios_que_llaman(funcion)
        assert {"bot", "web de reservas"} <= llamadores, (funcion, llamadores)
        assert not _servicios_sin_nombrar(_vineta_del_docstring(docstring, funcion), llamadores), (funcion, "avisos.py")
        assert not _servicios_sin_nombrar(_frase_de_arquitectura(parrafo, funcion), llamadores), (
            funcion,
            "ARCHITECTURE.md",
        )


def test_una_viñeta_vieja_que_omite_a_la_web_se_detecta():
    vieja = (
        "- `encolar_aviso_negocio(conn, *, plantilla, booking_id, inicio)`: un aviso al negocio. La llama el bot al\n"
        "  cancelar o mover un turno; el servicio enviador envía esas filas.\n"
        "- `encolar_sincronizacion_calendario(conn, *, booking_id)`: la sincronización de la web de reservas."
    )
    vineta = _vineta_del_docstring(vieja, "encolar_aviso_negocio")
    assert "sincronizacion" not in vineta
    assert _servicios_sin_nombrar(vineta, {"bot", "web de reservas"}) == {"web de reservas"}
