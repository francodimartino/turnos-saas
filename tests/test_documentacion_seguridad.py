"""La documentación de seguridad (`docs/seguridad/`) coincide con lo que declara `render.yaml`.

Verifica que el diagrama, el inventario de activos y el inventario de claves nombren exactamente los servicios y las
variables secretas del Blueprint: si alguien agrega, renombra o quita uno sin actualizar la documentación, falla.
"""

import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
DIRECTORIO = RAIZ / "docs" / "seguridad"
BLUEPRINT = yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))
SERVICIOS = {s["name"]: s for s in BLUEPRINT["services"]}

DOCUMENTOS = {
    "README.md",
    "diagrama.md",
    "inventario-activos.md",
    "mapa-datos.md",
    "modelo-amenazas.md",
    "plazos-correccion.md",
    "claves.md",
    "runbook-incidentes.md",
    "plantillas-aviso.md",
    "derechos-titulares.md",
}

# Variables con `sync: false` que no son secretas: direcciones, identificadores públicos y modos. No dan acceso a nada.
NO_SECRETAS = {
    "SUPABASE_URL",
    "SUPABASE_JWKS_URL",
    "ADMIN_ORIGIN",
    "DASHBOARD_ORIGIN",
    "WEB_ORIGIN",
    "EMAIL_REMITENTE",
    "LOGIN_IP_HEADER",
    "ORIGEN_CABECERA_NOMBRE",
    "CALENDAR_OAUTH_ENTORNO",
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION",
    "GOOGLE_OAUTH_REDIRECT_URI",
}


def _leer(nombre: str) -> str:
    return (DIRECTORIO / nombre).read_text(encoding="utf-8")


def _tabla_de(texto: str, titulo: str) -> list[list[str]]:
    """Filas (celdas sin formato) de la primera tabla Markdown que sigue al encabezado `titulo`."""
    despues = texto[texto.index(titulo) + len(titulo) :]
    filas: list[list[str]] = []
    for linea in despues.splitlines():
        if linea.startswith("|"):
            celdas = [c.strip() for c in linea.strip().strip("|").split("|")]
            if not set("".join(celdas)) <= set("-: "):
                filas.append(celdas)
        elif filas:
            break
    return filas[1:]  # sin el encabezado de la tabla


def _sin_formato(celda: str) -> str:
    return celda.replace("`", "")


def _secretas_del_blueprint() -> set[str]:
    claves = {e["key"] for s in SERVICIOS.values() for e in s["envVars"] if e.get("sync") is False}
    return claves - NO_SECRETAS


def test_existen_todos_los_documentos_de_seguridad():
    presentes = {p.name for p in DIRECTORIO.glob("*.md")}
    assert presentes >= DOCUMENTOS, sorted(DOCUMENTOS - presentes)


def test_el_diagrama_nombra_exactamente_los_servicios_de_render():
    texto = _leer("diagrama.md")
    bloques = re.findall(r"```mermaid\n(.*?)```", texto, re.S)
    assert len(bloques) == 1, "el diagrama es un único bloque Mermaid"
    nombrados = set(re.findall(r"\bturnos-[a-z]+(?:-[a-z]+)*", bloques[0]))
    assert nombrados == set(SERVICIOS), {
        "sobran": sorted(nombrados - set(SERVICIOS)),
        "faltan": sorted(set(SERVICIOS) - nombrados),
    }


def test_el_diagrama_tiene_limites_de_confianza_y_puntos_de_entrada():
    texto = _leer("diagrama.md")
    assert texto.count("subgraph ") >= 5
    assert "## Límites de confianza" in texto and "## Puntos de entrada" in texto


def test_el_inventario_de_servicios_coincide_con_render_yaml():
    filas = _tabla_de(_leer("inventario-activos.md"), "## Servicios de Render")
    inventario = {_sin_formato(f[0]): f for f in filas}
    assert set(inventario) == set(SERVICIOS), {
        "sobran": sorted(set(inventario) - set(SERVICIOS)),
        "faltan": sorted(set(SERVICIOS) - set(inventario)),
    }
    for nombre, servicio in SERVICIOS.items():
        fila = inventario[nombre]
        assert fila[1] == servicio["type"], nombre
        assert fila[2] == servicio["plan"], nombre
        assert fila[3] == servicio["region"], nombre


def test_el_inventario_incluye_a_los_proveedores_externos():
    filas = _tabla_de(_leer("inventario-activos.md"), "## Proveedores y servicios externos")
    nombres = {f[0] for f in filas}
    esperados = {
        "Supabase", "Render", "Vercel", "Cloudflare", "Cloudflare R2", "Resend", "Telegram",
        "Google Calendar", "Sentry", "UptimeRobot", "GitHub", "NIC Argentina",
    }  # fmt: skip
    assert esperados <= nombres, sorted(esperados - nombres)
    for fila in filas:
        assert len(fila) == 6 and all(fila), fila  # datos, permisos y plan de salida: ninguna celda vacía


def test_el_inventario_de_claves_cubre_cada_variable_secreta_del_blueprint():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    documentadas = {_sin_formato(f[0]) for f in filas}
    faltan = _secretas_del_blueprint() - documentadas
    assert not faltan, sorted(faltan)
    for fila in filas:
        assert all(fila), fila  # rotación, frecuencia y revocación siempre definidas


def test_el_inventario_de_claves_no_inventa_variables():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    todas = {e["key"] for s in SERVICIOS.values() for e in s["envVars"]}
    desconocidas = {_sin_formato(f[0]) for f in filas} - todas
    assert not desconocidas, sorted(desconocidas)


def test_los_servicios_de_cada_clave_son_los_que_la_declaran_en_render_yaml():
    filas = _tabla_de(_leer("claves.md"), "## Variables de los servicios de Render")
    for fila in filas:
        variable = _sin_formato(fila[0])
        declaran = {
            n.removeprefix("turnos-") for n, s in SERVICIOS.items() if any(e["key"] == variable for e in s["envVars"])
        }
        documentados = {s.strip() for s in fila[2].split(",")}
        assert documentados == declaran, variable


def test_el_modelo_de_amenazas_cubre_los_flujos_criticos():
    texto = _leer("modelo-amenazas.md")
    for flujo in ("Login", "Reserva por la web", "Bot de Telegram", "Panel del negocio", "Panel de administración",
                  "Enviador", "Backup"):  # fmt: skip
        assert re.search(rf"^## \d+\. .*{flujo}", texto, re.M), flujo
    for letra in "STRIDE":
        assert f"| {letra} |" in texto, letra


def test_los_plazos_de_correccion_son_los_acordados():
    texto = _leer("plazos-correccion.md")
    filas = {f[0]: f[1] for f in _tabla_de(texto, "## Plazos por severidad")}
    assert filas["Crítica"] == "**48 horas**"
    assert filas["Alta"] == "**7 días**"
    assert filas["Media"] == "**30 días**"


def test_el_runbook_cubre_los_tres_incidentes_con_responsable():
    texto = _leer("runbook-incidentes.md")
    for seccion in ("## 1. Clave o credencial filtrada", "## 2. Caída", "## 3. Fuga de datos"):
        assert seccion in texto, seccion
    assert "Responsable de todo el runbook: Franco" in texto


@pytest.mark.parametrize("nombre", ["plantillas-aviso.md", "derechos-titulares.md", "mapa-datos.md", "README.md"])
def test_lo_legal_lleva_la_nota_de_revision_por_un_abogado(nombre):
    assert "a revisar por un abogado" in _leer(nombre).lower()


def test_derechos_cita_los_plazos_de_la_ley():
    texto = _leer("derechos-titulares.md")
    assert "10 días corridos" in texto and "5 días hábiles" in texto
    assert "Ley 25.326" in texto


def test_las_plantillas_tienen_aviso_a_afectados_y_a_la_aaip():
    texto = _leer("plantillas-aviso.md")
    assert "## Plantilla 1: aviso a las personas afectadas" in texto
    assert "## Plantilla 3: notificación a la AAIP" in texto


def test_el_mapa_cubre_las_tablas_y_flujos_con_datos_personales():
    mapa = _leer("mapa-datos.md")
    for tabla in ("bot_sessions", "inbound_messages", "solicitudes_cambio_email"):
        assert tabla in mapa, tabla
    assert "/negocios/{slug}/reportes" in mapa  # la denuncia pública
    assert "Nombres de los profesionales" in mapa


def test_el_plazo_de_poda_de_codigos_coincide_con_la_migracion():
    migracion = (RAIZ / "supabase" / "migrations" / "20260103005180_solicitudes_cambio_email.sql").read_text(
        encoding="utf-8"
    )
    poda = migracion[migracion.index("delete from public.codigos_web") :]
    assert re.search(r"codigos_web.*?created_at < now\(\) - interval '1 hour'", poda, re.S)
    fila = next(
        f
        for f in _tabla_de(_leer("mapa-datos.md"), "## Datos de clientes finales")
        if f[0] == "Código de acceso de la web"
    )
    assert "a la hora" in fila[4] and "24 horas" not in fila[4]


def test_el_backup_declara_que_incluye_el_esquema_auth():
    script = (RAIZ / ".github" / "scripts" / "backup-base.sh").read_text(encoding="utf-8")
    assert "--exclude-schema=vault" in script and "--exclude-schema=auth" not in script
    for nombre in (
        "mapa-datos.md",
        "inventario-activos.md",
        "modelo-amenazas.md",
        "runbook-incidentes.md",
        "plantillas-aviso.md",
    ):
        assert "`auth`" in _leer(nombre), nombre


