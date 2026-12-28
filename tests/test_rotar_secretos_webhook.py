"""Rotación de secretos de webhook cortos: base y Telegram simulados (sin red, sin base, sin credenciales reales).

Todos los valores secretos se generan en cada corrida con `secrets`: no hay ninguno literal en el repo.
"""

import importlib.util
import json
import logging
import re
import secrets
import sys
import uuid
from pathlib import Path

import asyncpg
import httpx
import pytest
from platform_notifications import TelegramAdapter

RAIZ = Path(__file__).resolve().parent.parent
LARGO_MINIMO = 64


def _cargar():
    spec = importlib.util.spec_from_file_location(
        "rotar_secretos_webhook", RAIZ / "scripts" / "rotar_secretos_webhook.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


LOCAL = {"PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1"}  # base local de desarrollo: sin TLS


@pytest.fixture(scope="module")
def rs():
    return _cargar()


def _token_bot() -> str:
    return f"{secrets.randbelow(10**9)}:{secrets.token_urlsafe(24)}"


class Transaccion:
    def __init__(self, base):
        self.base = base

    async def __aenter__(self):
        self.copia = dict(self.base.secretos)
        return self

    async def __aexit__(self, tipo, valor, traza):
        if tipo is not None:  # ROLLBACK: el Vault vuelve a como estaba
            self.base.secretos = self.copia
        return False


def _partes(texto):
    """`(texto del token sin webhook_secret, webhook_secret o None)`: lo que la base entrega por cada función."""
    if texto is None:
        return None, None
    try:
        datos = json.loads(texto)
    except ValueError:
        return texto, None
    if not isinstance(datos, dict):
        return texto, None
    secreto = datos.pop("webhook_secret", None)
    return json.dumps(datos), secreto if isinstance(secreto, str) and secreto else None


class Conexion:
    def __init__(self, base):
        self.base = base

    def transaction(self, readonly=False):
        return Transaccion(self.base)

    async def execute(self, sql, *args):
        return "SELECT 1"

    async def fetch(self, sql, *args):
        if self.base.falla_listado:
            raise OSError("base caída")
        return list(self.base.filas)

    async def fetchval(self, sql, *args):
        if "pg_try_advisory_xact_lock" in sql:
            return args[0] not in self.base.bloqueados
        if "get_integration_webhook_secret" in sql:
            # Como la base: el secreto del webhook vive aparte del token y solo lo entrega esta función.
            if self.base.falla_lectura:
                raise asyncpg.InterfaceError("conexión cerrada")
            self.base.lecturas_webhook.append(args[0])
            return _partes(self.base.secretos.get(args[0]))[1]
        if "get_integration_secret" in sql:
            if self.base.falla_lectura:
                raise asyncpg.InterfaceError("conexión cerrada")
            return _partes(self.base.secretos.get(args[0]))[0]
        if "store_tenant_integration" in sql:
            if self.base.falla_guardado:
                raise asyncpg.PostgresError()
            tenant, _tipo, config, texto = args
            integracion = next(f["id"] for f in self.base.filas if f["tenant_id"] == tenant)
            self.base.secretos[integracion] = texto
            self.base.guardados.append((tenant, json.loads(config), texto))
            return integracion
        raise AssertionError(f"SQL inesperado: {sql}")


class Adquisicion:
    def __init__(self, base):
        self.conn = Conexion(base)

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *args):
        return False


class Pool:
    def __init__(self, base):
        self.base = base
        self.cerrado = False

    def acquire(self, **_):
        return Adquisicion(self.base)

    async def close(self):
        self.cerrado = True


class Base:
    """Imita las tablas y el Vault: `filas` son las integraciones, `secretos` el texto cifrado de cada una."""

    def __init__(self):
        self.filas = []
        self.secretos = {}
        self.bloqueados = set()
        self.guardados = []
        self.falla_listado = False
        self.falla_lectura = False
        self.falla_guardado = False
        self.lecturas_webhook = []
        self.credenciales = {}  # id de integración -> (bot_token, secreto original)

    def agregar(self, largo_secreto, *, bot_token=None, config=None, texto=None, tenant=None):
        tenant = tenant or uuid.uuid4()
        integracion = uuid.uuid4()
        token = bot_token or _token_bot()
        secreto = secrets.token_urlsafe(100)[:largo_secreto] if largo_secreto else ""
        config = {"webhook_key": str(uuid.uuid4()), "bot_id": token.split(":")[0]} if config is None else config
        self.filas.append({"id": integracion, "tenant_id": tenant, "config": json.dumps(config)})
        self.secretos[integracion] = (
            json.dumps({"bot_token": token, "webhook_secret": secreto}) if texto is None else texto
        )
        self.credenciales[integracion] = (token, secreto)
        return tenant, integracion, token, secreto, config


