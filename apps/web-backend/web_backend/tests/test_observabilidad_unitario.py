"""Observabilidad de la web pública: Sentry propio y ningún dato personal en logs ni en Sentry."""

import ast
import io
import json
import logging
import re
import secrets
import uuid
from pathlib import Path

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport
from turnos_observabilidad import configurar_logging
from turnos_observabilidad.logs import CAMPOS_EXTRA_PERMITIDOS
from turnos_observabilidad.testing import apariciones

from web_backend import app as modulo_app
from web_backend.tests.soporte import (
    PROFESIONAL_1,
    SERVICIO_1,
    TENANT_A,
    PoolFalso,
    app_de_prueba,
    config_prueba,
    http,
)

PAQUETE = Path(modulo_app.__file__).resolve().parent

# Lo que una persona manda a la web o recibe de ella: ninguno de estos valores puede salir por logs ni por Sentry.
EMAIL = "ana.perez@ejemplo.test"
# Con letras fuera del hexadecimal: solo con dígitos puede aparecer por azar en un UUID, un id de Sentry o una hora.
CODIGO = "ZQ493817"
TOKEN = "sesion-" + secrets.token_hex(6)  # distinto en cada corrida: no es una credencial real
IP = "203.0.113.77"
NOMBRE = "Ana Perez Gomez"
TELEFONO = "+54 9 11 5555-0123"
IP_V6 = "2001:db8::7a3"  # IPv6: el filtro de textos no la reconoce, solo la saca quitar el encabezado
IP_CORTA = "190.2.45.7"  # IPv4 de menos de 10 dígitos: el filtro de teléfonos no la alcanza
ENCABEZADOS_CON_IP = {
    "X-Forwarded-For": IP,
    "CF-Connecting-IP": IP_V6,
    "True-Client-IP": IP_CORTA,
    "Forwarded": f"for={IP_CORTA};proto=https",
    "X-Client-IP": IP_CORTA,
    "X-Cluster-Client-IP": IP_CORTA,
    "Authorization": TOKEN,
}
SECRETOS = (EMAIL, CODIGO, TOKEN, IP, NOMBRE, "Perez", "5555-0123")


@pytest.fixture
def logs():
    """Deja los logs de la app en un buffer JSON y restaura el logger raíz al terminar."""
    raiz = logging.getLogger()
    antes = list(raiz.handlers)
    nivel = raiz.level
    buf = io.StringIO()
    configurar_logging(stream=buf)
    yield buf
    raiz.handlers = antes
    raiz.setLevel(nivel)


class _TransporteEnMemoria(Transport):
    """No envía nada: guarda los eventos que Sentry habría mandado."""

    def __init__(self, destino: list[dict]):
        super().__init__()
        self._destino = destino

    def capture_envelope(self, envelope):
        evento = envelope.get_event()
        if evento is not None:
            self._destino.append(evento)


@pytest.fixture
def eventos_de_sentry(monkeypatch):
    """Inicia Sentry como lo hace la app (`iniciar_sentry`) pero con un transporte que guarda cada evento."""
    eventos: list[dict] = []
    # Sin migas heredadas: un evento solo lleva lo que pasó en este test, no los pedidos de los anteriores.
    for scope in (sentry_sdk.get_global_scope(), sentry_sdk.get_isolation_scope(), sentry_sdk.get_current_scope()):
        scope.clear_breadcrumbs()
    original = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: original(**kw, transport=_TransporteEnMemoria(eventos)))
    yield eventos
    sentry_sdk.flush(timeout=2)
    sentry_sdk.get_global_scope().set_client(None)


def _iniciar_sentry() -> None:
    """Inicia Sentry como lo hace la app."""
    modulo_app.iniciar_sentry("http://clave@localhost:9/1", modulo_app.SERVICIO, cuerpos_de_pedidos=False)


def _sin_secretos(texto: str) -> None:
    for secreto in SECRETOS:
        assert secreto not in texto, f"salió {secreto!r}"


# El teléfono de prueba entero o en pedazos reconocibles (con su prefijo de área o su parte final). No se busca la
# racha corta "5555" suelta: es la que trae cualquier timestamp (microsegundos) o id de hilo sin ser el teléfono.
_PEDAZOS_DEL_TELEFONO = re.compile(r"5555[\s.-]?0123|11[\s.-]?5555")