def test_el_diagrama_incluye_los_flujos_hacia_terceros_que_el_codigo_usa():
    diagrama = _leer("diagrama.md")
    bloque = re.findall(r"```mermaid\n(.*?)```", diagrama, re.S)[0]
    assert re.search(r"dash -->.*?\| tg\b", bloque)  # el panel avisa por Telegram directo
    assert re.search(r"feWeb -\.->.*?\| sentry", bloque) and re.search(r"feDash -\.->.*?\| sentry", bloque)
    assert re.search(r"auth -->.*?\| resend", bloque)  # SMTP de Supabase Auth
    assert "denuncia" in bloque and "/negocios/{slug}/reportes" in diagrama
    assert "OAuth de Calendar" not in bloque


def test_la_denuncia_publica_esta_en_las_amenazas_y_las_casillas_en_el_inventario():
    assert "## 8. Denuncia pública" in _leer("modelo-amenazas.md")
    inventario = _leer("inventario-activos.md")
    assert "Cloudflare Email Routing" in inventario and "seguridad@" in inventario


def test_claves_no_promete_rotar_la_clave_hmac_con_el_setup_ni_inventa_un_rol_de_lectura():
    claves = _leer("claves.md")
    fila = next(x for x in claves.splitlines() if x.startswith("| Clave HMAC de la base"))
    assert "no hay un procedimiento de rotación" in fila.lower()
    assert "Se regenera con `scripts/setup_proyecto.py`" not in claves
    setup = (RAIZ / "scripts" / "setup_proyecto.py").read_text(encoding="utf-8")
    assert "no se rota" in setup  # el script sigue sin rotar: si cambia, hay que reescribir esa fila
    backup = next(x for x in claves.splitlines() if x.startswith("| `BACKUP_DATABASE_URL`"))
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "create role backup_dump login bypassrls" in deploy and "**Nunca `postgres`**" in deploy
    assert "`backup_dump`" in backup and "Nunca `postgres`" in backup and "rol de lectura" not in backup


def test_el_runbook_ubica_la_credencial_del_backup_en_el_orden_de_revocacion():
    runbook = _leer("runbook-incidentes.md")
    assert "BACKUP_DATABASE_URL" in runbook[runbook.index("**Revocar o rotar primero") :]


def test_derechos_dice_como_anonimizar_sin_el_administrador_de_plataforma():
    derechos = _leer("derechos-titulares.md")
    assert "no la puede ejecutar el" in derechos and "desde su panel" in derechos
    texto = next((RAIZ / "supabase" / "migrations").glob("20260103001200*.sql")).read_text(encoding="utf-8")
    assert "revoke execute on function public.anonymize_end_customer(uuid) from platform_admin" in texto


def test_la_politica_de_seguridad_no_depende_de_que_el_repositorio_sea_publico():
    assert "sea público" not in (RAIZ / "SECURITY.md").read_text(encoding="utf-8")


def test_la_limpieza_de_calendar_se_ubica_donde_la_hace_el_codigo():
    for nombre in ("mapa-datos.md", "derechos-titulares.md"):
        texto = _leer(nombre)
        assert "después del COMMIT" in texto and "solo reintenta los fallos" in texto, nombre
    assert "desde el Cron Job;" not in _leer("derechos-titulares.md")
    panel = (RAIZ / "apps/dashboard-backend/dashboard_backend/rutas_clientes.py").read_text(encoding="utf-8")
    assert panel.index("tras_confirmar(") < panel.index("g.limpiar_calendario(")  # primero el COMMIT, después Calendar
    bot = (RAIZ / "apps/bot/turnos_bot/identidad/calendario.py").read_text(encoding="utf-8")
    assert "AccionPosterior" in bot and "def limpiar_calendario_de" in bot
    web = (RAIZ / "apps/web-backend/web_backend/datos_propios.py").read_text(encoding="utf-8")
    assert "encolar_sincronizacion_calendario" in web  # la web no limpia: encola y el enviador reescribe
    assert (RAIZ / "apps/jobs/jobs_purga/reintento_calendar.py").exists()


def test_el_mapa_declara_el_contenido_real_del_evento_de_calendar():
    calendario = (RAIZ / "apps/shared/turnos_negocio/calendario.py").read_text(encoding="utf-8")
    mapa = _leer("mapa-datos.md")
    fila_cliente = next(x for x in mapa.splitlines() if x.startswith("| Nombre, teléfono (E.164), email"))
    fila_evento = next(x for x in mapa.splitlines() if x.startswith("| Evento en el calendario del negocio"))
    if "Cliente: {cliente}" in calendario:  # el evento lleva el nombre del cliente
        assert "Google Calendar" in fila_cliente and "sale el nombre" in fila_cliente
        assert "nombre del cliente" in fila_evento and "Cliente" in fila_evento
        assert "{telefono" not in calendario and "phone" not in calendario  # y nunca el teléfono
        assert "nunca el teléfono" in fila_cliente
    inventario = next(x for x in _leer("inventario-activos.md").splitlines() if x.startswith("| Google Calendar"))
    assert "nombre del cliente" in inventario
    texto_neutro = re.search(r'TextoNeutro\("([^"]+)", "([^"]+)"\)', calendario)
    assert texto_neutro and texto_neutro.group(1) in fila_evento and texto_neutro.group(2) in fila_evento


def test_el_mapa_cubre_nombres_e_invitaciones_pendientes():
    mapa = _leer("mapa-datos.md")
    for dato in ("pending_invite_email", "pending_invite_name", "full_name"):
        assert dato in mapa, dato


def _es_codigo_del_admin(relativa: Path) -> bool:
    partes = relativa.parts
    return any("admin" in x for x in partes) and "tests" not in partes and not relativa.name.startswith("test_")


def test_la_cuenta_del_administrador_no_se_revoca_con_el_reset_de_owners():
    claves = _leer("claves.md")
    fila = next(x for x in claves.splitlines() if x.startswith("| Contraseña y segundo factor de la cuenta"))
    assert "no sirve para esta cuenta" in fila and "`usuario_no_es_owner`" in fila
    assert "usuario_no_es_owner" in "".join(
        p.read_text(encoding="utf-8")
        for p in (RAIZ / "apps").rglob("*.py")
        if _es_codigo_del_admin(p.relative_to(RAIZ))
    )
    assert "No usar\n  `docs/reset-totp-owner.md`" in _leer("runbook-incidentes.md")


def test_el_diagrama_muestra_calendar_desde_el_panel_y_turnstile_desde_los_backends():
    bloque = re.findall(r"```mermaid\n(.*?)```", _leer("diagrama.md"), re.S)[0]
    assert re.search(r"dash -->\|[^|]*crea, mueve y confirma[^|]*\| gcal", bloque)
    for origen in ("webb", "dash", "adm"):
        assert re.search(rf"{origen} -->\|\"verifica Turnstile\"\| cf", bloque), origen


def test_claves_lista_los_secretos_opcionales_del_ci():
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "secrets.DOCKERHUB_TOKEN" in ci and "DOCKERHUB_TOKEN" in _leer("claves.md")


def test_la_region_de_supabase_coincide_con_render_yaml_y_deploy():
    render = (RAIZ / "render.yaml").read_text(encoding="utf-8")
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "`us-east-1`" in render and "us-east-1" in deploy
    for nombre in ("diagrama.md", "inventario-activos.md", "plantillas-aviso.md", "mapa-datos.md"):
        texto = _leer(nombre)
        assert "us-east-1" in texto or "EE.UU." in texto, nombre
        assert "São Paulo" not in texto and "Sao Paulo" not in texto, nombre
    assert "Supabase (la base, Auth y Storage" in _leer("mapa-datos.md")


def test_los_secretos_de_backup_se_cargan_en_el_environment_backup():
    workflow = (RAIZ / ".github" / "workflows" / "backup.yml").read_text(encoding="utf-8")
    assert "environment: backup" in workflow
    claves = _leer("claves.md")
    for linea in claves.splitlines():
        if linea.startswith("| `BACKUP_"):
            assert "environment `backup`" in linea, linea[:50]
    assert "gh secret set BACKUP_DATABASE_URL --env backup" in claves


def test_el_diagrama_tiene_un_monitor_por_cada_servicio_web():
    bloque = re.findall(r"```mermaid\n(.*?)```", _leer("diagrama.md"), re.S)[0]
    monitoreados = set(re.findall(r"uptime -->\|\"GET /health\"\| (\w+)", bloque))
    web = {n for n, s in SERVICIOS.items() if s["type"] == "web"}
    nodos = {"turnos-bot": "bot", "turnos-dashboard-backend": "dash", "turnos-admin-backend": "adm",
             "turnos-web-backend": "webb", "turnos-enviador": "env"}  # fmt: skip
    assert {nodos[n] for n in web} == monitoreados


def test_el_token_de_r2_se_declara_con_permiso_de_borrado():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "**Object Read & Write**" in deploy
    for nombre in ("inventario-activos.md", "modelo-amenazas.md"):
        texto = _leer(nombre)
        assert "Object Read & Write" in texto and "bucket lock" in texto, nombre
        assert "sin permiso de borrado" not in texto and "no tiene permiso de borrado" not in texto, nombre


