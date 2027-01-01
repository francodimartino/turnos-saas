"""Los documentos versionados describen el sistema tal como es, sin citar herramientas externas al proyecto."""

import ast
import re
from pathlib import Path

from git_aislado import run_git

RAIZ = Path(__file__).resolve().parent.parent

RAIZ_DOCUMENTOS = ["README.md", "AGENTS.md", "ARCHITECTURE.md"]


def _documentos() -> list[str]:
    """Raíz más todos los .md de docs/ (también subcarpetas): un documento nuevo queda cubierto sin tocar el test."""
    en_docs = sorted(p.relative_to(RAIZ).as_posix() for p in (RAIZ / "docs").rglob("*.md"))
    return RAIZ_DOCUMENTOS + en_docs


DOCUMENTOS = _documentos()

# "auditoría" a secas es una funcionalidad del producto (audit_log); lo prohibido es citar una auditoría externa.
PROHIBIDOS = {
    "auditoría externa": (
        r"auditor[ií]a\s+(externa|de seguridad|previa|inicial)|(informe|hallazgos?)\s+de\s+(la\s+)?auditor[ií]a"
    ),
    "olas de trabajo": r"\bola\s*\d+\b|\bolas?\s+de\s+(remediaci|trabajo)",
    "remediación": r"remediaci[oó]n",
    "arnés": r"\barn[eé]s\b|ARNES_DESARROLLO|\.arnes",
    "roles de agentes": r"\b(builder|evaluator|evaluador|task-decomposer|infra-builder)\b",
    "números de tarea": r"\btareas?\s+(#?\d+|siguiente|anterior)\b|\bplan\s+de\s+(eficiencia|trabajo)\b",
    "decisiones internas": r"decisi[oó]n[^\n]{0,30}\bD\d+\b|\(D\d+\)",
    "id de plan del arnés": r"\bchico-\d{8}-[a-z0-9-]+",
    "id de hallazgo": r"\b(hallazgo|finding)\s*#?[A-Z]*-?\d+\b|\b(H|F|SEC|AUD|HAL)-\d+\b",
}


# Archivos que nombran esos términos a propósito: este test y los que verifican que el producto no los contiene.
EXCLUIDOS_DEL_BARRIDO = {"tests/test_documentacion.py", "tests/test_despliegue.py", "tests/test_migracion_conexion.py"}
EXTENSIONES_BINARIAS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".woff", ".woff2", ".pdf", ".zip", ".svg"}


def _archivos_versionados() -> list[str]:
    salida = run_git("-C", str(RAIZ), "ls-files", "-z", text=False).stdout.decode("utf-8")
    return sorted(
        ruta
        for ruta in salida.split("\x00")
        if ruta
        and ruta not in EXCLUIDOS_DEL_BARRIDO
        and Path(ruta).suffix.lower() not in EXTENSIONES_BINARIAS
        and not ruta.endswith(("package-lock.json", ".lock"))
    )


def _hallazgos_en(ruta: Path) -> list[str]:
    hallazgos = []
    for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        for nombre, patron in PROHIBIDOS.items():
            if re.search(patron, linea, re.IGNORECASE):
                hallazgos.append(f"{ruta.name}:{numero} ({nombre})")
    return hallazgos


def test_los_documentos_existen():
    for ruta in DOCUMENTOS:
        assert (RAIZ / ruta).is_file(), ruta


def test_ningun_documento_cita_una_auditoria_ni_herramientas_externas():
    hallazgos = []
    for ruta in DOCUMENTOS:
        hallazgos += [f"{ruta} -> {h}" for h in _hallazgos_en(RAIZ / ruta)]
    assert not hallazgos, hallazgos


def test_ningun_archivo_versionado_cita_planificacion_interna():
    """Código, migraciones, tests, scripts y workflows explican el porqué técnico, no el plan que los originó."""
    hallazgos = []
    for ruta in _archivos_versionados():
        try:
            (RAIZ / ruta).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue  # binario o borrado en el árbol de trabajo
        hallazgos += [f"{ruta} -> {h}" for h in _hallazgos_en(RAIZ / ruta)]
    assert not hallazgos, hallazgos


def test_el_barrido_cubre_codigo_migraciones_y_workflows():
    archivos = _archivos_versionados()
    assert any(a.endswith(".py") for a in archivos)
    assert any(a.startswith("supabase/migrations/") and a.endswith(".sql") for a in archivos)
    assert any(a.startswith(".github/") for a in archivos)