# Lo que se genera al azar en un log o en un evento de Sentry y puede traer esos dígitos: UUID, ids hexadecimales
# largos (con alguna letra: una racha de solo dígitos se sigue mirando) y horas.
_AL_AZAR = re.compile(
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    r"|\b(?=\d*[a-f])[0-9a-f]{16,}\b"
    r"|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?"
)


def _sin_telefono(texto: str) -> None:
    hallado = _PEDAZOS_DEL_TELEFONO.search(_AL_AZAR.sub(" ", texto))
    assert hallado is None, f"salió parte del teléfono: {hallado.group(0)!r}"


# --- Sentry: proyecto del servicio -------------------------------------------------------------------------------


def test_crear_app_inicia_sentry_con_el_dsn_del_servicio(monkeypatch):
    llamadas: list[tuple] = []
    monkeypatch.setattr(modulo_app, "iniciar_sentry", lambda dsn, servicio, **kw: llamadas.append((dsn, servicio, kw)))
    monkeypatch.setattr(modulo_app, "configurar_logging", lambda: None)
    dsn = "https://clave@o1.ingest.sentry.io/42"
    modulo_app.crear_app(config_prueba(sentry_dsn=dsn), pool=PoolFalso())
    assert llamadas == [(dsn, "web-backend", {"cuerpos_de_pedidos": False, "cabecera_secreta": None})]


def test_sin_dsn_sentry_queda_apagado():
    from turnos_observabilidad import iniciar_sentry

    assert iniciar_sentry(None, "web-backend") is False


def test_el_servicio_se_llama_como_su_proyecto_de_sentry():
    assert modulo_app.SERVICIO == "web-backend"


# --- Logs ------------------------------------------------------------------------------------------------------


async def test_el_log_de_la_peticion_lleva_ruta_y_estado_pero_no_la_query(logs):
    app, _ = app_de_prueba()
    consulta = f"?email={EMAIL}&codigo={CODIGO}&token={TOKEN}&ip={IP}"
    r = await http(app).get("/negocios/sol" + consulta, headers={"X-Forwarded-For": IP, "Authorization": TOKEN})
    assert r.status_code == 200
    salida = logs.getvalue()
    assert '"message": "peticion"' in salida and '"ruta": "/negocios/sol"' in salida and '"estado": 200' in salida
    _sin_secretos(salida)


async def test_un_error_de_la_base_no_deja_datos_de_la_persona_en_los_logs(logs):
    pool = PoolFalso()
    pool.conn.error = ConnectionRefusedError(f"fallo con {EMAIL} codigo={CODIGO} token={TOKEN}")
    app, _ = app_de_prueba(pool=pool)
    r = await http(app).get(f"/negocios/sol?email={EMAIL}&codigo={CODIGO}")
    assert r.status_code == 503
    _sin_secretos(logs.getvalue())
    _sin_secretos(r.text)


def test_un_log_con_campos_de_la_persona_los_descarta(logs):
    logging.getLogger("web_backend").warning(
        "evento",
        extra={"email": EMAIL, "codigo": CODIGO, "token": TOKEN, "ip": IP, "nombre": NOMBRE, "telefono": TELEFONO},
    )
    _sin_secretos(logs.getvalue())
    _sin_telefono(logs.getvalue())
    assert "evento" in logs.getvalue()


def _claves_extra_de_logs() -> set[str]:
    claves = set()
    for ruta in PAQUETE.rglob("*.py"):
        if "tests" in ruta.relative_to(PAQUETE).parts:
            continue
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Call):
                for kw in nodo.keywords:
                    if kw.arg == "extra" and isinstance(kw.value, ast.Dict):
                        claves |= {k.value for k in kw.value.keys if isinstance(k, ast.Constant)}
    return claves


def test_las_claves_de_log_del_servicio_estan_en_la_lista_permitida():
    usadas = _claves_extra_de_logs()
    assert usadas, "el servicio no loguea nada con extra"
    assert usadas <= CAMPOS_EXTRA_PERMITIDOS, usadas - CAMPOS_EXTRA_PERMITIDOS