class TelegramSimulado:
    def __init__(self, comportamiento="ok"):
        self.comportamiento = comportamiento
        self.pedidos = []

    def handler(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if callable(self.comportamiento):
            return self.comportamiento(pedido)
        if self.comportamiento == "timeout":
            raise httpx.ReadTimeout("sin respuesta", request=pedido)
        if self.comportamiento == "error":
            return httpx.Response(401, json={"ok": False, "error_code": 401, "description": "Unauthorized"})
        return httpx.Response(200, json={"ok": True, "result": True})

    def fabrica(self):
        cliente = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return lambda token: TelegramAdapter(token, cliente)


URL_BOT = "https://bot.ejemplo.test"


def _lector(rs, base):
    return rs.lector_de_credencial(Pool(base))


async def _correr(rs, base, telegram, *, aplicar):
    integraciones = await rs.listar_integraciones(Pool(base))
    return await rs.rotar(integraciones, URL_BOT, Pool(base), _lector(rs, base), telegram.fabrica(), aplicar=aplicar)


# ---------------------------------------------------------------------------
# el secreto del webhook se lee de su propia función, nunca del JSON del token
# ---------------------------------------------------------------------------
async def test_el_secreto_vigente_se_lee_con_la_funcion_del_webhook(rs):
    base = Base()
    _, integracion, _, secreto, _ = base.agregar(70)
    credencial = await _lector(rs, base)((await rs.listar_integraciones(Pool(base)))[0])
    assert base.lecturas_webhook == [integracion]
    assert credencial.largo_secreto == len(secreto) == 70


# ---------------------------------------------------------------------------
# simulación
# ---------------------------------------------------------------------------
async def test_simula_por_defecto_no_escribe_ni_llama_a_telegram(rs):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, token, secreto, _ = base.agregar(40)
    antes = dict(base.secretos)
    resultado = await _correr(rs, base, telegram, aplicar=False)
    assert [(i.estado, i.largo_anterior) for i in resultado.items] == [("pendiente", 40)]
    assert base.secretos == antes and base.guardados == [] and telegram.pedidos == []
    salida = rs.resumen_a_json(resultado, aplicar=False)
    assert secreto not in salida and token not in salida and "pendiente" in salida
    assert json.loads(salida)["modo"] == "simulacion"


# ---------------------------------------------------------------------------
# aplicar: éxito
# ---------------------------------------------------------------------------
async def test_aplicar_rota_guarda_y_registra_el_webhook(rs):
    base, telegram = Base(), TelegramSimulado()
    tenant, integracion, token, viejo, config = base.agregar(30)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.fallidos, resultado.ya_bien) == (1, 0, 0)
    guardado = json.loads(base.secretos[integracion])
    nuevo = guardado["webhook_secret"]
    assert 64 <= len(nuevo) <= 256 and re.fullmatch(r"[A-Za-z0-9_-]+", nuevo) and nuevo != viejo
    assert guardado["bot_token"] == token
    ((tenant_guardado, config_guardada, _),) = base.guardados
    assert tenant_guardado == tenant and config_guardada == config  # la config no secreta se conserva
    (pedido,) = telegram.pedidos
    assert pedido.url.path == f"/bot{token}/setWebhook"
    cuerpo = json.loads(pedido.content)
    assert cuerpo == {"url": f"{URL_BOT}/api/bot/telegram/{config['webhook_key']}", "secret_token": nuevo}
    salida = rs.resumen_a_json(resultado, aplicar=True)
    for valor in (viejo, nuevo, token):
        assert valor not in salida


async def test_dos_corridas_la_segunda_no_vuelve_a_rotar(rs):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, *_ = base.agregar(10)
    await _correr(rs, base, telegram, aplicar=True)
    tras_primera = base.secretos[integracion]
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.ya_bien) == (0, 1)
    assert base.secretos[integracion] == tras_primera and len(telegram.pedidos) == 1


async def test_sin_negocios_afectados_termina_bien(rs):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(64)
    base.agregar(120)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.fallidos, resultado.ya_bien) == (0, 0, 2)
    vacio = await _correr(rs, Base(), telegram, aplicar=True)
    assert vacio.items == [] and telegram.pedidos == []


@pytest.mark.parametrize(("largo", "debe_rotar"), [(0, True), (1, True), (63, True), (64, False), (65, False)])
async def test_valores_en_el_borde(rs, largo, debe_rotar):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(largo)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados == 1) is debe_rotar and resultado.fallidos == 0
    assert len(telegram.pedidos) == (1 if debe_rotar else 0)