def test_el_barrido_detecta_citas_en_comentarios_de_codigo_y_sql(tmp_path):
    for nombre, texto in (
        ("modulo.py", '"""Anclaje de cabezas (Ola 4, tarea 15)."""\n'),
        ("migracion.sql", "-- Cabezas de la cadena (decisión D6).\n"),
        ("flujo.py", "# Lo pide el flujo de reserva (tarea siguiente).\n"),
        ("ci.sh", "# lo copia infra-builder\n"),
    ):
        archivo = tmp_path / nombre
        archivo.write_text(texto, encoding="utf-8")
        assert _hallazgos_en(archivo), nombre


def test_el_barrido_no_marca_terminos_tecnicos_legitimos(tmp_path):
    archivo = tmp_path / "modulo.py"
    archivo.write_text(
        "# tarea de asyncio en segundo plano; audit_log y audit_chain_heads; hay_hallazgo() del escaneo\n"
        "('00000000-0000-0000-0000-0000000000d1', 'D1', 'idx-1')  -- pack d1, depósito del 301\n",
        encoding="utf-8",
    )
    assert _hallazgos_en(archivo) == []


def test_la_cobertura_incluye_decisiones_y_local():
    assert "docs/decisiones/2026-10-04-proteccion-main.md" in DOCUMENTOS
    assert "docs/local.md" in DOCUMENTOS and "docs/deploy.md" in DOCUMENTOS


def test_el_detector_encuentra_cada_categoria(tmp_path):
    citas = {
        "auditoría externa": "Según la auditoría externa se cambió esto.",
        "olas de trabajo": "Se hizo en la ola 5.",
        "remediación": "Parte de la remediación.",
        "arnés": "Lo corre el arnés.",
        "roles de agentes": "Lo escribió el builder.",
        "números de tarea": "Ver tarea 12.",
        "id de hallazgo": "Corrige el hallazgo H-12.",
        "decisiones internas": "Según la decisión D6 del plan.",
        "id de plan del arnés": "Pendiente en chico-20261229-poda-sesiones-web.",
    }
    assert set(citas) == set(PROHIBIDOS)
    for categoria, texto in citas.items():
        archivo = tmp_path / "doc.md"
        archivo.write_text(texto + "\n", encoding="utf-8")
        assert [h for h in _hallazgos_en(archivo) if categoria in h], categoria


def test_el_detector_no_marca_la_auditoria_como_funcionalidad(tmp_path):
    archivo = tmp_path / "doc.md"
    archivo.write_text("El audit_log y la cadena de auditoría del producto.\n", encoding="utf-8")
    assert _hallazgos_en(archivo) == []


def test_readme_no_dice_que_falta_el_codigo():
    readme = (RAIZ / "README.md").read_text(encoding="utf-8")
    assert "sin código de producto" not in readme.lower()


def test_agents_pide_actualizar_docstring_y_arquitectura():
    agents = (RAIZ / "AGENTS.md").read_text(encoding="utf-8")
    assert "docstring del módulo" in agents and "`ARCHITECTURE.md`" in agents


def test_deploy_pide_borrar_calendar_oauth_state_secret_de_bot_y_purga():
    deploy = (RAIZ / "docs/deploy.md").read_text(encoding="utf-8")
    checklist = deploy[deploy.index("## Checklist del día del deploy") : deploy.index("## Primer deploy, paso a paso")]
    patron = r"CALENDAR_OAUTH_STATE_SECRET.{0,80}borrada.{0,200}turnos-bot.{0,40}turnos-job-purga"
    assert re.search(patron, checklist, re.S)


# Al invitar a quien ya tiene cuenta no se le avisa que la tiene: se lo invita a sumarse al equipo del negocio.
AVISO_DE_CUENTA_EXISTENTE = (
    r"avis(a|o|ar)\b[^.;|]{0,40}\b(existe|tiene)\s+(ya\s+)?(una\s+|la\s+)?cuenta|aviso de (una )?cuenta (ya )?existente"
)