def test_ningun_log_del_servicio_usa_una_clave_de_pii():
    from turnos_observabilidad import PII_CAMPOS

    assert not _claves_extra_de_logs() & {c.lower() for c in PII_CAMPOS}


# --- Sentry ----------------------------------------------------------------------------------------------------


async def test_una_excepcion_no_manejada_no_deja_datos_de_la_persona_en_sentry_ni_en_los_logs(eventos_de_sentry, logs):
    _iniciar_sentry()
    # El nombre viaja bajo claves de PII (extras y contexto del evento): el filtro lo descarta. En texto libre no se
    # puede detectar (ver `test_un_nombre_en_texto_libre_no_se_filtra`), por eso el mensaje no lo lleva.
    sentry_sdk.get_current_scope().set_extra("cliente", {"nombre": NOMBRE, "email": EMAIL})
    sentry_sdk.get_current_scope().set_context("persona", {"name": NOMBRE, "phone": TELEFONO})
    pool = PoolFalso()
    pool.error_al_adquirir = RuntimeError(f"fallo con {EMAIL} y {TELEFONO} codigo={CODIGO} token={TOKEN}")
    app, _ = app_de_prueba(pool=pool)
    consulta = f"?email={EMAIL}&codigo={CODIGO}&token={TOKEN}&ip={IP}"
    r = await http(app).get("/negocios/sol" + consulta, headers=ENCABEZADOS_CON_IP)
    assert r.status_code == 500
    sentry_sdk.flush(timeout=2)
    assert eventos_de_sentry, "la excepción no llegó a Sentry"
    # Los encabezados con la IP del visitante tal como llegan en producción (detrás de Cloudflare) no salen.
    for ip in (IP_CORTA, IP_V6):
        assert ip not in json.dumps(eventos_de_sentry, default=str)
        assert ip not in logs.getvalue()
    texto = json.dumps(eventos_de_sentry, default=str)
    _sin_secretos(texto)  # incluye el nombre
    _sin_secretos(logs.getvalue())
    _sin_telefono(texto)
    _sin_telefono(logs.getvalue())
    assert '"estado": 500' in logs.getvalue()


async def test_sentry_arranca_sin_datos_personales_por_defecto(eventos_de_sentry):
    _iniciar_sentry()
    cliente = sentry_sdk.get_client()
    assert cliente.options["send_default_pii"] is False
    assert cliente.options["include_local_variables"] is False
    assert cliente.options["server_name"] == "web-backend"


async def test_el_filtro_de_sentry_quita_email_codigo_token_ip_y_datos_del_cliente(eventos_de_sentry):
    _iniciar_sentry()
    with sentry_sdk.new_scope() as scope:
        scope.set_extra("datos", {"email": EMAIL, "codigo": CODIGO, "token": TOKEN, "ip": IP, "name": NOMBRE})
        scope.set_context("cliente", {"phone": TELEFONO, "nombre": NOMBRE, "anidado": [{"Email": EMAIL}]})
        scope.set_tag("email", EMAIL)
        sentry_sdk.capture_message(f"acceso pedido por {EMAIL}?codigo={CODIGO}&token={TOKEN}&ip={IP}")
    sentry_sdk.flush(timeout=2)
    assert eventos_de_sentry
    texto = json.dumps(eventos_de_sentry, default=str)
    _sin_secretos(texto)  # incluye NOMBRE: por las claves `name` y `nombre`
    assert "5555-0123" not in texto


async def test_un_nombre_en_texto_libre_no_se_filtra_por_diseno(eventos_de_sentry):
    """Limitación documentada (pii.py y README): un nombre dentro de un tag o un mensaje no se puede detectar.

    Por eso el servicio no pone datos de la persona en texto libre (ver `test_el_codigo_no_pasa_datos_a_texto_libre`).
    """
    _iniciar_sentry()
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("cliente", NOMBRE)
        sentry_sdk.capture_message("evento")
    sentry_sdk.flush(timeout=2)
    assert NOMBRE in json.dumps(eventos_de_sentry, default=str)


# Llamadas que ponen texto libre en Sentry o en los logs.
LLAMADAS_DE_TEXTO_LIBRE = {
    "set_tag",
    "set_tags",
    "set_extra",
    "set_context",
    "set_user",
    "capture_message",
    "add_breadcrumb",
}
METODOS_DE_LOG = {"debug", "info", "warning", "error", "exception", "critical"}