# ---------------------------------------------------------------------------
# aplicar: fallas
# ---------------------------------------------------------------------------
async def test_error_de_la_api_restaura_el_secreto_y_no_frena_a_los_demas(rs):
    base = Base()
    _, rota, token_malo, *_ = base.agregar(20)
    _, sana, *_ = base.agregar(20)
    telegram = TelegramSimulado(
        lambda p: (
            httpx.Response(401, json={"ok": False, "error_code": 401, "description": "Unauthorized"})
            if token_malo in str(p.url)
            else httpx.Response(200, json={"ok": True, "result": True})
        )
    )
    original = base.secretos[rota]
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.fallidos) == (1, 1)
    assert base.secretos[rota] == original  # revertido
    assert json.loads(base.secretos[sana])["webhook_secret"] != base.credenciales[sana][1]
    fallido = next(i for i in resultado.items if i.estado == "fallido")
    assert fallido.motivo == "telegram_401"
    # una segunda corrida lo vuelve a intentar
    telegram.comportamiento = "ok"
    otra = await _correr(rs, base, telegram, aplicar=True)
    assert (otra.rotados, otra.ya_bien) == (1, 1)


async def test_timeout_de_telegram_deja_el_secreto_anterior(rs):
    base, telegram = Base(), TelegramSimulado("timeout")
    _, integracion, *_ = base.agregar(12)
    original = base.secretos[integracion]
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [(i.estado, i.motivo) for i in resultado.items] == [("fallido", "telegram_red")]
    assert base.secretos[integracion] == original


async def test_la_descripcion_de_telegram_no_filtra_el_secreto(rs):
    base = Base()
    base.agregar(12)

    def repetir_el_secreto(pedido):
        nuevo = json.loads(pedido.content)["secret_token"]
        return httpx.Response(400, json={"ok": False, "error_code": 400, "description": f"mal {nuevo}"})

    resultado = await _correr(rs, base, TelegramSimulado(repetir_el_secreto), aplicar=True)
    assert resultado.items[0].motivo == "telegram_400"
    assert "mal" not in rs.resumen_a_json(resultado, aplicar=True)


async def test_falla_del_almacen_al_guardar_no_llama_a_telegram(rs):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, *_ = base.agregar(12)
    base.falla_guardado = True
    original = base.secretos[integracion]
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [(i.estado, i.motivo) for i in resultado.items] == [("fallido", "almacen_secretos")]
    assert telegram.pedidos == [] and base.secretos[integracion] == original


async def test_falla_de_la_base_al_leer_es_un_fallo_del_negocio(rs):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(12)
    base.agregar(12)
    base.falla_lectura = True
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [i.estado for i in resultado.items] == ["fallido", "fallido"]
    assert telegram.pedidos == []


async def test_el_listado_con_la_base_caida_es_un_error_de_dominio(rs):
    base = Base()
    base.falla_listado = True
    with pytest.raises(rs.ErrorRotacion) as error:
        await rs.listar_integraciones(Pool(base))
    assert error.value.codigo == "base_inaccesible"


# ---------------------------------------------------------------------------
# casos de entrada inválida, duplicados y concurrencia
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "texto",
    [
        "no es json",
        "[1, 2]",
        "null",
        json.dumps({"webhook_secret": "corto"}),
        json.dumps({"bot_token": "", "webhook_secret": "corto"}),
    ],
)
async def test_credencial_ilegible_se_informa_sin_tocar_nada(rs, texto):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, *_ = base.agregar(5, texto=texto)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [(i.estado, i.motivo) for i in resultado.items] == [("fallido", "credencial_invalida")]
    assert base.secretos[integracion] == texto and telegram.pedidos == []


@pytest.mark.parametrize("webhook", [None, 123, ""])
async def test_token_sin_secreto_de_webhook_guardado_se_rota(rs, webhook):
    """Un negocio con el token pero sin secreto del webhook guardado aparte queda sin bot: se le genera uno."""
    base, telegram = Base(), TelegramSimulado()
    texto = json.dumps({"bot_token": _token_bot(), "webhook_secret": webhook})
    _, integracion, *_ = base.agregar(5, texto=texto)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.fallidos) == (1, 0)
    assert len(json.loads(base.secretos[integracion])["webhook_secret"]) >= LARGO_MINIMO


async def test_secret_inexistente_se_informa(rs):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, *_ = base.agregar(5)
    del base.secretos[integracion]
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert resultado.items[0].motivo == "credencial_invalida"