def test_el_mapa_declara_lo_que_el_bot_manda_por_telegram_en_mis_datos():
    flujo = (RAIZ / "apps/bot/turnos_bot/identidad/flujo.py").read_text(encoding="utf-8")
    cuerpo = flujo[flujo.index("def _formatear_mis_datos") :].split("\n\n\n")[0]
    mapa = _leer("mapa-datos.md")
    filas = {x.split("|")[1].strip(): x for x in mapa.splitlines() if x.startswith("| ")}
    ficha = next(v for k, v in filas.items() if k.startswith("Nombre, teléfono (E.164), email"))
    libres = next(v for k, v in filas.items() if k.startswith("Campos libres de la ficha"))
    if "cliente.phone" in cuerpo and "cliente.name" in cuerpo:
        assert "Telegram" in ficha and "teléfono y el nombre" in ficha and "_formatear_mis_datos" in ficha
    if "cliente.extra_data" in cuerpo:
        assert "Telegram" in libres and "extra_data" in libres and "Ninguno" not in libres
    exterior = mapa[mapa.index("- **Transferencia al exterior.**") :].split("- **Lo que no se hace")[0]
    for tercero in ("Telegram", "Cloudflare", "Supabase", "Resend", "Google", "Sentry", "Render"):
        assert tercero in exterior, tercero
    assert "abogado" in exterior


def test_la_anonimizacion_se_describe_como_hace_la_migracion_vigente():
    migracion = (RAIZ / "supabase/migrations/20260103004600_borrar_canal_viejo_de_end_customers.sql").read_text(
        encoding="utf-8"
    )
    nucleo = migracion[migracion.index("function public.anonymize_end_customer_core") :]
    nucleo = nucleo[: nucleo.index("audit_log_append")]
    mapa = _leer("mapa-datos.md")
    derechos = _leer("derechos-titulares.md")
    assert "update public.bookings b" in nucleo and "set status = 'cancelled'" in nucleo
    assert "end_customer_id = null" not in nucleo  # los turnos no se desvinculan
    assert "no desvincula" in derechos.lower() and "no desvincula" in mapa.lower()
    assert "desvincula los turnos de la persona" not in derechos
    assert "channel_user_hash = coalesce(v_hash" in nucleo  # el seudónimo se conserva
    for texto in (mapa, derechos):
        assert "channel_user_hash" in texto and "abogado" in texto


def test_el_tope_por_chat_del_bot_esta_en_las_amenazas():
    webhook = (RAIZ / "apps/bot/turnos_bot/webhook.py").read_text(encoding="utf-8")
    assert "limite_chat" in webhook and "30 mensajes por minuto" in webhook
    fila = next(x for x in _leer("modelo-amenazas.md").splitlines() if x.startswith("| D | Inundar el webhook"))
    assert "30 mensajes por minuto por chat" in fila and "limite_chat" in fila


def test_el_mapa_nombra_todos_los_puntos_donde_se_llama_a_turnstile():
    acciones: set[str] = set()
    constantes: dict[str, str] = {}
    archivos = [
        r
        for r in (RAIZ / "apps").rglob("*.py")
        if "tests" not in r.relative_to(RAIZ).parts and not r.name.startswith("test_")
    ]
    for ruta in archivos:
        for m in re.finditer(r"^(ACCION_TURNSTILE_\w+)\s*=\s*\"([a-z_]+)\"", ruta.read_text(encoding="utf-8"), re.M):
            constantes[m.group(1)] = m.group(2)
    assert {"ACCION_TURNSTILE_LOGIN", "ACCION_TURNSTILE_PEDIR", "ACCION_TURNSTILE_FIJAR"} <= set(constantes)
    sin_resolver: list[str] = []
    for ruta in archivos:
        for m in re.finditer(r"(?:exigir_turnstile|verificar_captcha)\(([^)]*)\)", ruta.read_text(encoding="utf-8")):
            argumento = m.group(1).split(",")[-1].strip()
            literal = re.fullmatch(r"\"([a-z_]+)\"", argumento)
            if literal:
                acciones.add(literal.group(1))
            elif argumento in constantes:
                acciones.add(constantes[argumento])
            elif "def " not in m.string[max(0, m.start() - 10) : m.start()]:
                sin_resolver.append(f"{ruta.name}: {argumento}")
    assert not sin_resolver, {"argumento de acción que el test no puede resolver": sin_resolver}
    assert acciones >= {
        "login",
        "aceptar_invitacion",
        "pedir_codigo",
        "denunciar",
        "recuperar_contrasena",
        "nueva_contrasena",
    }, acciones
    fila = next(
        x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| IP del visitante enviada a Turnstile")
    )
    for accion in acciones:
        assert f"`{accion}`" in fila, accion


def _tablas_de_las_migraciones() -> set[str]:
    tablas: set[str] = set()
    for ruta in (RAIZ / "supabase" / "migrations").glob("*.sql"):
        for m in re.finditer(
            r"^\s*create\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?(\w+)",
            ruta.read_text(encoding="utf-8"),
            re.I | re.M,
        ):
            tablas.add(m.group(1).lower())
    return tablas


def test_el_mapa_cubre_todas_las_tablas_que_crean_las_migraciones():
    filas = _tabla_de(_leer("mapa-datos.md"), "## Cobertura por tabla")
    declaradas: dict[str, str] = {}
    for fila in filas:
        assert len(fila) == 2 and all(fila), fila  # tabla y justificación, ninguna vacía
        for nombre in re.findall(r"`(\w+)`", fila[0]):
            declaradas[nombre] = fila[1]
    existentes = _tablas_de_las_migraciones()
    assert existentes <= set(declaradas), {"faltan en el mapa": sorted(existentes - set(declaradas))}
    assert set(declaradas) <= existentes, {"el mapa inventa": sorted(set(declaradas) - existentes)}
    assert "claves_idempotencia_panel" in _leer("mapa-datos.md").split("## Cobertura por tabla")[0]


def test_el_limite_internet_a_cloudflare_nombra_todos_los_usos_de_turnstile():
    fila = next(x for x in _leer("diagrama.md").splitlines() if x.startswith("| Internet a Cloudflare"))
    for uso in (
        "login",
        "aceptar una invitación",
        "pedir y al fijar la recuperación de contraseña",
        "pedir el código",
        "denunciar",
    ):
        assert uso in fila, uso


def test_el_diagrama_incluye_las_entradas_publicas_de_supabase():
    diagrama = _leer("diagrama.md")
    bloque = re.findall(r"```mermaid\n(.*?)```", diagrama, re.S)[0]
    for destino in ("auth", "pg", "stor"):
        assert re.search(rf"atacante -\.->\|[^|]*\| {destino}\b", bloque), destino
    entradas = diagrama[diagrama.index("## Puntos de entrada") :]
    for fila in ("| API de Supabase Auth |", "| Storage público de logos |", "| Postgres y pooler |"):
        assert fila in entradas, fila
    assert "Network Restrictions" in entradas and "Enforce SSL" in entradas and "enable_signup = false" in entradas
    limites = diagrama[diagrama.index("## Límites de confianza") : diagrama.index("## Puntos de entrada")]
    assert "| Internet a Supabase |" in limites
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "Network Restrictions" in deploy and "Enforce SSL" in deploy
    assert "enable_signup = false" in (RAIZ / "supabase" / "config.toml").read_text(encoding="utf-8")


def test_la_llamada_directa_a_auth_esta_en_las_amenazas_del_login():
    seccion = _leer("modelo-amenazas.md").split("## 2.")[0]
    assert "/auth/v1" in seccion and "clave anónima" in seccion and "a completar" in seccion


def test_el_mapa_y_el_inventario_declaran_lo_que_ve_vercel():
    mapa = _leer("mapa-datos.md")
    fuera = mapa[mapa.index("## Datos fuera de la base") : mapa.index("## Cobertura por tabla")]
    for registro in ("Registros de acceso de Vercel", "Registros de acceso de Cloudflare", "Registros de Supabase"):
        assert registro in fuera, registro
    exterior = mapa[mapa.index("- **Transferencia al exterior.**") :].split("- **Lo que no se hace")[0]
    assert "Vercel" in exterior
    fila = next(x for x in _leer("inventario-activos.md").splitlines() if x.startswith("| Vercel |"))
    assert "ningún secreto ni dato personal" not in fila and "IP" in fila


def test_los_usos_de_la_clave_de_actividad_se_ven_en_claves_runbook_y_mapa():
    cookies = (RAIZ / "apps/shared/turnos_sesion/cookies.py").read_text(encoding="utf-8")
    # los otros tres usos de la clave
    assert "dispositivo_conocido" in cookies and "sesion_invitacion" in cookies and "sesion_recuperacion" in cookies
    assert "VIDA_DISPOSITIVO_SEG = 90 * 24 * 3600" in cookies and "def huella_credencial" in cookies
    fila = next(x for x in _leer("claves.md").splitlines() if x.startswith("| `SESION_ACTIVIDAD_CLAVE`"))
    for dato in (
        "cookie de actividad",
        "dash_dispositivo",
        "adm_dispositivo",
        "invitación canjeada",
        "huella_credencial",
        "Cuatro usos",
        "sesion_recuperacion",
        "__Host-dash_recuperacion",
        "sin cifrar",
    ):
        assert dato in fila, dato
    assert "cambiar también las contraseñas" in fila
    runbook = _leer("runbook-incidentes.md")
    assert "SESION_ACTIVIDAD_CLAVE" in runbook and "cambiar las contraseñas" in runbook
    assert "__Host-dash_recuperacion" in runbook and "sin cifrar" in runbook
    mapa = _leer("mapa-datos.md")
    assert "__Host-dash_recuperacion" in mapa and "no cifrados" in mapa
    assert "`dash_dispositivo`" in mapa and "90 días en el navegador" in mapa