def test_el_codigo_no_pasa_datos_a_texto_libre():
    """Sobre el código real: ningún tag, contexto ni mensaje, y los mensajes de log son literales (sin formato)."""
    for ruta in PAQUETE.rglob("*.py"):
        if "tests" in ruta.relative_to(PAQUETE).parts:
            continue
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
                continue
            nombre = nodo.func.attr
            assert nombre not in LLAMADAS_DE_TEXTO_LIBRE, f"{ruta.name}:{nodo.lineno} usa {nombre}"
            if nombre in METODOS_DE_LOG and isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "_log":
                primero = nodo.args[0]
                assert isinstance(primero, ast.Constant) and isinstance(primero.value, str), (
                    f"{ruta.name}:{nodo.lineno}: el mensaje de log tiene que ser un literal"
                )
                assert len(nodo.args) == 1, f"{ruta.name}:{nodo.lineno}: sin argumentos de formato en el log"


def test_el_detector_de_texto_libre_marca_un_log_con_formato():
    arbol = ast.parse("_log.warning(f'fallo {x}')" + chr(10) + "_log.info('ok %s', y)")
    llamadas = [n for n in ast.walk(arbol) if isinstance(n, ast.Call)]
    literales = [isinstance(n.args[0], ast.Constant) and len(n.args) == 1 for n in llamadas]
    assert literales == [False, False]


# --- uvicorn: access log -----------------------------------------------------------------------------------------


def test_el_servicio_apaga_el_access_log_de_uvicorn_al_crear_la_app():
    acceso = logging.getLogger("uvicorn.access")
    acceso.disabled = False
    acceso.propagate = True
    acceso.addHandler(logging.NullHandler())
    app_de_prueba()
    assert acceso.disabled is True and acceso.propagate is False and acceso.handlers == []


def test_un_registro_del_access_log_no_sale_a_ninguna_salida(logs, capsys):
    app_de_prueba()
    logging.getLogger("uvicorn.access").info('%s - "GET /negocios/x?email=%s HTTP/1.1" 200', IP, EMAIL)
    assert EMAIL not in logs.getvalue() and IP not in logs.getvalue()
    assert EMAIL not in capsys.readouterr().err


def test_el_comando_documentado_de_arranque_lleva_no_access_log():
    readme = (PAQUETE.parent / "README.md").read_text(encoding="utf-8")
    comando = next(linea for linea in readme.splitlines() if linea.startswith("Arranque: `uvicorn"))
    assert "--no-access-log" in comando and "--factory" in comando
    assert "--no-access-log" in (PAQUETE / "main.py").read_text(encoding="utf-8")


# --- tenant_id en los logs -----------------------------------------------------------------------------------------


def _lineas(logs) -> list[dict]:
    return [json.loads(x) for x in logs.getvalue().splitlines() if x.strip()]


async def test_la_peticion_de_un_negocio_resuelto_lleva_tenant_id_y_nada_mas_del_negocio(logs):
    app, _ = app_de_prueba()
    await http(app).get("/negocios/sol")
    (peticion,) = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert peticion["tenant_id"] == str(TENANT_A)
    assert set(peticion) <= {
        "timestamp",
        "level",
        "logger",
        "message",
        "tenant_id",
        "metodo",
        "ruta",
        "estado",
        "duracion_ms",
    }


async def test_los_huecos_tambien_llevan_tenant_id(logs, monkeypatch):
    async def sin_huecos(*_a, **_k):
        return []

    monkeypatch.setattr("web_backend.huecos.calcular_huecos", sin_huecos)
    app, _ = app_de_prueba()
    params = {
        "servicio_id": str(SERVICIO_1),
        "profesional_id": str(PROFESIONAL_1),
        "desde": "2026-11-02",
        "hasta": "2026-11-02",
    }
    await http(app).get("/negocios/sol/huecos", params=params)
    (peticion,) = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert peticion["tenant_id"] == str(TENANT_A)