@pytest.mark.parametrize("config", [{}, {"webhook_key": "no-es-uuid"}, {"webhook_key": 5}])
async def test_webhook_key_invalida_no_rota(rs, config):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(5, config=config)
    for aplicar in (False, True):
        resultado = await _correr(rs, base, telegram, aplicar=aplicar)
        assert [(i.estado, i.motivo) for i in resultado.items] == [("fallido", "webhook_key_invalida")]
    assert telegram.pedidos == []


async def test_el_mismo_bot_en_dos_negocios_no_se_rota(rs):
    base, telegram = Base(), TelegramSimulado()
    token = _token_bot()
    base.agregar(5, bot_token=token)
    base.agregar(5, bot_token=token)
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [i.motivo for i in resultado.items] == ["bot_repetido", "bot_repetido"]
    assert telegram.pedidos == []


async def test_el_listado_descarta_filas_repetidas(rs):
    base = Base()
    base.agregar(5)
    base.filas.append(dict(base.filas[0]))
    assert len(await rs.listar_integraciones(Pool(base))) == 1


async def test_config_ilegible_en_el_listado_no_corta(rs):
    base = Base()
    base.agregar(5)
    base.filas[0]["config"] = "{no es json"
    (integracion,) = await rs.listar_integraciones(Pool(base))
    assert integracion.config == {}


async def test_con_el_candado_ocupado_no_rota(rs):
    base, telegram = Base(), TelegramSimulado()
    tenant, integracion, *_ = base.agregar(5)
    base.bloqueados.add(f"rotar_webhook:{tenant}")
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert [(i.estado, i.motivo) for i in resultado.items] == [("fallido", "ocupado")]
    assert telegram.pedidos == []


async def test_si_otra_corrida_ya_lo_roto_no_se_vuelve_a_rotar(rs):
    base, telegram = Base(), TelegramSimulado()
    _, integracion, token, _, _ = base.agregar(5)
    integraciones = await rs.listar_integraciones(Pool(base))
    lector = _lector(rs, base)
    lecturas = []

    async def lector_con_carrera(item):
        lecturas.append(1)
        if len(lecturas) == 2:  # la relectura bajo el candado ve el secreto que otra corrida dejó
            base.secretos[integracion] = json.dumps({"bot_token": token, "webhook_secret": secrets.token_urlsafe(64)})
        return await lector(item)

    resultado = await rs.rotar(
        integraciones, URL_BOT, Pool(base), lector_con_carrera, telegram.fabrica(), aplicar=False
    )
    assert resultado.pendientes == 1
    resultado = await rs.rotar(integraciones, URL_BOT, Pool(base), lector_con_carrera, telegram.fabrica(), aplicar=True)
    assert (resultado.ya_bien, resultado.rotados) == (1, 0)
    assert telegram.pedidos == []


# ---------------------------------------------------------------------------
# secretos fuera de la salida y de los logs
# ---------------------------------------------------------------------------
async def test_ningun_valor_secreto_aparece_en_logs_ni_en_la_salida(rs, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    base = Base()
    valores = []
    for largo in (10, 20, 30):
        _, _integracion, token, viejo, _ = base.agregar(largo)
        valores += [token, viejo]
    telegram = TelegramSimulado(
        lambda p: (
            httpx.Response(200, json={"ok": True, "result": True})
            if valores[0] in str(p.url)
            else httpx.Response(500, json={"ok": False, "error_code": 500, "description": "boom"})
        )
    )
    resultado = await _correr(rs, base, telegram, aplicar=True)
    assert (resultado.rotados, resultado.fallidos) == (1, 2)
    nuevos = [json.loads(t)["webhook_secret"] for t in base.secretos.values()]
    texto = rs.resumen_a_json(resultado, aplicar=True) + caplog.text + capsys.readouterr().out
    for valor in valores + nuevos + [json.loads(p.content)["secret_token"] for p in telegram.pedidos]:
        assert valor not in texto
    assert repr(rs.Credencial({"bot_token": valores[0]})) == "Credencial()"


async def test_resumen_ordena_las_cuentas(rs):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(10)
    base.agregar(100)
    resumen = json.loads(rs.resumen_a_json(await _correr(rs, base, telegram, aplicar=True), aplicar=True))
    assert (resumen["rotados"], resumen["fallidos"], resumen["ya_bien"], resumen["pendientes"]) == (1, 0, 1, 0)
    assert len(resumen["items"]) == 1  # los que ya estaban bien no se listan


def test_el_secreto_generado_cumple_el_formato_del_panel(rs):
    from platform_admin.integraciones import _RE_WEBHOOK_SECRET

    generados = {rs.generar_secreto() for _ in range(50)}
    assert len(generados) == 50
    assert all(_RE_WEBHOOK_SECRET.fullmatch(s) and len(s) >= LARGO_MINIMO for s in generados)


def test_el_minimo_es_el_del_bot(rs):
    from turnos_bot.webhook import LARGO_MINIMO_SECRETO_WEBHOOK

    assert rs.LARGO_MINIMO_SECRETO_WEBHOOK == LARGO_MINIMO_SECRETO_WEBHOOK == LARGO_MINIMO


# ---------------------------------------------------------------------------
# línea de comandos
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "   ",
        "http://bot.ejemplo.test",
        "https://",
        "https://u:p@bot.ejemplo.test",
        "https://b.test/ruta",
        "https://b.test?x=1",
        "https://b.test#f",
        "https://b.test:abc",
        "ftp://b.test",
        "bot.ejemplo.test",
    ],
)
def test_url_invalida(rs, url):
    with pytest.raises(rs.ErrorRotacion) as error:
        rs.validar_url_bot(url)
    assert error.value.codigo == "url_invalida"


