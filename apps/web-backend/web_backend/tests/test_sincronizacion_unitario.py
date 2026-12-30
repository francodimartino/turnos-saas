"""Listas que se mantienen a mano y la documentación del servicio, cubiertas por test."""

import ast
import re
from pathlib import Path

from web_backend import cambios_turno, consultas, consultas_acceso, consultas_reservas, huecos, negocio, reservas

PAQUETE = Path(__file__).resolve().parent.parent
README = (PAQUETE.parent / "README.md").read_text(encoding="utf-8")
# Códigos que emiten los middlewares y paquetes compartidos que el servicio monta: no están en este paquete.
CODIGOS_COMPARTIDOS = {"cuerpo_demasiado_grande", "error_interno", "origen_no_permitido", "servicio_ocupado"}


def _codigos_del_readme() -> set[str]:
    tabla = README.split("## Errores")[1].split(chr(10) + "## ")[0]
    filas = tabla.split("| Estado | Código | Cuándo |")[1]
    return set(re.findall(r"`([a-z_]+)`", filas))


def _fuentes() -> str:
    return "\n".join(r.read_text(encoding="utf-8") for r in PAQUETE.glob("*.py"))


def _codigos_emitidos_por_el_codigo() -> set[str]:
    """Códigos literales que arma el paquete con `error_http` y `cuerpo_error`, y los de las clases de `huecos`."""
    codigos: set[str] = set()
    for ruta in PAQUETE.glob("*.py"):
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Call):
                nombre = getattr(nodo.func, "id", "")
                args = nodo.args
                if nombre == "error_http" and len(args) > 1 and isinstance(args[1], ast.Constant):
                    codigos.add(args[1].value)
                if nombre == "cuerpo_error" and args and isinstance(args[0], ast.Constant):
                    codigos.add(args[0].value)
    clases = [c for c in vars(huecos).values() if isinstance(c, type) and issubclass(c, huecos.ErrorHuecos)]
    clases_de_reservas = [
        c for c in vars(reservas).values() if isinstance(c, type) and issubclass(c, reservas.ErrorReserva)
    ]
    clases_de_cambios = [
        c for c in vars(cambios_turno).values() if isinstance(c, type) and issubclass(c, cambios_turno.ErrorCambio)
    ]
    codigos |= {c.codigo for c in [*clases, *clases_de_reservas, *clases_de_cambios]}
    return {c for c in codigos if isinstance(c, str)}


def test_el_readme_documenta_cada_codigo_de_error_que_el_servicio_arma():
    faltan = (
        _codigos_emitidos_por_el_codigo()
        - {"pedido_invalido", "reserva_invalida", "cambio_invalido"}
        - _codigos_del_readme()
    )
    assert not faltan, f"códigos que el servicio emite y el README no documenta: {sorted(faltan)}"


def test_cada_codigo_del_readme_existe_en_el_codigo():
    fuentes = _fuentes()
    for codigo in _codigos_del_readme():
        assert f'"{codigo}"' in fuentes or codigo in CODIGOS_COMPARTIDOS, f"el README documenta {codigo!r} y no existe"


def test_el_readme_nombra_las_rutas_que_existen():
    from web_backend.rutas_acceso import router as acceso
    from web_backend.rutas_cambios import router as cambios
    from web_backend.rutas_datos import router as datos
    from web_backend.rutas_negocio import router as negocio
    from web_backend.rutas_reservas import router as reservas_router

    rutas = {
        (metodo, r.path)
        for router in (negocio, acceso, datos, reservas_router, cambios)
        for r in router.routes
        for metodo in r.methods
    }
    assert rutas == {
        ("GET", "/negocios/{slug}"),
        ("GET", "/negocios/{slug}/huecos"),
        ("POST", "/negocios/{slug}/codigos"),
        ("POST", "/negocios/{slug}/sesion"),
        ("GET", "/negocios/{slug}/sesion"),
        ("POST", "/negocios/{slug}/sesion/cerrar"),
        ("POST", "/negocios/{slug}/reservas"),
        ("GET", "/negocios/{slug}/mis-turnos"),
        ("POST", "/negocios/{slug}/reservas/{reserva_id}/cancelar"),
        ("POST", "/negocios/{slug}/reservas/{reserva_id}/mover"),
        ("GET", "/negocios/{slug}/reservas/{reserva_id}/huecos"),
        ("POST", "/negocios/{slug}/sesion/reautenticar"),
        ("GET", "/negocios/{slug}/mis-datos"),
        ("DELETE", "/negocios/{slug}/mis-datos"),
        ("PATCH", "/negocios/{slug}/mis-datos"),
        ("POST", "/negocios/{slug}/mis-datos/email/codigos"),
        ("POST", "/negocios/{slug}/mis-datos/email"),
    }
    for metodo, ruta in rutas:
        assert f"{metodo} {ruta}" in README


