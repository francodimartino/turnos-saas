"""ARCHITECTURE.md no vuelve a afirmar lo que el código desmiente (Calendar, transacciones, cortes del enviador)."""

import re
from pathlib import Path

ARQUITECTURA = (Path(__file__).resolve().parent.parent / "ARCHITECTURE.md").read_text(encoding="utf-8")

# Rutas del dashboard con transacciones propias (llaman a una API externa): tienen que estar nombradas en §5.4.3.
RUTAS_CON_TRANSACCION_PROPIA = (
    "POST /staff/invitaciones",
    "POST /auth/invitacion/aceptar",
    "POST /contrasena",
    "POST /email",
    "POST /email/confirmar",
    "POST /local/logo",
    "DELETE /local/logo",
)


def _parrafo(inicio: str) -> str:
    i = ARQUITECTURA.index(inicio)
    fin = ARQUITECTURA.find("\n\n", i)
    return ARQUITECTURA[i : fin if fin != -1 else None]


def test_las_excepciones_de_una_transaccion_por_request_estan_completas():
    parrafo = _parrafo("**Request autenticado del dashboard**")
    faltan = [ruta for ruta in RUTAS_CON_TRANSACCION_PROPIA if f"`{ruta}`" not in parrafo]
    assert not faltan, faltan


def test_no_reaparece_que_ninguna_llamada_a_google_toma_una_conexion():
    assert not re.search(r"ninguna llamada a Google se hace con una conexi[oó]n del pool tomada", ARQUITECTURA)
    assert not re.search(r"Llamadas a Google sin transacci[oó]n abierta", ARQUITECTURA)
    parrafo = _parrafo("**Llamadas a Google y conexiones tomadas**")
    for nombre in ("bot", "purga", "Límite conocido"):
        assert nombre in parrafo, nombre


def test_el_corte_por_plazo_distingue_los_canales_que_no_empezaron():
    parrafo = _parrafo("**Topes y cortes del enviador.**")
    assert "no deja rastro" in parrafo
    assert "último reclamo" in parrafo
    assert not re.search(r"cada canal queda `sent` si el proveedor", parrafo)


RAIZ = Path(__file__).resolve().parent.parent
# Módulos que llaman a Google con la conexión tomada: ninguno impone un tope total a la operación.
MODULOS_CALENDAR_CON_CONEXION = (
    "apps/bot/turnos_bot/reserva/calendario.py",
    "apps/bot/turnos_bot/cambios/calendario.py",
    "apps/bot/turnos_bot/identidad/calendario.py",
    "apps/bot/turnos_bot/compartido.py",
    "platform/packages/platform_admin/platform_admin/purga.py",
)
_TOPE_TOTAL = re.compile(r"wait_for|asyncio\.timeout|anyio\.fail_after|move_on_after|plazo_total", re.IGNORECASE)


def test_no_se_afirma_un_tope_total_que_el_codigo_no_tiene():
    parrafo = _parrafo("**Llamadas a Google y conexiones tomadas**")
    afirma_tope = re.search(r"lo acotan[^.]*tope total|y el tope total de la operaci", parrafo)
    con_tope = [m for m in MODULOS_CALENDAR_CON_CONEXION if _TOPE_TOTAL.search((RAIZ / m).read_text("utf-8"))]
    assert not (afirma_tope and not con_tope), "el párrafo afirma un tope total que esos módulos no implementan"
    assert "no hay un tope total" in parrafo or con_tope


def test_los_reintentos_del_enviador_no_se_describen_como_background_tasks():
    parrafo = _parrafo("**Ejecución sin bloquear el request**")
    assert "enviador_app/bucle.py" in parrafo
    assert "no usan `BackgroundTasks`" in parrafo
    assert not parrafo.startswith("**Ejecución sin bloquear el request**: los reintentos corren como")


def test_las_excepciones_nombran_cada_grupo_y_su_mecanismo():
    parrafo = _parrafo("**Request autenticado del dashboard**")
    assert "(con `sesion_actual`, no `tx`)" not in parrafo
    for archivo in ("rutas_turnos.py", "rutas_catalogo.py", "rutas_clientes.py", "rutas_marca.py", "rutas_calendar.py"):
        assert archivo in parrafo, archivo
    assert "_transaccional" in parrafo and "COMMIT" in parrafo