def test_las_amenazas_del_login_reflejan_los_controles_de_rutas_auth():
    rutas = (RAIZ / "apps/shared/turnos_sesion/rutas_auth.py").read_text(encoding="utf-8")
    seccion = _leer("modelo-amenazas.md").split("## 2.")[0]
    for control in ("por_cuenta_mfa", "por_email_distribuido", "ritmo_email", "por_carril"):
        assert f"{control}:" in rutas, control  # el control sigue existiendo en el código
        assert f"`{control}`" in seccion, control
    assert "/64" in rutas and "/64" in seccion
    assert "LimitadorIntentos(5, 900)" in rutas and "5 en 15 minutos" in seccion
    assert "LimitadorIntentos(20, 900)" in rutas and "20 fallos en 15 minutos" in seccion
    assert "Riesgo residual aceptado" in seccion and "429" in seccion
    assert "puede recibir 429" in rutas  # el propio módulo declara el límite


def test_la_regla_de_borde_combinada_esta_en_deploy_y_prevista_en_la_documentacion():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    seccion = deploy[deploy.index("### Rate limiting sobre los endpoints públicos") :].split("\n### ")[0]
    for dato in (
        "una sola regla",
        "una regla combinada",
        "100 pedidos en 10 segundos",
        'http.host eq "reservas-api.agendemos.ar"',
        'http.host in {"api.agendemos.ar" "admin-api.agendemos.ar"}',
        'starts_with(http.request.uri.path, "/auth/")',
        'http.host eq "bot.agendemos.ar"',
        'starts_with(http.request.uri.path, "/api/bot/telegram/")',
        "No cubre",
    ):
        assert dato in seccion, dato
    # Las rutas de la expresión existen en el código.
    assert "/api/bot/telegram/{webhook_key}" in (RAIZ / "apps/bot/turnos_bot/webhook.py").read_text(encoding="utf-8")
    assert 'APIRouter(prefix="/auth"' in (RAIZ / "apps/shared/turnos_sesion/rutas_auth.py").read_text(encoding="utf-8")
    previsto = "todavía no"
    amenazas = _leer("modelo-amenazas.md")
    fila = next(x for x in amenazas.splitlines() if x.startswith("| D | Inundar el webhook"))
    assert "combinada" in fila and "prevista en el deploy" in fila and "Rate limiting en Cloudflare;" not in fila
    limite = next(x for x in _leer("diagrama.md").splitlines() if x.startswith("| Internet a Cloudflare"))
    assert "combinada" in limite and "todavía no existe" in limite and "a confirmar según" not in limite
    cloudflare = next(x for x in _leer("inventario-activos.md").splitlines() if x.startswith("| Cloudflare |"))
    assert "combinada" in cloudflare and previsto in cloudflare
    ataque = _leer("runbook-incidentes.md").split("regla combinada de rate limiting")[1][:300]
    assert "no está cubierta" in ataque
    assert "Regla de rate limiting del borde todavía no creada" in amenazas
    assert "sin confirmar" not in amenazas and "a confirmar según el plan" not in deploy


def test_los_topes_del_panel_que_declara_la_documentacion_son_los_que_tiene_el_codigo():
    app = (RAIZ / "apps/dashboard-backend/dashboard_backend/app.py").read_text(encoding="utf-8")
    topes = set(re.findall(r"app\.state\.(limite_\w+|limites_\w+)\s*=", app))
    assert topes == {
        "limite_cuenta",
        "limite_cambio_email",
        "limite_confirmacion_email",
        "limite_recuperacion",
        "limites_invitacion",
    }, topes
    # el tope de pedidos de toda la API autenticada: por sesión en el guardia y por negocio al validar la pertenencia
    assert "app.state.tope_pedidos = TopePedidos(" in app and "contar_sesion(await identidad_actual(request))" in app
    panel = RAIZ / "apps/dashboard-backend/dashboard_backend"
    assert "contar_negocio(" in (panel / "dependencias.py").read_text(encoding="utf-8")
    modulo = (panel / "tope_pedidos.py").read_text(encoding="utf-8")
    comun = (RAIZ / "apps/shared/turnos_http/tope_pedidos.py").read_text(encoding="utf-8")
    assert "LIMITE_SESION_DEFECTO = 300" in comun and "LIMITE_NEGOCIO_DEFECTO = 900" in modulo
    assert "VENTANA_SEG = 60" in comun and "LimitadorIntentos(" in comun
    assert (
        "class TopePedidos(TopePorSesion[IdentidadDashboard]):" in modulo
        and "LimitadorIntentos(por_negocio, VENTANA_SEG" in modulo
    )
    administracion = RAIZ / "apps/admin-backend/admin_backend"
    assert "app.state.tope_pedidos = TopePorSesion(" in (administracion / "app.py").read_text(encoding="utf-8")
    assert "LIMITE_SESION_DEFECTO" in (administracion / "config.py").read_text(encoding="utf-8")
    fila = next(x for x in _leer("modelo-amenazas.md").splitlines() if x.startswith("| D | Un negocio consume"))
    assert "La API de administración tiene el suyo, solo por sesión (300 por minuto" in fila
    for texto in (
        "tope de pedidos por sesión y por negocio",
        "300 por minuto por sesión",
        "900 por negocio",
        "demasiados_pedidos",
        "invitaciones de staff",
        "cambio de email",
        "reautenticación",
        "no es por IP",
        "memoria del proceso",
    ):
        assert texto in fila, texto
    # además del tope general, ninguna ruta de datos usa un limitador propio, salvo estas (declaradas en la fila)
    con_tope = {"rutas_auth.py", "rutas_cuenta.py", "rutas_staff.py", "rutas_recuperacion.py"}
    rutas = sorted((RAIZ / "apps/dashboard-backend/dashboard_backend").glob("rutas_*.py"))
    assert len(rutas) >= 10, rutas
    patron = re.compile(r"LimitadorIntentos|\.intentar\(|limites?_invitacion|limitar_ip|state\.limite_")
    usan = {r.name for r in rutas if patron.search(r.read_text(encoding="utf-8"))}
    assert usan == con_tope, {
        "con tope no declarado": sorted(usan - con_tope),
        "declarado sin tope": sorted(con_tope - usan),
    }


def test_lo_que_depende_de_la_configuracion_de_cuentas_figura_como_previsto():
    assert "se **confirma el\n> día del deploy**" in _leer("inventario-activos.md")
    assert "**previsto**: se confirma el día del deploy" in _leer("claves.md").replace("\n> ", " ")


def test_el_mapa_no_dice_que_la_web_muestra_extra_data():
    consultas = (RAIZ / "apps/web-backend/web_backend/consultas_datos.py").read_text(encoding="utf-8")
    sql = consultas[consultas.index("SQL_DATOS_PROPIOS") :].split('"""')[1]
    assert "extra_data" not in sql  # la web no lo lee
    fila = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Campos libres de la ficha"))
    assert "no lo muestra" in fila and "lo muestra a la persona" not in fila
    assert "no es un acceso completo por sí solo" in _leer("derechos-titulares.md").lower()


def test_la_retencion_de_sesiones_web_y_avisos_coincide_con_las_migraciones():
    migraciones = {r.name: r.read_text(encoding="utf-8") for r in (RAIZ / "supabase/migrations").glob("*.sql")}
    poda = migraciones["20260103005440_poda_sesiones_web.sql"]
    borrado = re.search(r"delete\s+from\s+public\.sesiones_web[^;]*;", poda, re.I | re.S)
    assert borrado is not None
    for condicion in (
        "x.revocada_at < now() - interval '24 hours'",
        "x.expira_at < now() - interval '24 hours'",
        "x.ultimo_uso_at < now() - interval '14 days' - interval '24 hours'",
        "x.created_at < now() - interval '30 days' - interval '24 hours'",
    ):
        assert condicion in borrado.group(0), condicion
    # la última definición de la poda es la que vale: tiene que seguir borrando las sesiones
    ultima = [
        n for n in sorted(migraciones) if "function public.podar_datos_web_vencidos()\nreturns" in migraciones[n]
    ][-1]
    assert "delete from public.sesiones_web" in migraciones[ultima], ultima
    fila = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Sesión de la web"))
    assert "se borra 24 horas después de dejar de valer" in fila and "no es la retención" in fila
    outbox = migraciones["20260103002800_notification_outbox.sql"]
    prune = outbox[outbox.index("create function public.prune_notification_outbox") :]
    assert "o.status <> 'pending'" in prune and "o.processed_at < now()" in prune and "default 30" in prune
    fila = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Avisos pendientes y enviados"))
    assert "no pendientes" in fila and "processed_at" in fila and "Las pendientes no tienen plazo" in fila