def _variables_de_config() -> set[str]:
    """Las variables de entorno que lee `config.py` (cadenas en mayúsculas con forma de variable)."""
    arbol = ast.parse((PAQUETE / "config.py").read_text(encoding="utf-8"))
    return {
        n.value
        for n in ast.walk(arbol)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{3,}", n.value)
    }


def test_cada_variable_de_config_esta_en_el_env_example_y_en_el_readme():
    ejemplo = (PAQUETE.parent / ".env.example").read_text(encoding="utf-8")
    variables = _variables_de_config()
    assert {"WEB_CLAVE_HMAC", "TURNSTILE_SECRET_KEY", "RESEND_API_KEY", "CODIGOS_LIMITE_IP_HORA"} <= variables
    for variable in variables:
        assert re.search(rf"^#?\s*{variable}=", ejemplo, re.MULTILINE), f"{variable} falta en .env.example"
        assert variable in README, f"{variable} falta en el README"


def test_el_env_example_no_trae_valores_reales():
    for linea in (PAQUETE.parent / ".env.example").read_text(encoding="utf-8").splitlines():
        if linea.startswith("#") or "=" not in linea:
            continue
        valor = linea.split("=", 1)[1]
        assert valor == "" or valor.startswith(("<", "http", "postgresql://", "Agendemos")), linea


def test_las_vigencias_y_la_ventana_del_sql_son_las_constantes_del_codigo():
    assert f"interval '{consultas_acceso.VIGENCIA_CODIGO}'" in consultas_acceso.SQL_INSERTAR_CODIGO
    assert f"interval '{consultas_acceso.VIGENCIA_SESION}'" in consultas_acceso.SQL_CREAR_SESION
    # El tope por email filtra la ventana en sus dos ramas y la usa una vez más para calcular la espera.
    assert consultas_acceso.SQL_ESPERA_TOPE_EMAIL.count(f"interval '{consultas_acceso.VENTANA_EMAIL}'") == 3
    assert consultas_acceso.SQL_ESPERA_TOPE_IP.count(f"interval '{consultas_acceso.VENTANA_TOPES}'") == 2
    for sql in (consultas_acceso.SQL_ESPERA_TOPE_FALLOS_CODIGO, consultas_acceso.SQL_ESPERA_TOPE_FALLOS_HORA):
        assert sql.count(f"interval '{consultas_acceso.VENTANA_TOPES}'") == 2


def test_el_sql_del_acceso_solo_escribe_las_columnas_que_el_rol_puede_escribir():
    """Grants de `web_reservas` (migraciones de roles, de sesiones y códigos y de anonimización)."""
    permitidas = {
        "codigos_web": {
            "insert": {
                "tenant_id",
                "email_hash",
                "codigo_hash",
                "expira_at",
                "ip_hash",
                "end_customer_id",
                "alias_hash",
            },
            "update": {"intentos", "usado_at", "activado_at"},
        },
        "fallos_codigo_web": {"insert": {"tenant_id", "email_hash", "ip_hash"}},
        "sesiones_web": {
            "insert": {"tenant_id", "end_customer_id", "token_hash", "expira_at"},
            "update": {"revocada_at", "ultimo_uso_at"},
        },
        "end_customers": {"insert": {"tenant_id", "name", "phone", "email"}},
        "canales_cliente": {
            "insert": {"tenant_id", "end_customer_id", "canal", "identificador", "verificado_at"},
            "update": {"verificado_at"},
        },
    }
    encontradas = 0
    for nombre in dir(consultas_acceso):
        sql = getattr(consultas_acceso, nombre)
        if not (nombre.startswith("SQL_") and isinstance(sql, str)):
            continue
        for tabla, columnas in re.findall(r"insert into public\.(\w+) \(([^)]*)\)", sql):
            assert {c.strip() for c in columnas.split(",")} <= permitidas[tabla]["insert"], nombre
            encontradas += 1
        for tabla, asignaciones in re.findall(r"update public\.(\w+) set (.+?)\s+where", sql, re.DOTALL):
            assignadas = set(re.findall(r"(\w+) =", asignaciones))
            assert assignadas <= permitidas[tabla]["update"], nombre
            encontradas += 1
        if "do update" in sql:
            assert set(re.findall(r"set (\w+) =", sql)) <= permitidas["canales_cliente"]["update"], nombre
    assert encontradas == 11
    todas = " ".join(getattr(consultas_acceso, n) for n in dir(consultas_acceso) if n.startswith("SQL_"))
    assert not re.search(r"select\s+\*", todas, re.IGNORECASE) and "delete from" not in todas.lower()