def test_ningun_documento_describe_un_aviso_de_cuenta_existente():
    readmes = [
        p.relative_to(RAIZ).as_posix()
        for p in (RAIZ / "apps").rglob("README.md")
        if "node_modules" not in p.relative_to(RAIZ).parts
    ]
    for ruta in DOCUMENTOS + sorted(readmes):
        texto = " ".join((RAIZ / ruta).read_text(encoding="utf-8").split())
        hallazgo = re.search(AVISO_DE_CUENTA_EXISTENTE, texto, re.IGNORECASE)
        assert not hallazgo, f"{ruta}: {hallazgo[0]}"


def _arquitectura() -> str:
    return (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")


def _parrafo(inicio: str) -> str:
    """La línea de ARCHITECTURE.md que empieza (sin sangría ni viñeta) con `inicio`."""
    lineas = [x.strip() for x in _arquitectura().splitlines()]
    return next(x for x in lineas if x.lstrip("-0123456789. ").startswith(inicio))


def _rutas_auth(archivo: str) -> list[str]:
    """Las rutas de los `@router.get/post` del archivo, sin la barra inicial. Se leen del árbol sintáctico: un
    decorador partido en varias líneas cuenta igual."""
    arbol = ast.parse((RAIZ / archivo).read_text(encoding="utf-8"))
    return [
        d.args[0].value.removeprefix("/")
        for funcion in ast.walk(arbol)
        if isinstance(funcion, ast.AsyncFunctionDef | ast.FunctionDef)
        for d in funcion.decorator_list
        if isinstance(d, ast.Call) and getattr(d.func, "attr", None) in ("get", "post")
    ]


def test_las_rutas_de_auth_se_atribuyen_al_router_que_las_define():
    compartido = "apps/shared/turnos_sesion/rutas_auth.py"
    propio = "apps/dashboard-backend/dashboard_backend/rutas_auth.py"
    parrafo = _parrafo("**Login, MFA, invitaciones")
    assert (len(_rutas_auth(compartido)), len(_rutas_auth(propio))) == (6, 5), _rutas_auth(propio)
    compartidas, propias = parrafo.split(f"(`{compartido}`)")[0], parrafo.split(f"(`{propio}`)")
    assert len(propias) > 1, propio
    for ruta in _rutas_auth(compartido):
        assert f"`{ruta}`" in compartidas, ruta
    frase = propias[1].split(".")[0]
    for ruta in _rutas_auth(propio):
        assert f"`{ruta}`" not in compartidas, ruta
        assert f"`{ruta}`" in frase, ruta
    otro = "apps/dashboard-backend/dashboard_backend/rutas_recuperacion.py"
    fuente = (RAIZ / otro).read_text(encoding="utf-8")
    prefijo = re.search(r'APIRouter\(prefix="/auth/([^"]+)"', fuente)[1]
    olvidada = [prefijo + ("/" + resto if resto else "") for resto in _rutas_auth(otro)]
    assert len(olvidada) == 2
    frase_de_recuperacion = propias[1].split("(`rutas_recuperacion.py`)")[1].split(" (§")[0]
    for ruta in olvidada:
        assert f"`{ruta}`" in frase_de_recuperacion, ruta
        assert f"`{ruta}`" not in compartidas, ruta


def test_el_alta_de_un_negocio_se_describe_en_una_sola_transaccion():
    fuente = (RAIZ / "platform/packages/platform_admin/platform_admin/tenants.py").read_text(encoding="utf-8")
    alta = fuente.split("async def create_tenant(")[1].split("\nasync def ")[0]
    assert alta.count("admin_tx(") == 1 and "_invitar_en_alta(conn" in alta
    parrafo = _parrafo("**Alta**: manual por Franco")
    assert "no una sola transacción" not in parrafo
    assert "en una sola transacción" in parrafo
    assert "fuera de toda transacción" in parrafo


def test_el_codigo_rechazado_al_recuperar_no_se_audita_sin_negocio_elegido():
    # Sin negocio declarado y con varios, `auditar_autenticacion` no escribe la fila: el documento lo tiene que decir.
    parrafo = _parrafo("**Contraseña olvidada**")
    frase = next(x for x in parrafo.split(". ") if "auth_mfa_failed" in x)
    assert "con varios" in frase


def test_el_audit_log_admite_filas_sin_negocio():
    parrafo = _parrafo("**Ningún evento revela actividad de otro negocio.**")
    assert "es de un solo negocio y" not in parrafo
    assert "de ninguno" in parrafo


def test_reinvitar_solo_es_409_desactivado_o_aceptado_con_la_cuenta_confirmada():
    parrafo = _parrafo("**Invitaciones a cuentas nuevas y existentes**")
    assert "confirmado o no" not in parrafo
    assert "está desactivado, o lo aceptó y su cuenta está confirmada" in parrafo


def test_el_reset_de_totp_alcanza_las_pertenencias_aceptadas_de_negocios_no_purgados():
    reset = (RAIZ / "platform/packages/platform_admin/platform_admin/reset_totp.py").read_text(encoding="utf-8")
    assert "tu.aceptada_at is not null and t.status <> 'purged'" in reset
    esperado = "aceptadas de negocios no purgados"
    assert esperado in _parrafo("**Ningún evento revela actividad de otro negocio.**")
    assert esperado in _parrafo("**El factor TOTP es de la cuenta, no de un negocio.**")
    for ruta in ("docs/reset-totp-owner.md", "docs/seguridad/modelo-amenazas.md", "apps/admin-backend/README.md"):
        assert esperado in " ".join((RAIZ / ruta).read_text(encoding="utf-8").split()), ruta


def test_el_boton_de_reset_se_nombra_como_en_el_panel():
    seccion = "apps/admin-frontend/src/paginas/tenants/SeccionResetTotp.tsx"
    boton = "Reiniciar segundo factor"
    assert boton in (RAIZ / seccion).read_text(encoding="utf-8")
    for ruta in ("ARCHITECTURE.md", "apps/admin-frontend/README.md"):
        assert f"`{boton}`" in (RAIZ / ruta).read_text(encoding="utf-8"), ruta


def test_las_columnas_con_datos_personales_de_tenant_users_estan_todas():
    parrafo = _parrafo("**Baja de staff**")
    assert "salvo una, transitoria" not in parrafo
    for columna in ("display_name", "pending_invite_email", "pending_invite_name"):
        assert f"`{columna}`" in parrafo, columna


def test_el_navegador_del_panel_guarda_tambien_la_vista_de_la_agenda():
    vista = RAIZ / "apps/dashboard-frontend/src/paginas/turnos/preferenciasLocales.ts"
    assert "localStorage.setItem" in vista.read_text(encoding="utf-8")
    parrafo = _parrafo("**Qué guarda el navegador (panel del negocio)**")
    assert "solo tres datos" not in parrafo and "solo cuatro datos" in parrafo
    assert "marca al azar" in parrafo
    assert "vista de la agenda" in parrafo


def test_el_enlace_para_aceptar_es_solo_de_una_cuenta_ya_confirmada():
    """Quien nunca confirmó recibe la invitación de Supabase, sin ese enlace, y queda aceptado al confirmar."""
    parrafo = _parrafo("**Una cuenta, varios negocios.**")
    frase = next(x for x in parrafo.split(". ") if "enlace para aceptarla" in x)
    assert "ya confirmada" in frase and "nunca la confirmó" in parrafo
    generalizacion = re.compile(r"(quien|cuenta que|cuenta a la que) ya (tiene (una )?cuenta|existe|existía)")
    for ruta in (
        "apps/dashboard-backend/dashboard_backend/correos_cuenta.py",
        "apps/dashboard-backend/dashboard_backend/staff.py",
        "apps/dashboard-frontend/README.md",
        "apps/dashboard-frontend/src/paginas/invitaciones/InvitacionANegocio.tsx",
        "docs/seguridad/mapa-datos.md",
    ):
        hallazgo = generalizacion.search(" ".join((RAIZ / ruta).read_text(encoding="utf-8").split()).lower())
        assert not hallazgo, f"{ruta}: {hallazgo[0]}"
    assert "(cuenta que ya existía)" not in _parrafo("**Aceptar una pertenencia pendiente**")
    assert "a quien ya tiene cuenta" not in _arquitectura()
    assert "(aceptado, o desactivado) es 409" not in (RAIZ / "apps/dashboard-backend/README.md").read_text("utf-8")


def test_arquitectura_documenta_lo_que_cambio():
    texto = _arquitectura()
    for esperado in (
        "hmac_clave_unica",
        "/audit-log/verificar-cadena",
        "/plataforma/audit-log/verificar-cadena",
        "/limpiezas-calendar/descartar",
        "audit_chain_anchor",
        "vencimiento-turnos",
        "turnos_negocio",
        "ZONA_HORARIA",
        "tzdata",
        "settings_demasiado_grandes",
        "el de vencimiento por liberación (`encolar_avisos_liberados`",
    ):
        assert esperado in texto, esperado


def test_arquitectura_acota_la_validacion_de_settings_al_dashboard():
    assert "validación en el dashboard-backend" in _arquitectura()


def _fuente(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def _entero(patron: str, texto: str) -> int:
    coincidencia = re.search(patron, texto)
    assert coincidencia, patron
    producto = 1
    for factor in coincidencia.group(1).split("*"):
        producto *= int(factor)
    return producto


def test_la_arquitectura_cita_las_duraciones_de_sesion_del_codigo():
    """Las duraciones que dice ARCHITECTURE.md son las constantes reales de cada servicio."""
    texto = _arquitectura()
    acceso = _fuente("apps/web-backend/web_backend/acceso.py")
    inactividad = _entero(r"INACTIVIDAD_SESION_SEG = ([\d *]+)\n", acceso) // 86400
    maximo = _entero(r"VIGENCIA_SESION_SEG = ([\d *]+)\n", acceso) // 86400
    assert f"Vence a los **{inactividad} días sin uso** o a los **{maximo} días desde que se creó**" in texto

    dashboard = _fuente("apps/dashboard-backend/dashboard_backend/config.py")
    sin_uso = _entero(r"POLITICA_SESION = PoliticaSesion\(inactividad_seg=([\d *]+),", dashboard) // 3600
    total = _entero(r"POLITICA_SESION = PoliticaSesion\([^)]*maximo_seg=([\d *]+)\)", dashboard) // 86400
    assert f"el dashboard vence a las **{sin_uso} horas sin uso** o a los **{total} días desde el ingreso**" in texto

    admin = _fuente("apps/admin-backend/admin_backend/config.py")
    sin_uso = _entero(r"POLITICA_SESION = PoliticaSesion\(inactividad_seg=([\d *]+),", admin) // 60
    total = _entero(r"POLITICA_SESION = PoliticaSesion\([^)]*maximo_seg=([\d *]+)\)", admin) // 3600
    assert f"el admin a los **{sin_uso} minutos sin uso** o a las **{total} horas desde el ingreso**" in texto


def test_la_arquitectura_cita_la_retencion_del_codigo():
    """Retención del outbox (job de vencimiento) y de los mensajes entrantes (función de la base)."""
    texto = _arquitectura()
    outbox = _entero(r"RETENCION_OUTBOX_DIAS_POR_DEFECTO = (\d+)", _fuente("apps/jobs/jobs_vencimiento/proceso.py"))
    assert f"(`OUTBOX_RETENCION_DIAS`, {outbox})" in texto
    migracion = _fuente("supabase/migrations/20260101000500_platform_funcs_b.sql")
    entrantes = _entero(r"im\.received_at < now\(\) - interval '(\d+) days'", migracion)
    assert f"de más de {entrantes} días (`prune_inbound_messages`" in texto
    assert "podar_datos_web_vencidos()" in texto


def test_la_arquitectura_documenta_origen_tls_y_eventos_de_origen():
    texto = _arquitectura()
    for esperado in (
        "MiddlewareOrigenVerificado",
        "MiddlewareOrigen",
        "cabecera_ausente",
        "origen_ajeno",
        "una sesión vencida",
        "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO",
        "sslmode=verify-full&sslrootcert=config/supabase-ca.crt",
        "base_no_disponible",
        "Retry-After",
        "calendar.events",
        "google_calendar_revocation_failed",
    ):
        assert esperado in texto, esperado
    assert "no llegan al manejador de errores y no generan evento" not in texto


def test_la_arquitectura_dice_que_invitar_staff_es_solo_del_owner():
    texto = _arquitectura()
    assert "invitar staff** (la invitación es solo del owner vivo)" in texto
    assert "| `manage_staff` | Invitar" not in texto


def test_deploy_no_dice_que_el_widget_de_turnstile_es_opcional_en_la_web():
    deploy = _fuente("docs/deploy.md")
    assert "el build de producción del `web-frontend` la exige" in deploy
    assert "el equipo de la plataforma durante el piloto" in deploy