def test_la_recuperacion_de_contrasena_esta_en_diagrama_amenazas_y_mapa():
    rutas = (RAIZ / "apps/dashboard-backend/dashboard_backend/rutas_recuperacion.py").read_text(encoding="utf-8")
    assert 'prefix="/auth/recuperar"' in rutas.replace(" ", "") or "/auth/recuperar" in rutas
    auditoria = (RAIZ / "apps/dashboard-backend/dashboard_backend/auditoria_auth.py").read_text(encoding="utf-8")
    assert 'AUDIT_CONTRASENA_RECUPERADA = "auth_password_recovered"' in auditoria
    assert "AUDIT_CONTRASENA_RECUPERADA" in rutas
    entradas = _leer("diagrama.md")
    fila = next(x for x in entradas.splitlines() if x.startswith("| Recuperar la contraseña del panel"))
    for dato in (
        "POST /auth/recuperar",
        "/auth/recuperar/confirmar",
        "Turnstile",
        "IP y por email",
        "un solo uso",
        "TOTP",
    ):
        assert dato in fila, dato
    amenazas = _leer("modelo-amenazas.md")
    seccion = amenazas[amenazas.index("## 1.") : amenazas.index("## 2.")]
    for dato in ("un solo uso", "TOTP", "cierran todas las sesiones", "aviso por email", "auth_password_recovered"):
        assert dato in seccion, dato
    mapa = _leer("mapa-datos.md")
    resend = next(x for x in mapa.splitlines() if x.startswith("| Email, contraseña (hash), factores TOTP"))
    assert "enlace de recuperación" in resend and "contraseña cambiada" in resend


def test_la_purga_solo_elimina_las_cuentas_que_no_comparte_con_otro_negocio():
    migracion = (RAIZ / "supabase/migrations/20260103005430_purga_cuentas_compartidas.sql").read_text(encoding="utf-8")
    assert "otra fila de tenant_users" in migracion
    mapa = _leer("mapa-datos.md")
    fila = next(x for x in mapa.splitlines() if x.startswith("| Email, contraseña (hash), factores TOTP"))
    assert "solo las cuentas que no pertenecen a otro negocio" in fila
    assert "cuentas no compartidas" in _leer("diagrama.md")