def test_las_claves_de_settings_leidas_por_el_sql_son_las_publicas_mas_la_anticipacion():
    sql = "\n".join([consultas.SQL_NEGOCIO, consultas.SQL_AVISO_MINIMO])
    leidas = set(re.findall(r"settings\s*->>?\s*'(\w+)'", sql))
    assert leidas == set(negocio.CLAVES_PUBLICAS_DE_SETTINGS) | {"booking_min_notice_minutes"}
    for otra in (consultas.SQL_CATALOGO, consultas.SQL_PAR_RESERVABLE, consultas.SQL_RESOLVER_SLUG):
        assert "settings" not in otra


def test_ninguna_consulta_pide_columnas_que_el_rol_de_la_web_no_puede_leer():
    # Grants de `web_reservas` sobre `tenants`: solo id, name y settings.
    for sql in (consultas.SQL_NEGOCIO, consultas.SQL_AVISO_MINIMO):
        assert re.findall(r"\b(?:plan|status|paid_until|billing_notes|deactivated_at|slug)\b", sql) == []
    todas = " ".join([consultas.SQL_NEGOCIO, consultas.SQL_CATALOGO])
    assert not re.search(r"select\s+\*", todas, re.IGNORECASE)


def test_el_paquete_no_cita_documentos_de_gestion_del_proyecto():
    prohibidos = re.compile(r"arn[eé]s|\bola\s*\d|\btarea\s*\d|\bplan\s+web", re.IGNORECASE)
    for ruta in [*PAQUETE.rglob("*.py"), PAQUETE.parent / "README.md", PAQUETE.parent / ".env.example"]:
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            assert not prohibidos.search(linea), f"{ruta.name}:{numero}: {linea.strip()}"


def test_el_sql_de_las_reservas_solo_escribe_las_columnas_que_el_rol_puede_escribir():
    """Grants de `web_reservas`: `end_customers` (name, phone, email y las dos de la política) y `reservas_web_ip`."""
    permitidas = {
        "end_customers": {"update": {"name", "phone", "email", "politica_version", "politica_aceptada_at"}},
        "reservas_web_ip": {"insert": {"tenant_id", "ip_hash"}},
    }
    encontradas = 0
    for nombre in dir(consultas_reservas):
        sql = getattr(consultas_reservas, nombre)
        if not (nombre.startswith("SQL_") and isinstance(sql, str)):
            continue
        for tabla, columnas in re.findall(r"insert into public\.(\w+) \(([^)]*)\)", sql):
            assert {c.strip() for c in columnas.split(",")} <= permitidas[tabla]["insert"], nombre
            encontradas += 1
        for tabla, asignaciones in re.findall(r"update public\.(\w+)\s+set (.+?)\s+where", sql, re.DOTALL):
            assert set(re.findall(r"(\w+) =", asignaciones)) <= permitidas[tabla]["update"], nombre
            encontradas += 1
    assert encontradas == 3
    todas = " ".join(getattr(consultas_reservas, n) for n in dir(consultas_reservas) if n.startswith("SQL_"))
    assert not re.search(r"select\s+\*", todas, re.IGNORECASE) and "delete from" not in todas.lower()


def test_el_sql_de_las_reservas_solo_lee_columnas_y_claves_que_el_rol_puede_leer():
    # `tenants`: solo id, name y settings (y de settings, las tres claves de límites); `end_customers`: sin los
    # identificadores de canal ni `extra_data`.
    assert set(re.findall(r"settings\s*->>?\s*'(\w+)'", consultas_reservas.SQL_LIMITES)) == {
        "booking_max_active_per_customer",
        "booking_max_per_hour",
        "booking_min_notice_minutes",
    }
    for nombre in dir(consultas_reservas):
        sql = getattr(consultas_reservas, nombre)
        if nombre.startswith("SQL_") and isinstance(sql, str):
            assert not re.search(r"(channel_user_id|channel_user_hash|extra_data|billing_notes)", sql), nombre


def test_la_ventana_del_tope_por_ip_es_la_del_sql():
    assert consultas_reservas.SQL_ESPERA_TOPE_IP.count(f"interval '{consultas_reservas.VENTANA_TOPE_IP}'") == 2