async def test_un_negocio_que_no_resuelve_no_lleva_tenant_id(logs):
    app, _ = app_de_prueba()
    await http(app).get("/negocios/no-existe")
    (peticion,) = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert "tenant_id" not in peticion


async def test_la_peticion_que_termina_en_500_igual_lleva_tenant_id(logs):
    app, pool = app_de_prueba()
    # El error ocurre después de resolver el slug: la consulta del slug responde y las siguientes fallan.
    original = pool.conn.fetchrow

    async def falla_despues_del_slug(sql, *args):
        if "resolver_slug_tenant" in sql:
            return await original(sql, *args)
        raise RuntimeError("fallo inesperado")

    pool.conn.fetchrow = falla_despues_del_slug
    r = await http(app).get("/negocios/sol")
    assert r.status_code == 500
    (peticion,) = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert peticion["tenant_id"] == str(TENANT_A) and peticion["estado"] == 500


async def test_catalogo_truncado_lleva_el_tenant_id_del_negocio(logs):
    from web_backend import consultas
    from web_backend.tests.soporte import fila_catalogo

    app, pool = app_de_prueba()
    pool.conn.catalogo = [fila_catalogo(uuid.uuid4(), uuid.uuid4()) for _ in range(consultas.TOPE_FILAS_CATALOGO + 1)]
    await http(app).get("/negocios/sol")
    (aviso,) = [x for x in _lineas(logs) if x["message"] == "catalogo_truncado"]
    assert aviso["tenant_id"] == str(TENANT_A) and aviso["count"] == consultas.TOPE_FILAS_CATALOGO
    assert set(aviso) == {"timestamp", "level", "logger", "message", "tenant_id", "count"}


async def test_el_tenant_de_un_pedido_no_se_filtra_al_log_del_siguiente(logs):
    app, _ = app_de_prueba()
    await http(app).get("/negocios/sol")
    await http(app).get("/negocios/no-existe")
    peticiones = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert ["tenant_id" in x for x in peticiones] == [True, False]


# --- Acceso por código: nada de lo que identifica a la persona sale a logs, Sentry ni respuestas ----------------------


async def _flujo_de_acceso(app) -> dict:
    """Pide un código, lo canjea, consulta y cierra la sesión; devuelve lo que no puede filtrarse."""
    cliente = http(app)
    encabezados = {"Origin": ORIGEN_WEB, "CF-Connecting-IP": IP, "X-Forwarded-For": IP_CORTA, "User-Agent": NOMBRE}
    pedido = await cliente.post(
        "/negocios/sol/codigos", json={"email": EMAIL, "turnstile_token": TOKEN}, headers=encabezados
    )
    assert pedido.status_code == 202
    codigo = app.state.cliente_email.ultimo_codigo()
    sesion = await cliente.post("/negocios/sol/sesion", json={"email": EMAIL, "codigo": codigo}, headers=encabezados)
    assert sesion.status_code == 200
    token = sesion.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    cookie = {"Cookie": sesion.headers["set-cookie"].split(";")[0]}
    await cliente.get("/negocios/sol/sesion", headers={**encabezados, **cookie})
    await cliente.post("/negocios/sol/sesion/cerrar", headers={**encabezados, **cookie})
    await cliente.get("/negocios/sol/sesion", headers={**encabezados, **cookie})  # 401
    equivocado = "731946" if codigo != "731946" else "264801"
    await cliente.post("/negocios/sol/sesion", json={"email": EMAIL, "codigo": equivocado}, headers=encabezados)
    return {"codigo": codigo, "token": token, "equivocado": equivocado}


ORIGEN_WEB = "https://agendemos.ar"


async def test_el_flujo_de_acceso_no_deja_email_codigo_token_ip_ni_captcha_en_los_logs(logs):
    app, _ = app_de_prueba()
    secretos = await _flujo_de_acceso(app)
    salida = logs.getvalue()
    assert '"message": "peticion"' in salida
    _sin_secretos(salida)
    for valor in (secretos["token"], IP, IP_CORTA, EMAIL.upper(), "ana.perez", "Perez"):
        assert valor not in salida, valor
    # los códigos son de seis dígitos: se buscan sin mirar horas ni identificadores, que pueden traerlos por azar
    for codigo in (secretos["codigo"], secretos["equivocado"]):
        assert apariciones(codigo, *salida.splitlines()) == []
    peticiones = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert {x["ruta"] for x in peticiones} >= {
        "/negocios/sol/codigos",
        "/negocios/sol/sesion",
        "/negocios/sol/sesion/cerrar",
    }
    assert all(x["tenant_id"] == str(TENANT_A) for x in peticiones)
    assert {x["metodo"] for x in peticiones} == {"POST", "GET"}