def test_pgtap_branch_protection_y_backup_de_supabase_se_declaran_como_son():
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "if: needs.cambios.outputs.db == 'true'" in ci.split("aislamiento-rls:")[1].split("steps:")[0]
    amenazas = _leer("modelo-amenazas.md")
    fila = next(x for x in amenazas.splitlines() if x.startswith("| I | Un negocio lee los clientes de otro"))
    assert "cuando la PR toca la base, Python o los tests" in fila and "cada PR del CI" not in fila
    assert "se cumplen por proceso" in fila and "riesgo aceptado" in fila and "a confirmar" not in fila
    assert "Protección de `main` incompleta" in amenazas
    assert "**Protección de `main`**" in (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "cuando la PR toca la base, Python o los tests" in _leer("diagrama.md")
    assert "pgTAP en cada cambio" not in _leer("diagrama.md")
    fila_d = next(x for x in amenazas.splitlines() if x.startswith("| D | Perder la clave privada o el bucket"))
    assert "**previsto**" in fila_d and "hoy el plan es Free" in fila_d
    mapa = _leer("mapa-datos.md")
    backup = next(x for x in mapa.splitlines() if x.startswith("| Backup de Supabase"))
    assert "**Previsto**" in backup and "plan Pro" in backup
    assert "Free hasta antes del piloto" in _leer("inventario-activos.md")


def test_los_avisos_de_turnos_al_negocio_salen_solo_por_email_a_la_invitacion_pendiente_tambien():
    procesador = (RAIZ / "apps/enviador/enviador_app/procesador.py").read_text(encoding="utf-8")
    assert "una del negocio, al\npersonal que el negocio configuró (email)" in procesador
    migracion = RAIZ / "supabase/migrations/20260103004000_destinatarios_del_negocio.sql"
    if not migracion.exists():
        migracion = next((RAIZ / "supabase/migrations").glob("20260103004000*.sql"))
    assert "coalesce(au.email::text, tu.pending_invite_email)" in migracion.read_text(encoding="utf-8")
    mapa = _leer("mapa-datos.md")
    turnos = next(x for x in mapa.splitlines() if x.startswith("| Turnos (servicio"))
    assert "en el aviso al **negocio**, solo Resend, por email" in turnos and "al **cliente**" in turnos
    pendiente = next(x for x in mapa.splitlines() if x.startswith("| Email y nombre de una invitación pendiente"))
    assert "avisos de turnos del negocio" in pendiente and "pending_invite_email" in pendiente
    cuenta = next(x for x in mapa.splitlines() if x.startswith("| Email, contraseña (hash), factores TOTP"))
    assert "avisos de turnos del negocio" in cuenta and "servicio, profesional y horario" in cuenta


def test_el_aviso_al_cliente_de_una_accion_del_bot_no_va_por_telegram_si_hay_email_verificado():
    migracion = (RAIZ / "supabase/migrations/20260103004930_origen_del_aviso.sql").read_text(encoding="utf-8")
    assert "o.origen = 'bot' and cc.canal = 'telegram'" in migracion and "e.canal = 'email'" in migracion
    turnos = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Turnos (servicio"))
    assert "salvo" in turnos and "desde el bot" in turnos and "llega solo por email" in turnos
    assert "si no tiene email verificado, le llega por Telegram" in turnos


def test_web_reservas_se_describe_con_los_privilegios_que_tiene_el_inventario():
    inventario = (RAIZ / "supabase/inventario_privilegios.txt").read_text(encoding="utf-8").splitlines()
    web = [x for x in inventario if x.startswith("web_reservas |")]
    assert any("NOBYPASSRLS" in x for x in web)
    assert "web_reservas | tabla | public.bookings | INSERT,SELECT,UPDATE" in inventario
    tablas = {x.split("|")[2].strip() for x in web if x.split("|")[1].strip() in ("tabla", "columnas")}
    assert not tablas & {"public.tenant_users", "public.audit_log"}
    assert "web_reservas | columnas | public.tenants | SELECT(id,name,settings)" in inventario
    assert any("write_audit_log" in x for x in web if "| funcion |" in x)
    fila = next(x for x in _leer("modelo-amenazas.md").splitlines() if x.startswith("| E | Escalar de cliente final"))
    assert "solo ejecuta funciones acotadas" not in fila
    for dato in ("privilegios directos acotados por tabla y por columna", "`bookings`", "FORCE RLS", "write_audit_log"):
        assert dato in fila, dato
    assert "`id`, `name` y `settings`" in fila


def test_el_tope_global_de_pedidos_de_codigo_es_un_seudonimo_que_poda_el_job_con_su_plazo():
    migracion = (RAIZ / "supabase/migrations/20260103004570_pedidos_codigo_web_global.sql").read_text(encoding="utf-8")
    assert (
        "email_hash text not null" in migracion and "tenant_id" not in migracion.split("create table")[1].split(");")[0]
    )
    proceso = (RAIZ / "apps/jobs/jobs_vencimiento/proceso.py").read_text(encoding="utf-8")
    assert "select public.podar_pedidos_codigo_web_global()" in proceso
    mapa = _leer("mapa-datos.md")
    fila = next(x for x in mapa.splitlines() if x.startswith("| Hash de email e IP en topes anti-abuso"))
    for dato in ("`email_hash`", "seudónimo", "`pedidos_codigo_web_global`", "60 minutos", "15 minutos"):
        assert dato in fila, dato
    cobertura = next(x for x in mapa.splitlines() if x.startswith("| `pedidos_codigo_web_global`"))
    for dato in ("seudónimo", "job de vencimiento", "60 minutos", "15 minutos"):
        assert dato in cobertura, dato
    assert "sin plazo" not in fila + cobertura and "solo conteos" not in mapa


def test_deploy_no_repite_la_verificacion_de_la_regla_de_borde_y_architecture_no_promete_proteger_main():
    deploy = (RAIZ / "docs/deploy.md").read_text(encoding="utf-8")
    assert "Cada regla creada se verifica" not in deploy
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "Protección de `main` cuando existan los checks de CI" not in arquitectura


def test_la_poda_de_mensajes_entrantes_la_ejecuta_el_job_de_purga_y_los_documentos_dicen_el_plazo():
    migracion = (RAIZ / "supabase/migrations/20260101000500_platform_funcs_b.sql").read_text(encoding="utf-8")
    assert "create function public.prune_inbound_messages()" in migracion and "interval '7 days'" in migracion
    cascada = (RAIZ / "platform/packages/platform_admin/platform_admin/purga.py").read_text(encoding="utf-8")
    assert '_SQL_PODAR = "select public.prune_inbound_messages()"' in cascada and "fetchval(_SQL_PODAR)" in cascada
    assert "await purgar_tenants_vencidos(" in (RAIZ / "apps/jobs/jobs_purga/proceso.py").read_text(encoding="utf-8")
    mapa = _leer("mapa-datos.md")
    fila = next(x for x in mapa.splitlines() if x.startswith("| Mensajes ya procesados (`inbound_messages`)"))
    cobertura = next(x for x in mapa.splitlines() if x.startswith("| `inbound_messages` |"))
    for texto in (fila, cobertura):
        assert "Cron Job de purga diaria" in texto and "más de 7 días" in texto and "sin plazo" not in texto
    assert "`jobs_purga`" in fila and "hasta 8 días" in fila and "24 horas" in fila
    restaurar = (RAIZ / "docs/restaurar-backup.md").read_text(encoding="utf-8")
    assert "de más de 7 días" in restaurar and "`prune_inbound_messages`" in restaurar
    assert "`prune_inbound_messages()`" in (RAIZ / "apps/jobs/jobs_purga/README.md").read_text(encoding="utf-8")


def _lineas_de_seguridad() -> list[tuple[str, int, str]]:
    return [
        (ruta.name, n, linea)
        for ruta in sorted((RAIZ / "docs" / "seguridad").glob("*.md"))
        for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1)
    ]


def test_toda_mencion_al_backup_de_supabase_lo_declara_previsto():
    for nombre, n, linea in _lineas_de_seguridad():
        minuscula = linea.lower()
        if "backup de supabase" in minuscula or "backups caducan" in minuscula or "(7 y 30 días)" in minuscula:
            assert "previst" in minuscula or "no existe" in minuscula, f"{nombre}:{n}: {linea[:120]}"
        assert "7 y 30 días" not in minuscula, f"{nombre}:{n}"


def test_el_vault_y_los_backups_dicen_lo_mismo_en_todas_las_filas():
    mapa = _leer("mapa-datos.md")
    credenciales = next(x for x in mapa.splitlines() if x.startswith("| Credenciales de integraciones"))
    assert "No salen en ningún backup" not in mapa and "No salen en ningún backup" not in credenciales
    assert "backup externo a R2" in credenciales and "previsto" in credenciales and "Vault" in credenciales
    supabase = next(x for x in mapa.splitlines() if x.startswith("| Backup de Supabase"))
    assert "Vault, cifrado por Supabase" in supabase and "Previsto" in supabase
    externo = next(x for x in mapa.splitlines() if x.startswith("| Backup externo nocturno"))
    assert "excepto el esquema `vault`" in externo
    script = (RAIZ / ".github" / "scripts" / "backup-base.sh").read_text(encoding="utf-8")
    assert "--exclude-schema=vault" in script  # el volcado externo lo excluye
    assert "esquema `vault` no sale en el backup externo" in _leer("inventario-activos.md")
    assert "`public` y de `auth`, sin el esquema `vault`" in (RAIZ / "docs" / "restaurar-backup.md").read_text(
        encoding="utf-8"
    )


def test_la_vuelta_de_oauth_de_google_se_atribuye_a_la_pagina_y_a_la_api():
    rutas = (RAIZ / "apps/dashboard-backend/dashboard_backend/rutas_calendar.py").read_text(encoding="utf-8")
    assert "POST /calendar/callback" in rutas and "GET    /calendar/callback" in rutas
    assert "consume_oauth_state_nonce" in rutas and "Origin" in rutas
    app = (RAIZ / "apps/dashboard-frontend/src/App.tsx").read_text(encoding="utf-8")
    assert 'path="calendar/callback"' in app
    diagrama = _leer("diagrama.md")
    pagina = next(x for x in diagrama.splitlines() if x.startswith("| Vuelta de OAuth de Google (la página)"))
    assert "dashboard-frontend" in pagina and "Vercel" in pagina and "`code` y `state`" in pagina
    api = next(x for x in diagrama.splitlines() if x.startswith("| Vuelta de OAuth de Google (la API)"))
    for dato in ("POST api.agendemos.ar/calendar/callback", "turnos-dashboard-backend", "Origin", "nonce", "negocio"):
        assert dato in api, dato
    assert (
        "| Vuelta de OAuth de Google | `app.agendemos.ar/calendar/callback` | `turnos-dashboard-backend`"
        not in diagrama
    )
    bloque = re.findall(r"```mermaid\n(.*?)```", diagrama, re.S)[0]
    assert re.search(r"gcal -->\|[^|]*vuelta de OAuth[^|]*\| feDash", bloque)
    assert re.search(r"feDash -->\|[^|]*POST /calendar/callback[^|]*\| cf", bloque)
    vercel = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Registros de acceso de Vercel"))
    assert "/calendar/callback" in vercel and "`code`" in vercel and "`state`" in vercel and "a completar" in vercel


def test_la_regla_de_waf_del_bot_prevista_en_deploy_esta_en_diagrama_amenazas_e_inventario():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "Regla de WAF para el bot" in deploy
    for red in ("149.154.160.0/20", "91.108.4.0/22"):
        assert red in deploy
    amenazas = next(
        x for x in _leer("modelo-amenazas.md").splitlines() if x.startswith("| S | Enviar un update falso al webhook")
    )
    for dato in ("Previsto para el deploy", "todavía no existe", "149.154.160.0/20", "91.108.4.0/22", "/health"):
        assert dato in amenazas, dato
    diagrama = _leer("diagrama.md")
    limite = next(x for x in diagrama.splitlines() if x.startswith("| Internet a Cloudflare"))
    assert "regla de WAF para `bot.`" in limite and "Previsto, todavía no existe" in limite
    webhook = next(x for x in diagrama.splitlines() if x.startswith("| Webhook de Telegram"))
    assert "prevista para el deploy" in webhook
    cloudflare = next(x for x in _leer("inventario-activos.md").splitlines() if x.startswith("| Cloudflare |"))
    assert "regla de WAF para el webhook del bot (prevista para el deploy" in cloudflare


def test_las_cuentas_en_varios_negocios_se_describen_como_las_migraciones_y_el_codigo():
    pendiente = (RAIZ / "supabase/migrations/20260103005480_pertenencia_pendiente_sin_efectos.sql").read_text(
        encoding="utf-8"
    )
    assert "tu.is_active and tu.aceptada_at is not null" in pendiente
    rutas = (RAIZ / "apps/dashboard-backend/dashboard_backend/rutas_auth.py").read_text(encoding="utf-8")
    assert "/auth/negocios/{tenant_id}/entrar" in rutas and "/auth/invitaciones/{tenant_user_id}/aceptar" in rutas
    assert 'CABECERA_NEGOCIO = "X-Negocio-Id"' in (
        RAIZ / "platform/packages/platform_auth/platform_auth/sesion.py"
    ).read_text(encoding="utf-8")
    assert "__Host-dash_invitacion" in rutas
    reset = (RAIZ / "docs" / "reset-totp-owner.md").read_text(encoding="utf-8")
    assert "account_totp_reset" in reset and "cuenta" in reset
    mapa = _leer("mapa-datos.md")
    nombre = next(x for x in mapa.splitlines() if x.startswith("| Nombre del owner y del staff"))
    assert "`tenant_users.display_name`" in nombre and "en cada negocio" in nombre
    invitacion = next(x for x in mapa.splitlines() if x.startswith("| Email y nombre de una invitación pendiente"))
    assert "`aceptada_at`" in invitacion and "sin avisos" in invitacion and "/invitaciones/{id}" in invitacion
    cookie = next(x for x in mapa.splitlines() if x.startswith("| Sesión de invitación pendiente"))
    assert "__Host-dash_invitacion" in cookie and "no cifrados" in cookie
    amenazas = _leer("modelo-amenazas.md")
    for dato in (
        "X-Negocio-Id",
        "account_totp_reset",
        "Toda invitación nace pendiente",
        "de cada negocio activo",
    ):
        assert dato in amenazas, dato
    assert "no revoca el permiso en Google mientras la persona tenga Calendar conectado en otro" in _leer("claves.md")


def test_architecture_dice_que_la_poda_de_mensajes_entrantes_la_corre_el_job_de_purga():
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "En la misma corrida borra las filas de `inbound_messages`" not in arquitectura
    assert "el job todavía no la llama" not in arquitectura
    seccion = arquitectura.split("### 5.4.1 Jobs programados")[1].split("**Segundo Cron Job")[0]
    for dato in ("`prune_inbound_messages`", "haya o no negocios para purgar", "`mensajes_podados`"):
        assert dato in seccion, dato


MARCA_BACKUP_EXTERNO = "el workflow del backup externo está deshabilitado"


def test_el_backup_externo_se_da_por_previsto_donde_deploy_dice_que_esta_deshabilitado():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "**Estado actual: el workflow está deshabilitado**" in deploy and "no hay ninguna copia externa" in deploy
    for nombre in (
        "mapa-datos.md",
        "modelo-amenazas.md",
        "inventario-activos.md",
        "plazos-correccion.md",
        "claves.md",
        "runbook-incidentes.md",
        "diagrama.md",
    ):
        assert "previst" in _leer(nombre).lower(), nombre
    for nombre, comienzo in (
        ("mapa-datos.md", "| Backup externo nocturno"),
        ("inventario-activos.md", "| Cloudflare R2"),
        ("plazos-correccion.md", "| Backup externo"),
    ):
        fila = next(x for x in _leer(nombre).splitlines() if x.startswith(comienzo))
        assert MARCA_BACKUP_EXTERNO in fila and "previst" in fila, nombre
    amenazas = _leer("modelo-amenazas.md")
    seccion = amenazas[amenazas.index("## 7.") : amenazas.index("## 8.")]
    assert (
        "**Estado: previsto, hoy no existe ningún backup.**" in seccion and MARCA_BACKUP_EXTERNO.capitalize() in seccion
    )
    assert "Riesgo abierto: ante una base dañada o borrada no hay de dónde restaurar" in seccion
    assert "**Hoy no existe ningún backup.**" in amenazas.split("## Riesgos aceptados")[1]
    runbook = next(
        x for x in _leer("runbook-incidentes.md").splitlines() if x.startswith("| 7 | **Restaurar un backup**")
    )
    assert "Hoy no hay ninguno que restaurar" in runbook and "Mientras tanto" in runbook and "apagar" in runbook
    diagrama = _leer("diagrama.md")
    assert "backup nocturno (previsto, workflow deshabilitado)" in diagrama and "(previsto, hoy no existe)" in diagrama


def test_ninguna_linea_da_por_activo_el_backup_externo():
    patron = re.compile(r"backup externo|backup nocturno|volcado|BACKUP_|\bR2\b", re.I)
    marcas = (
        "previst",
        "deshabilitado",
        "cuando exista",
        "cuando se habilite",
        "saldrá",
        "llevará",
        "incluirá",
        "guardará",
        "descifrará",
        "hoy no",
        "riesgo",
        "control pendiente",
        "se cargan",
    )
    for nombre, n, linea in _lineas_de_seguridad():
        if patron.search(linea) and not linea.startswith("#"):
            assert any(m in linea.lower() for m in marcas), f"{nombre}:{n}: {linea[:140]}"


def test_la_data_api_de_supabase_es_una_entrada_o_un_control_a_verificar():
    config = (RAIZ / "supabase" / "config.toml").read_text(encoding="utf-8")
    assert 'schemas = ["public", "graphql_public"]' in config
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "no tienen ningún privilegio** sobre `public`" in deploy and "/rest/v1/tenants?select=id" in deploy
    inventario = (RAIZ / "supabase" / "inventario_privilegios.txt").read_text(encoding="utf-8").splitlines()
    assert not [x for x in inventario if x.startswith(("anon |", "authenticated |")) and "atributos" not in x]
    diagrama = _leer("diagrama.md")
    entrada = next(x for x in diagrama.splitlines() if x.startswith("| Data API de Supabase"))
    for dato in ("rest/v1", "graphql/v1", "ningún privilegio", "a verificar el día del deploy", "42501"):
        assert dato in entrada, dato
    bloque = re.findall(r"```mermaid\n(.*?)```", diagrama, re.S)[0]
    assert re.search(r"atacante -\.->\|[^|]*Data API[^|]*\| pg", bloque)
    limite = next(x for x in diagrama.splitlines() if x.startswith("| Internet a Supabase"))
    assert "Data API" in limite and "a verificar en el deploy" in limite


def test_la_rectificacion_la_hace_el_negocio_y_no_el_administrador_de_plataforma():
    inventario = (RAIZ / "supabase" / "inventario_privilegios.txt").read_text(encoding="utf-8").splitlines()
    assert not [x for x in inventario if x.startswith("platform_admin |") and "end_customers" in x]
    assert "platform_admin_readonly | tabla | public.end_customers | SELECT" in inventario
    assert '@router.patch("/{cliente_id}"' in (
        RAIZ / "apps/dashboard-backend/dashboard_backend/rutas_clientes.py"
    ).read_text(encoding="utf-8")
    derechos = _leer("derechos-titulares.md")
    paso = derechos[derechos.index("**Rectificación o actualización:**") :].split("- **Supresión:**")[0]
    for dato in (
        "el negocio, desde su panel",
        "PATCH /clientes/{id}",
        "platform_admin",
        "5 días hábiles",
        "asesor legal",
    ):
        assert dato in paso, dato


def test_el_segundo_factor_de_las_cuentas_de_proveedores_es_previsto_y_deploy_tiene_su_paso():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "**Cuentas de los proveedores**" in deploy
    paso = deploy[deploy.index("**Cuentas de los proveedores**") :].split("**Backup externo**")[0]
    for proveedor in (
        "Render",
        "Vercel",
        "Cloudflare",
        "Supabase",
        "GitHub",
        "Resend",
        "Sentry",
        "UptimeRobot",
        "Google Cloud",
    ):
        assert proveedor in paso, proveedor
    assert "Segundo factor activado y comprobado" in paso
    diagrama = _leer("diagrama.md").replace("\n", " ")
    assert "el segundo factor en cada una es **previsto**" in diagrama and "Cuentas de los proveedores" in diagrama
    assert "accesibles solo con la cuenta de Franco con segundo factor." not in diagrama
    claves = _leer("claves.md")
    assert "segundo factor previsto en todas (a confirmar en el deploy)" in claves
    for nombre in ("claves.md", "inventario-activos.md"):
        assert "previsto" in _leer(nombre).replace("\n> ", " ")


def test_los_avisos_fallidos_al_negocio_no_se_registran_y_el_negocio_no_ve_el_registro():
    procesador = (RAIZ / "apps/enviador/enviador_app/procesador.py").read_text(encoding="utf-8")
    assert "SinRegistro() if cliente is None else" in procesador
    assert "un aviso al negocio no tiene ficha y no\n        registra" in procesador
    asegura = [
        p
        for p in (RAIZ / "apps/dashboard-backend/dashboard_backend").glob("*.py")
        if "from public.notifications_log" in p.read_text(encoding="utf-8")
    ]
    assert asegura == []  # el panel del negocio no lee el registro
    notificaciones = (RAIZ / "platform/packages/platform_admin/platform_admin/notificaciones.py").read_text(
        encoding="utf-8"
    )
    assert "from public.notifications_log" in notificaciones  # lo lee el administrador de plataforma
    amenazas = _leer("modelo-amenazas.md")
    fila = next(x for x in amenazas.splitlines() if x.startswith("| R | Un aviso que no sale"))
    for dato in ("Solo para los avisos al cliente", "administrador de plataforma", "SinRegistro", "Riesgo abierto"):
        assert dato in fila, dato
    assert "Fila `failed` visible en el panel;" not in amenazas
    assert "**Los avisos fallidos al negocio no se registran.**" in amenazas.split("## Riesgos aceptados")[1]
    mapa = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Registro de notificaciones"))
    assert "hoy el negocio no lo ve desde su panel" in mapa and "solo avisos al cliente" in mapa


def test_la_cabecera_de_origen_es_codigo_pero_su_regla_de_cloudflare_es_del_deploy():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "Regla en Cloudflare (Rules > Transform Rules > Modify Request Header" in deploy
    assert "MiddlewareOrigenVerificado" in "".join(
        p.read_text(encoding="utf-8")
        for p in (RAIZ / "apps/shared").rglob("*.py")
        if "tests" not in p.relative_to(RAIZ).parts
    )
    fila = next(x for x in _leer("diagrama.md").splitlines() if x.startswith("| Cloudflare a Render"))
    assert "se hacen en el deploy" in fila and "checklist" in fila


def test_la_lista_de_espera_y_el_cambio_de_email_estan_documentados_contra_el_codigo():
    """Cada tabla y flujo nuevo debe figurar con lo que el código hace hoy."""
    migracion = (RAIZ / "supabase/migrations/20260103005500_lista_espera_y_avisos_de_hueco.sql").read_text(
        encoding="utf-8"
    )
    assert "podar_lista_espera_vencida" in migracion
    assert "token_hash" in migracion
    mapa = (RAIZ / "docs/seguridad/mapa-datos.md").read_text(encoding="utf-8")
    for tabla in ("lista_espera", "avisos_hueco"):
        fila = next(linea for linea in mapa.splitlines() if linea.startswith(f"| `{tabla}` | Sí"))
        assert "anonimiz" in fila.lower()
    amenazas = (RAIZ / "docs/seguridad/modelo-amenazas.md").read_text(encoding="utf-8")
    assert "mis-datos/email/codigos" in amenazas
    assert "email_no_disponible" in amenazas
    rutas = (RAIZ / "apps/web-backend/web_backend/rutas_datos.py").read_text(encoding="utf-8")
    assert "email_no_disponible" in rutas


def test_las_comprobaciones_de_https_usan_get_porque_health_no_acepta_head():
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    seccion = deploy.split("### Cloudflare: HTTPS y TLS", 1)[1].split("\n### ", 1)[0]
    pedidos = [x for x in seccion.splitlines() if x.startswith("- `curl")]
    assert len(pedidos) == 3
    assert all("-w '%{http_code}" in x and "-sI" not in x for x in pedidos)


def test_ningun_documento_manda_restaurar_datos_reales_en_una_maquina_local():
    for ruta in ("docs/seguridad/mapa-datos.md", "docs/restaurar-backup.md", "docs/deploy.md"):
        texto = (RAIZ / ruta).read_text(encoding="utf-8")
        for viejo in ("restaurado en una máquina de trabajo", "y el volcado sin cifrar.", "o una local"):
            assert viejo not in texto, f"{ruta}: {viejo}"


def test_ningun_documento_contradice_el_bloqueo_de_borrado_de_los_backups():
    restaurar = (RAIZ / "docs/restaurar-backup.md").read_text(encoding="utf-8")
    fila = next(x for x in restaurar.splitlines() if x.startswith("| Backup externo (R2)"))
    assert "No se puede borrar un objeto antes de que venza el bloqueo" in fila
    for nombre in ("inventario-activos.md", "modelo-amenazas.md", "claves.md", "mapa-datos.md"):
        texto = _leer(nombre)
        for viejo in ("Control pendiente: bucket lock", "puede escribir y borrar en él", "se puede borrar un objeto"):
            assert viejo not in texto, f"{nombre}: {viejo}"
    deploy = (RAIZ / "docs/deploy.md").read_text(encoding="utf-8")
    checklist = deploy.split("**Backup externo**", 1)[1].split("## Primer deploy", 1)[0]
    paso = deploy.split("16. **Backup externo", 1)[1].split("\n## ", 1)[0]
    assert "Bucket lock" in checklist and "bloqueo" in paso
    mapa = next(x for x in _leer("mapa-datos.md").splitlines() if x.startswith("| Backup externo nocturno"))
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    backups = next(x for x in arquitectura.splitlines() if x.startswith("- **Backups**"))
    for texto in (fila, mapa, backups):
        assert "30 días" in texto
        assert "bloqueo" in texto or "bucket lock" in texto


def test_las_claves_de_resend_nombran_los_mismos_servicios_que_render_yaml():
    blueprint = yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))
    declaran = {s["name"] for s in blueprint["services"] if any(v["key"] == "RESEND_API_KEY" for v in s["envVars"])}
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    seccion = deploy.split("#### Claves de Resend: solo de envío", 1)[1].split("\n### ", 1)[0]
    checklist = deploy.split("**Email (Resend)**", 1)[1].split("**Bot de Telegram**", 1)[0]
    rotacion = next(x for x in deploy.splitlines() if x.startswith("| `RESEND_API_KEY` de "))
    for texto in (seccion, checklist, rotacion.split("|")[1]):
        assert set(re.findall(r"`(turnos-[a-z-]+)`", texto)) == declaran
    assert "SMTP de Supabase" in seccion