def test_url_valida_sin_barra_final(rs):
    assert rs.validar_url_bot("https://bot.ejemplo.test/") == "https://bot.ejemplo.test"
    assert rs.validar_url_bot("https://bot.ejemplo.test:8443") == "https://bot.ejemplo.test:8443"


async def test_principal_sin_url_o_sin_configuracion_sale_con_2(rs, capsys):
    assert await rs.principal([], {}) == 2
    assert "error url_invalida" in capsys.readouterr().err
    assert await rs.principal(["--url-bot", URL_BOT], {}) == 2
    assert "error falta_configuracion" in capsys.readouterr().err
    assert await rs.principal(["--desconocido"], {}) == 2


async def test_principal_con_base_inaccesible_sale_con_2(rs, monkeypatch, capsys):
    async def falla(*_, **__):
        raise OSError("sin ruta con usuario:clave@host")

    monkeypatch.setattr(rs, "crear_pool", falla)
    env = {
        **LOCAL,
        "ROTAR_WEBHOOK_ADMIN_URL": "postgresql://x@localhost/db",
        "ROTAR_WEBHOOK_BOT_URL": "postgresql://y@localhost/db",
    }
    assert await rs.principal(["--url-bot", URL_BOT], env) == 2
    err = capsys.readouterr().err
    assert "error base_inaccesible" in err and "clave" not in err


async def test_ejecutar_simula_y_aplica_con_codigos_de_salida(rs, monkeypatch, capsys):
    base, telegram = Base(), TelegramSimulado()
    base.agregar(5)
    pools = []

    async def abrir(dsn, **_):
        pools.append(Pool(base))
        return pools[-1]

    monkeypatch.setattr(rs, "crear_pool", abrir)
    env = {
        **LOCAL,
        "ROTAR_WEBHOOK_ADMIN_URL": "postgresql://a@localhost/db",
        "ROTAR_WEBHOOK_BOT_URL": "postgresql://b@localhost/db",
    }
    argumentos = rs._parser().parse_args(["--url-bot", URL_BOT])
    assert await rs._ejecutar(argumentos, env, telegram.fabrica()) == 0
    assert json.loads(capsys.readouterr().out)["pendientes"] == 1 and telegram.pedidos == []
    assert all(p.cerrado for p in pools)

    argumentos = rs._parser().parse_args(["--url-bot", URL_BOT, "--aplicar"])
    telegram.comportamiento = "error"
    assert await rs._ejecutar(argumentos, env, telegram.fabrica()) == 1
    telegram.comportamiento = "ok"
    assert await rs._ejecutar(argumentos, env, telegram.fabrica()) == 0
    assert await rs._ejecutar(argumentos, env, telegram.fabrica()) == 0  # idempotente


@pytest.mark.parametrize("sufijo", ["", "?sslmode=require", "?sslmode=verify-full"])
async def test_abrir_la_base_exige_tls_verificado_y_no_filtra_la_url(rs, sufijo):
    clave = secrets.token_urlsafe(12)
    url = f"postgresql://postgres:{clave}@db.ejemplo.test:5432/postgres{sufijo}"
    with pytest.raises(rs.ErrorRotacion) as error:
        await rs._abrir_pool({"ROTAR_DATABASE_URL": url}, "ROTAR_DATABASE_URL")
    assert error.value.codigo == "falta_configuracion"
    assert "verify-full" in str(error.value)
    assert clave not in str(error.value)