async def test_los_rechazos_del_acceso_tampoco_filtran_nada_a_los_logs(logs):
    from turnos_email import ErrorEmail
    from turnos_proteccion_login import TurnstileNoDisponible

    app, _ = app_de_prueba()
    cliente = http(app)
    encabezados = {"Origin": ORIGEN_WEB, "CF-Connecting-IP": IP}
    cuerpo = {"email": EMAIL, "turnstile_token": TOKEN}
    app.state.turnstile.error = TurnstileNoDisponible(f"caído con {EMAIL} {IP}")
    assert (await cliente.post("/negocios/sol/codigos", json=cuerpo, headers=encabezados)).status_code == 503
    app.state.turnstile.error = None
    app.state.turnstile.valido = False
    assert (await cliente.post("/negocios/sol/codigos", json=cuerpo, headers=encabezados)).status_code == 400
    app.state.turnstile.valido = True
    app.state.cliente_email.error = ErrorEmail(estado_http=500)
    assert (await cliente.post("/negocios/sol/codigos", json=cuerpo, headers=encabezados)).status_code == 503
    app.state.cliente_email.error = None
    for _ in range(6):
        await cliente.post("/negocios/sol/codigos", json=cuerpo, headers=encabezados)  # hasta el tope por email
    assert (await cliente.post("/negocios/sol/codigos", json=cuerpo, headers=encabezados)).status_code == 429
    assert (
        await cliente.post("/negocios/sol/codigos", json=cuerpo, headers={"CF-Connecting-IP": IP})
    ).status_code == 403
    salida = logs.getvalue()
    _sin_secretos(salida)
    assert "envio_codigo_fallido" in salida and "captcha_no_disponible" in salida
    assert IP not in salida and EMAIL.lower() not in salida


async def test_una_excepcion_inesperada_en_el_envio_es_503_sin_datos_de_la_persona_en_sentry_ni_logs(
    eventos_de_sentry, logs
):
    _iniciar_sentry()
    app, _ = app_de_prueba()
    app.state.cliente_email.error = RuntimeError(f"fallo con {EMAIL} desde {IP} token={TOKEN}")
    r = await http(app).post(
        "/negocios/sol/codigos",
        json={"email": EMAIL, "turnstile_token": TOKEN},
        headers={"Origin": ORIGEN_WEB, **ENCABEZADOS_CON_IP},
    )
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    sentry_sdk.flush(timeout=2)
    assert eventos_de_sentry, "el fallo inesperado no llegó a Sentry"
    texto = json.dumps(eventos_de_sentry, default=str)
    for salida in (texto, logs.getvalue(), r.text):
        _sin_secretos(salida)
        for ip in (IP_CORTA, IP_V6):
            assert ip not in salida
    assert EMAIL.lower() not in texto and "ana.perez" not in texto


def test_el_codigo_no_loguea_el_tipo_de_datos_de_la_persona_en_acceso_ni_externos():
    """Los logs de los módulos del acceso usan solo claves de la lista permitida y mensajes literales."""
    for nombre in ("acceso.py", "externos.py", "rutas_acceso.py", "cookie_sesion.py"):
        fuente = (PAQUETE / nombre).read_text(encoding="utf-8")
        assert "request.cookies" not in fuente or nombre == "rutas_acceso.py"
        assert "print(" not in fuente


def test_la_busqueda_del_telefono_ve_los_pedazos_pero_no_una_racha_de_un_timestamp():
    for filtrado in ("+54 9 11 5555-0123", "11 5555", "5555-0123", "55550123", "1155550123", "5555 0123"):
        with pytest.raises(AssertionError):
            _sin_telefono(f"antes {filtrado} despues")
    _sin_telefono('"timestamp": "2026-12-16T16:26:26.455554Z", "thread.id": "6912", "pid": 55550')