def _primeras_celdas(titulo: str) -> list[str]:
    """La primera celda de cada fila de la tabla que sigue a ese título."""
    seccion = re.split(r"\n##+ ", _leer("modelo-amenazas.md").split(f"{titulo}\n")[1])[0]
    filas = [x for x in seccion.splitlines() if x.startswith("| ")]
    return [x.split("|")[1].strip() for x in filas[1:]]


_ACEPTADOS = (
    "Al conectar Google Calendar por primera vez",
    "La invitación enviada a un email anterior",
    "Quien ya pasó sus turnos a otra persona",
    "A quien fue dado de baja",
    "Las claves de servicio",
    "El captcha de Cloudflare",
    "La búsqueda de clientes",
    "Pedidos de código",
)
_SIN_RATIFICAR = (
    "Al reenviar la invitación de un owner",
    "El convertidor de logos",
    "La limpieza diaria de Google Calendar",
    "Reactivar a alguien",
    "El envío de la invitación de Supabase",
    "Conexiones de Google Calendar anteriores",
)


def test_cada_riesgo_aceptado_y_cada_limite_sin_ratificar_esta_en_su_tabla_y_solo_ahi():
    for titulo, esperadas in (
        ("### Aceptados por el dueño del producto", _ACEPTADOS),
        ("## Límites conocidos sin ratificar por el dueño", _SIN_RATIFICAR),
    ):
        celdas = _primeras_celdas(titulo)
        assert len(celdas) == len(esperadas), (titulo, celdas)
        for celda, principio in zip(celdas, esperadas, strict=True):
            assert celda.startswith(principio), (titulo, principio, celda)
    # La comprobación del teléfono no se aceptó como está.
    assert not any("comprobado un teléfono" in x for x in _primeras_celdas("### Aceptados por el dueño del producto"))