def test_la_frase_del_enviador_va_despues_de_la_explicacion_del_webhook():
    parrafo = _parrafo("**Ejecución sin bloquear el request**")
    assert parrafo.index("Sin esto, el webhook") < parrafo.index("no usan `BackgroundTasks`")


# Funciones del outbox que cada rol con `EXECUTE` tiene que tener nombradas en su fila de la tabla de roles (§3.2).
FUNCIONES_DEL_OUTBOX = frozenset(
    {
        "enqueue_notification",
        "enqueue_notification_con_origen",
        "encolar_aviso_negocio",
        "claim_notification_outbox",
        "complete_notification_outbox",
        "cerrar_outbox_reclamado",
        "resolve_outbox_delivery",
        "registrar_entrega_outbox",
        "registrar_entrega_reclamada",
        "consultar_entregas_outbox",
        "prune_notification_outbox",
    }
)


def _leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def test_la_tabla_de_roles_nombra_las_funciones_del_outbox_que_cada_rol_ejecuta():
    grants: dict[str, set[str]] = {}
    for rol, funcion in re.findall(
        r"^(\w+) \| funcion \| public\.(\w+)\(.*\| EXECUTE$", _leer("supabase/inventario_privilegios.txt"), re.M
    ):
        if funcion in FUNCIONES_DEL_OUTBOX:
            grants.setdefault(rol, set()).add(funcion)
    assert {"bot_service", "dashboard_service", "web_reservas", "enviador", "scheduler_job"} <= set(grants)
    for rol, funciones in grants.items():
        fila = re.search(rf"^\| `{rol}` \|.*$", ARQUITECTURA, re.M)
        assert fila, rol
        faltan = sorted(f for f in funciones if f"`{f}`" not in fila.group(0))
        assert not faltan, (rol, faltan)


def test_el_esquema_del_outbox_tiene_las_columnas_de_las_migraciones():
    sql = "\n".join(m.read_text(encoding="utf-8") for m in sorted((RAIZ / "supabase" / "migrations").glob("*.sql")))
    creacion = re.search(r"create table public\.notification_outbox \((.*?)\n\);", sql, re.S)
    assert creacion
    columnas = set(re.findall(r"^  (\w+) (?:uuid|text|jsonb|integer|timestamptz)\b", creacion.group(1), re.M))
    for cambio in re.findall(r"alter table public\.notification_outbox\b([^;]*);", sql):
        columnas |= set(re.findall(r"add column (\w+)", cambio))
    bloque = re.search(r"^notification_outbox \(.*?\n(.*?)^\)", ARQUITECTURA, re.M | re.S)
    assert bloque, "falta la tabla en §2.10"
    assert set(re.findall(r"^  (\w+) ", bloque.group(1), re.M)) == columnas


def test_el_outbox_reemplaza_al_limite_de_los_reintentos_en_memoria():
    assert "resuelve con una cola persistente" not in ARQUITECTURA
    descripcion = ARQUITECTURA[ARQUITECTURA.index("**Outbox de notificaciones**") :]
    descripcion = descripcion[: descripcion.index("**Topes y cortes del enviador.**")]
    for dato in ("misma transacción", "`pending`", "`sent`", "`failed`", "`claim_notification_outbox`", "token"):
        assert dato in descripcion, dato
    limites = _parrafo("**Límites conocidos.**")
    assert "dos veces" in limites and "timeout" in limites


def test_los_valores_del_outbox_son_los_del_codigo():
    dias = re.search(
        r"^RETENCION_OUTBOX_DIAS_POR_DEFECTO = (\d+)", _leer("apps/jobs/jobs_vencimiento/proceso.py"), re.M
    )
    intentos = re.search(r'"OUTBOX_MAX_INTENTOS", (\d+),', _leer("apps/enviador/enviador_app/config.py"))
    assert dias and intentos
    assert f"`OUTBOX_RETENCION_DIAS` ({dias[1]})" in ARQUITECTURA
    assert f"`OUTBOX_MAX_INTENTOS` ({intentos[1]})" in ARQUITECTURA