def test_las_decisiones_del_dueno_llevan_su_fecha_y_lo_no_ratificado_queda_aparte():
    texto = _leer("modelo-amenazas.md")
    aceptados = texto.split("### Aceptados por el dueño del producto\n")[1].split("\n## ")[0]
    filas = [x for x in aceptados.splitlines() if x.startswith("| ") and not x.startswith("| Riesgo |")]
    assert filas and all(re.search(r"\| [12]/1/2027 \|", x) for x in filas)
    codigos = next(x for x in filas if x.startswith("| Pedidos de código"))
    assert "sin un máximo" in codigos and "| 2/1/2027 | Cada 90 días |" in codigos
    assert "A confirmar por el dueño" not in texto
    limites = texto.split("\n## Límites conocidos sin ratificar por el dueño\n")[1]
    assert "1/1/2027" in limites and "todavía no los ratificó" in limites


# Cómo se nombra cada límite sin ratificar fuera de su tabla.
_TEMAS_SIN_RATIFICAR = {
    "reactivar mientras se confirma": r"justo (mientras se confirma|con la confirmación)",
    "envío de Supabase": r"envío falla|puede deducir|API de Auth caída|límite de envíos",
    "cuenta sobrante": r"cuenta .{0,40}sobra",
    "convertidor de logos": r"convertidor de logos|logo_ocupado",
    "limpieza diaria en dos pasos": r"decide y registra",
    "conexiones sin cuenta de Google": r"sin la cuenta de Google guardada",
}
_LO_DA_POR_ACEPTADO = (
    r"(?i)riesgos? (residual )?aceptad|límites? aceptad|el dueño (del producto )?lo aceptó"
    r"|aceptado por el dueño|\"Riesgos aceptados\"\)"
    r"|(?:^|[.:;(|] *)se aceptan?\b|se aceptan? (el|este|ese) (riesgo|límite)|se aceptan? (para|porque|como)"
)


def _bloques(texto):
    """Filas de tabla, ítems de lista y párrafos enteros, con sus líneas de continuación."""
    bloques = [""]
    for linea in texto.splitlines():
        recortada = linea.strip()
        if not recortada or re.match(r"([|#]|[-*] |\d+\. )", recortada):
            bloques.append("")
        bloques[-1] = f"{bloques[-1]} {recortada}".strip()
    return [b for b in bloques if b]


# El riesgo de la invitación al email anterior sí lo aceptó el dueño y se nombra en una fila que además habla de otros
# temas: se descuenta esa frase exacta, y cualquier otra aceptación en la fila sigue contando.
_ACEPTACION_LEGITIMA = "Queda, como riesgo aceptado, que la fila anterior la pueda aceptar"


def _dan_por_aceptado(texto, tema):
    return [
        b
        for b in _bloques(texto)
        if re.search(tema, b) and re.search(_LO_DA_POR_ACEPTADO, b.replace(_ACEPTACION_LEGITIMA, ""))
    ]


@pytest.mark.parametrize("tema", _TEMAS_SIN_RATIFICAR)
def test_ningun_texto_da_por_aceptado_un_limite_sin_ratificar(tema):
    for ruta in ("docs/seguridad/modelo-amenazas.md", "docs/deploy.md", "ARCHITECTURE.md"):
        texto = (RAIZ / ruta).read_text(encoding="utf-8")
        assert not _dan_por_aceptado(texto, _TEMAS_SIN_RATIFICAR[tema]), ruta


@pytest.mark.parametrize(
    "texto",
    [
        "| El convertidor de logos atiende de a uno | Demora. Se acepta. | Espera acotada |",
        "- El convertidor de logos atiende de a uno por proceso.\n  Es un riesgo aceptado.",
        "El convertidor de logos atiende de a uno.\nEl dueño lo aceptó.",
    ],
)
def test_la_aceptacion_se_busca_en_toda_la_fila_o_el_parrafo(texto):
    assert _dan_por_aceptado(texto, _TEMAS_SIN_RATIFICAR["convertidor de logos"])


# Los 15 minutos son la ventana del tope de códigos por email, no cuánto dura el bloqueo: se renueva mientras sigan
# los pedidos. Ningún texto puede prometer un máximo.
_PROMESA = (
    r"(como máximo|como mucho|a lo sumo|no más (de|que)|nunca más de|"
    r"más que ese rato|solo ese rato|ese rato|poco tiempo)"
)
_BLOQUEO = r"(bloque\w*|sin (poder )?(pedir|entrar|recibir|códigos))"
_PROMETE_UN_MAXIMO = rf"(?i){_BLOQUEO}[^.;]{{0,80}}?\b{_PROMESA}|\b{_PROMESA}[^.;]{{0,40}}?{_BLOQUEO}"


def _plano(texto):
    sin_marcas = (re.sub(r"^\s*#+ ?", "", linea).strip() for linea in texto.splitlines())
    return " ".join(sin_marcas)


def _textos_sobre_codigos():
    web = RAIZ / "apps" / "web-backend"
    yield from (RAIZ / nombre for nombre in ("ARCHITECTURE.md", "AGENTS.md", "README.md"))
    yield from sorted((RAIZ / "docs").rglob("*.md"))
    yield from (web / "README.md", web / ".env.example")
    yield from sorted((web / "web_backend").rglob("*.py"))


def test_ningun_texto_promete_un_maximo_para_el_bloqueo_por_pedidos_de_codigo():
    halladas = []
    for ruta in _textos_sobre_codigos():
        plano = _plano(ruta.read_text(encoding="utf-8"))
        halladas += [
            (ruta.relative_to(RAIZ).as_posix(), m.group(0))
            for m in re.finditer(_PROMETE_UN_MAXIMO, plano)
            if re.search(r"(?i)c[óo]dig|email|ajen", plano[max(0, m.start() - 300) : m.end() + 300])
        ]
    assert not halladas, halladas


@pytest.mark.parametrize(
    "texto",
    [
        "pide códigos a su nombre la bloquea como máximo 15 minutos, no una hora.",
        "# a nombre de otra persona la bloquea 15 minutos como máximo, no una hora.",
        "# una ventana más corta (bloqueo ajeno de 15 minutos como máximo; `acceso`).",
        "# nombre la deja sin poder pedir uno solo ese rato, no una hora.",
        "Pedir códigos a nombre de otra persona la bloquea poco tiempo.",
        "quien conoce el email no puede dejarla sin entrar más que ese rato.",
        "así el bloqueo de una clienta por pedidos ajenos dura 15 minutos como máximo",
        "# --- Bloqueo ajeno de 15 minutos como máximo ---",
    ],
)
def test_las_promesas_de_maximo_que_hubo_se_detectan(texto):
    assert re.search(_PROMETE_UN_MAXIMO, _plano(texto))


def test_la_clave_de_sesion_se_rota_cada_90_dias():
    fila = next(x for x in _leer("claves.md").splitlines() if x.startswith("| `SESION_ACTIVIDAD_CLAVE`"))
    assert "Cada 90 días" in fila and "365 días" not in fila


def test_el_deploy_pide_numerar_las_migraciones_nuevas_por_encima_de_produccion():
    deploy = " ".join((RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8").split())
    assert "toda migración nueva lleva un número mayor que la última aplicada ahí" in deploy
