"""Pedir un código, canjearlo por una sesión en cookie, consultarla y cerrarla: cada camino y cada código de error.

La base es el doble en memoria de `soporte_acceso`; lo que depende de SQL (conteos por hora, vencimientos, unicidad,
grants, RLS con el rol real) está en `test_integracion_acceso`.
"""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import uuid
from http.cookies import SimpleCookie

import asyncpg
import httpx
import pytest
from turnos_email import ClienteEmail, ErrorEmail
from turnos_observabilidad.testing import apariciones
from turnos_proteccion_login import ConfigIp, TurnstileNoDisponible, VerificadorTurnstile

from web_backend import acceso, consultas_acceso, cookie_sesion, externos
from web_backend.tests.soporte import (
    CLAVE_HMAC,
    ORIGEN,
    TENANT_A,
    TENANT_B,
    app_de_prueba,
    config_prueba,
    http,
)

EMAIL = "Ana.Perez@Ejemplo.test"
EMAIL_NORMALIZADO = "ana.perez@ejemplo.test"
IP = "203.0.113.10"
CAPTCHA = "captcha-" + secrets.token_hex(4)
COOKIE_A = cookie_sesion.nombre(TENANT_A)
COOKIE_B = cookie_sesion.nombre(TENANT_B)


def _encabezados(ip: str = IP, origen: str | None = ORIGEN) -> dict:
    encabezados = {"CF-Connecting-IP": ip}
    if origen is not None:
        encabezados["Origin"] = origen
    return encabezados


async def _pedir(cliente, *, email=EMAIL, slug="sol", captcha=CAPTCHA, ip=IP):
    cuerpo = {"email": email}
    if captcha is not None:
        cuerpo["turnstile_token"] = captcha
    return await cliente.post(f"/negocios/{slug}/codigos", json=cuerpo, headers=_encabezados(ip))


async def _entrar(cliente, codigo, *, email=EMAIL, slug="sol", ip=IP):
    return await cliente.post(
        f"/negocios/{slug}/sesion", json={"email": email, "codigo": codigo}, headers=_encabezados(ip)
    )


def _token_de(respuesta, nombre: str = COOKIE_A) -> str:
    return SimpleCookie(respuesta.headers["set-cookie"])[nombre].value


def _con_cookie(token: str, nombre: str = COOKIE_A, **otros) -> dict:
    return {"Cookie": f"{nombre}={token}", **otros}


async def _sesion_abierta(app, *, slug="sol", email=EMAIL):
    """Pide un código y lo canjea: devuelve el token de la cookie."""
    cliente = http(app)
    assert (await _pedir(cliente, email=email, slug=slug)).status_code == 202
    r = await _entrar(cliente, app.state.cliente_email.ultimo_codigo(), email=email, slug=slug)
    assert r.status_code == 200
    return _token_de(r, cookie_sesion.nombre(TENANT_A if slug == "sol" else TENANT_B))


def _acciones(pool) -> list[str]:
    return [a["accion"] for a in pool.conn.acceso.auditoria]


def _equivocado(correcto: str) -> str:
    return "000000" if correcto != "000000" else "111111"


# --- POST /codigos: lo que genera y lo que guarda ------------------------------------------------------------------


async def test_pedir_un_codigo_envia_seis_digitos_y_guarda_solo_sus_hashes():
    app, pool = app_de_prueba()
    r = await _pedir(http(app))
    assert r.status_code == 202
    assert r.json() == {"estado": "enviado", "vigencia_minutos": 10}
    (enviado,) = app.state.cliente_email.enviados
    assert enviado["destino"] == EMAIL_NORMALIZADO
    codigo = app.state.cliente_email.ultimo_codigo()
    assert len(codigo) == 6 and codigo.isdigit()
    (fila,) = pool.conn.acceso.codigos
    assert fila["tenant_id"] == TENANT_A
    assert fila["codigo_hash"] == acceso.hash_codigo(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO, codigo)
    assert fila["email_hash"] == acceso.hash_email(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO)
    assert fila["ip_hash"] == acceso.hash_ip(CLAVE_HMAC, TENANT_A, IP)
    # Ni el código, ni el email, ni la IP quedan en claro en lo que se guarda.
    guardado = repr(fila)
    assert EMAIL_NORMALIZADO not in guardado and IP not in guardado
    assert apariciones(codigo, fila) == []  # sin mirar hashes, ids ni fechas, que pueden traer sus dígitos por azar
    assert (fila["intentos"], fila["usado"], fila["vencido"]) == (0, False, False)


def test_los_hashes_son_hmac_con_la_clave_del_servicio_y_no_coinciden_entre_negocios_ni_usos():
    h = acceso.hash_email(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO)
    esperado = hmac.new(CLAVE_HMAC.encode(), f"email\x00{TENANT_A}\x00{EMAIL_NORMALIZADO}".encode(), hashlib.sha256)
    assert len(h) == 64 and h == esperado.hexdigest()
    assert h != acceso.hash_email(secrets.token_hex(24), TENANT_A, EMAIL_NORMALIZADO)  # otra clave
    assert h != acceso.hash_email(CLAVE_HMAC, TENANT_B, EMAIL_NORMALIZADO)  # otro negocio
    assert h != acceso.hash_ip(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO)  # otro uso
    uno = acceso.hash_codigo(CLAVE_HMAC, TENANT_A, "a@b.cd", "123456")
    assert uno != acceso.hash_codigo(CLAVE_HMAC, TENANT_A, "e@f.gh", "123456")


def test_el_codigo_sale_de_secrets_con_ceros_a_la_izquierda(monkeypatch):
    pedidos: list[int] = []

    def fijo(tope):
        pedidos.append(tope)
        return 42

    monkeypatch.setattr(acceso.secrets, "randbelow", fijo)
    assert acceso.generar_codigo() == "000042" and pedidos == [10**6]


def test_el_codigo_y_el_token_no_usan_random():
    import ast
    import inspect

    fuente = inspect.getsource(acceso)
    modulos = {n.names[0].name for n in ast.walk(ast.parse(fuente)) if isinstance(n, ast.Import)}
    assert "random" not in modulos and "secrets" in modulos
    token = acceso.generar_token()
    assert len(token) == 43 and acceso.token_con_forma_valida(token) and token != acceso.generar_token()


async def test_la_respuesta_es_identica_exista_o_no_el_email_y_en_los_dos_casos_se_envia_un_codigo():
    app, pool = app_de_prueba()
    ficha = uuid.uuid4()
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = ficha
    cliente = http(app)
    existente = await _pedir(cliente, email=EMAIL)
    inexistente = await _pedir(cliente, email="otra.persona@ejemplo.test")
    assert (existente.status_code, existente.json()) == (inexistente.status_code, inexistente.json())
    assert set(existente.headers) == set(inexistente.headers)
    assert [e["destino"] for e in app.state.cliente_email.enviados] == [EMAIL_NORMALIZADO, "otra.persona@ejemplo.test"]
    # Si la ficha ya se conoce al pedir el código, el código queda ligado a ella (así se borra al anonimizarla).
    assert [c["end_customer_id"] for c in pool.conn.acceso.codigos] == [ficha, None]


async def test_pedir_un_codigo_audita_con_el_actor_del_contexto_y_sin_datos_personales():
    app, pool = app_de_prueba()
    ficha = uuid.uuid4()
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = ficha
    await _pedir(http(app))
    await _pedir(http(app), email="nueva@ejemplo.test")
    primera, segunda = pool.conn.acceso.auditoria
    assert (primera["accion"], primera["entidad"]) == ("web_codigo_pedido", "codigos_web")
    assert primera["tenant"] == str(TENANT_A) and primera["actor"] == str(ficha)
    assert segunda["actor"] is None  # todavía no hay ficha: no hay quién sea el actor
    assert primera["metadata"] is None and segunda["metadata"] is None


@pytest.mark.parametrize(
    "email", ["sin-arroba", "a@b", "a b@c.de", "ñandú@ejemplo.test", "a@b.cd\nBcc: x@y.zz", "@x.yz"]
)
async def test_un_email_sin_forma_de_email_es_422_y_no_se_hace_nada(email):
    app, pool = app_de_prueba()
    r = await _pedir(http(app), email=email)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"
    assert email not in r.text
    assert app.state.turnstile.consultas == [] and pool.conn.acceso.codigos == []


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"email": 5},
        {"email": "a@b.cd", "extra": 1},
        {"email": "a@b.cd", "turnstile_token": "x" * 4097},
        {"email": "a" * 400 + "@b.cd"},
    ],
)
async def test_un_cuerpo_invalido_es_422_parametros_invalidos_sin_repetir_lo_recibido(cuerpo):
    app, pool = app_de_prueba()
    r = await http(app).post("/negocios/sol/codigos", json=cuerpo, headers=_encabezados())
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert "x" * 50 not in r.text and "a" * 50 not in r.text
    assert pool.conn.acceso.codigos == []


async def test_un_cuerpo_demasiado_grande_es_413():
    app, _ = app_de_prueba()
    r = await http(app).post(
        "/negocios/sol/codigos", content=b'{"email": "' + b"a" * 20_000 + b'"}', headers=_encabezados()
    )
    assert r.status_code == 413 and r.json()["detail"]["codigo"] == "cuerpo_demasiado_grande"


@pytest.mark.parametrize("slug", ["no-existe", "Slug_Raro", "admin"])
async def test_un_negocio_que_no_resuelve_es_404_y_no_se_consulta_el_captcha(slug):
    app, pool = app_de_prueba()
    r = await _pedir(http(app), slug=slug)
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_disponible"
    assert app.state.turnstile.consultas == [] and pool.conn.acceso.codigos == []


# --- POST /codigos: Turnstile ----------------------------------------------------------------------------------


async def test_turnstile_recibe_el_token_y_la_ip_real_del_visitante():
    app, _ = app_de_prueba()
    await _pedir(http(app), ip="198.51.100.7")
    assert app.state.turnstile.consultas == [(CAPTCHA, "198.51.100.7")]


async def test_turnstile_se_consulta_con_la_action_del_formulario_de_pedir_codigo():
    app, _ = app_de_prueba()
    await _pedir(http(app))
    assert app.state.turnstile.acciones == ["pedir_codigo"]


async def test_con_el_verificador_real_un_token_de_otro_dominio_se_rechaza():
    app, pool = app_de_prueba()
    app.state.turnstile = VerificadorTurnstile(
        "secreto-de-prueba",
        httpx.MockTransport(
            lambda r: httpx.Response(200, json={"success": True, "action": "pedir_codigo", "hostname": "otro.test"})
        ),
        reutilizar_cliente=True,
        hostname_esperado="agendemos.ar",
    )
    r = await _pedir(http(app))
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert pool.conn.acceso.codigos == []


async def test_con_turnstile_invalido_no_se_genera_ni_se_guarda_ni_se_envia_nada():
    app, pool = app_de_prueba()
    app.state.turnstile.valido = False
    r = await _pedir(http(app))
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert pool.conn.acceso.codigos == [] and pool.conn.acceso.auditoria == []
    assert app.state.cliente_email.enviados == []
    assert "BEGIN" not in pool.conn.bitacora  # ni siquiera se abrió una transacción de escritura


async def test_sin_token_de_captcha_el_verificador_decide():
    app, _ = app_de_prueba()
    app.state.turnstile.valido = False
    r = await _pedir(http(app), captcha=None)
    assert r.status_code == 400 and app.state.turnstile.consultas == [(None, IP)]


async def test_si_turnstile_no_responde_falla_cerrado_con_503_y_retry_after():
    app, pool = app_de_prueba()
    app.state.turnstile.error = TurnstileNoDisponible("sin red")
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert r.headers["retry-after"] == "5"
    assert pool.conn.acceso.codigos == [] and app.state.cliente_email.enviados == []


async def test_si_turnstile_tarda_mas_que_el_plazo_se_corta_y_da_503(monkeypatch):
    monkeypatch.setattr(externos, "TIMEOUT_CAPTCHA_SEG", 0.05)
    app, pool = app_de_prueba()
    app.state.turnstile.demora = 5.0
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert pool.conn.acceso.codigos == []


def _verificador_real(handler) -> VerificadorTurnstile:
    return VerificadorTurnstile("secreto-de-prueba", httpx.MockTransport(handler), reutilizar_cliente=True)


@pytest.mark.parametrize(
    ("respuesta", "estado", "codigo"),
    [
        (lambda r: httpx.Response(200, json={"success": False}), 400, "turnstile_invalido"),
        (lambda r: httpx.Response(200, json={"success": True, "action": "pedir_codigo"}), 202, None),
        (lambda r: httpx.Response(200, json={"success": True, "action": "denunciar"}), 400, "turnstile_invalido"),
        (lambda r: httpx.Response(200, json={"success": True}), 400, "turnstile_invalido"),
        (lambda r: httpx.Response(502), 503, "turnstile_no_disponible"),
        (lambda r: httpx.Response(200, content=b"no es json"), 503, "turnstile_no_disponible"),
    ],
)
async def test_con_el_verificador_real_cada_respuesta_de_cloudflare_tiene_su_resultado(respuesta, estado, codigo):
    app, _ = app_de_prueba()
    app.state.turnstile = _verificador_real(respuesta)
    r = await _pedir(http(app))
    assert r.status_code == estado
    if codigo:
        assert r.json()["detail"]["codigo"] == codigo


async def test_con_el_verificador_real_un_corte_de_red_da_503():
    def sin_red(request):
        raise httpx.ConnectTimeout("sin respuesta")

    app, pool = app_de_prueba()
    app.state.turnstile = _verificador_real(sin_red)
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert pool.conn.acceso.codigos == []


# --- POST /codigos: el envío del email ---------------------------------------------------------------------------


async def test_el_email_se_envia_despues_de_cerrar_la_transaccion_y_el_captcha_antes_de_abrirla():
    app, pool = app_de_prueba()
    await _pedir(http(app))
    bitacora = pool.conn.bitacora
    assert bitacora.index("turnstile") < bitacora.index("BEGIN")
    antes_del_email = bitacora[: bitacora.index("email")]
    assert antes_del_email.count("BEGIN") == antes_del_email.count("COMMIT") == 1


@pytest.mark.parametrize(
    "error",
    [
        ErrorEmail(),
        ErrorEmail(estado_http=503),
        ErrorEmail(estado_http=429, retry_after=3),
        ErrorEmail(estado_http=422),
    ],
)
async def test_si_resend_falla_la_respuesta_es_503_igual_para_todos_los_emails_y_sin_filtrar_nada(error):
    app, pool = app_de_prueba()
    app.state.cliente_email.error = error
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = uuid.uuid4()
    cliente = http(app)
    existente = await _pedir(cliente, email=EMAIL)
    inexistente = await _pedir(cliente, email="otra.persona@ejemplo.test")
    for r in (existente, inexistente):
        assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
        assert r.headers["retry-after"] == "5"
    assert existente.json() == inexistente.json()
    assert EMAIL_NORMALIZADO not in existente.text


async def test_si_resend_falla_no_hay_codigo_enviado_y_el_pedido_nunca_se_activa():
    app, pool = app_de_prueba()
    app.state.cliente_email.error = ErrorEmail(estado_http=500)
    await _pedir(http(app))
    assert app.state.cliente_email.enviados == []
    (fila,) = pool.conn.acceso.codigos  # queda registrado (cuenta para la IP) pero nunca se activó
    assert (fila["activado"], fila["usado"]) == (False, True)


async def test_si_resend_falla_el_codigo_anterior_sigue_vigente():
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    app.state.cliente_email.error = ErrorEmail(estado_http=503)
    r = await _pedir(cliente)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    app.state.cliente_email.error = None
    assert (await _entrar(cliente, anterior)).status_code == 200


async def test_seis_fallos_seguidos_de_resend_no_agotan_el_tope_por_email_y_al_volver_el_servicio_se_puede_pedir():
    app, pool = app_de_prueba()
    cliente = http(app)
    app.state.cliente_email.error = ErrorEmail(estado_http=500)
    estados = [(await _pedir(cliente)).status_code for _ in range(6)]
    assert estados == [503] * 6
    app.state.cliente_email.error = None
    assert (await _pedir(cliente)).status_code == 202
    assert len(app.state.cliente_email.enviados) == 1


async def test_con_envios_exitosos_el_tope_de_cinco_por_hora_se_mantiene_aunque_haya_fallos_en_el_medio():
    app, _ = app_de_prueba()
    cliente = http(app)
    cuerpo = []
    for n in range(7):
        app.state.cliente_email.error = ErrorEmail() if n in (1, 4) else None
        cuerpo.append((await _pedir(cliente)).status_code)
    assert cuerpo == [202, 503, 202, 202, 503, 202, 202]  # cinco exitosos
    app.state.cliente_email.error = None
    r = await _pedir(cliente)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"


async def test_un_pedido_con_envio_fallido_sigue_contando_para_el_tope_por_ip():
    app, _ = app_de_prueba(config=config_prueba(limite_codigos_por_ip=3))
    cliente = http(app)
    app.state.cliente_email.error = ErrorEmail()
    for n in range(3):
        assert (await _pedir(cliente, email=f"p{n}@ejemplo.test")).status_code == 503
    app.state.cliente_email.error = None
    r = await _pedir(cliente, email="otra@ejemplo.test")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"


async def test_un_pedido_con_envio_fallido_sigue_contando_para_el_tope_general():
    app, pool = app_de_prueba(config=config_prueba(limite_codigos_por_email=5, limite_codigos_por_email_total=6))
    cliente = http(app)
    app.state.cliente_email.error = ErrorEmail()
    assert [(await _pedir(cliente, ip=f"198.51.100.{n + 1}")).status_code for n in range(6)] == [503] * 6
    assert len(pool.conn.acceso.globales_de_email()) == 6
    app.state.cliente_email.error = None
    r = await _pedir(cliente, ip="198.51.100.50")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"


async def test_si_falla_el_abandono_del_pedido_la_respuesta_es_la_del_envio_y_el_anterior_sigue_vigente(monkeypatch):
    async def base_caida(*_args, **_kwargs):
        raise asyncpg.InterfaceError("conexión cortada")

    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    app.state.cliente_email.error = ErrorEmail()
    monkeypatch.setattr(acceso, "abandonar_codigo", base_caida)
    r = await _pedir(cliente)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    assert "conexión" not in r.text
    assert (await _entrar(cliente, anterior)).status_code == 200


async def test_durante_el_envio_el_codigo_anterior_sigue_entrando_y_el_nuevo_todavia_no():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    vistos: dict = {}

    async def durante(_texto: str) -> None:
        nuevo = re.search(r"\b(\d{6})\b", _texto).group(1)  # type: ignore[union-attr]
        vistos["nuevo_antes"] = (await _entrar(cliente, nuevo)).status_code if nuevo != anterior else 401
        vistos["anterior"] = (await _entrar(cliente, anterior)).status_code

    app.state.cliente_email.durante_envio = durante
    assert (await _pedir(cliente)).status_code == 202
    assert vistos == {"nuevo_antes": 401, "anterior": 200}


async def test_durante_el_envio_el_pedido_pendiente_ocupa_un_lugar_del_tope_por_email_para_no_saltarlo_en_paralelo():
    app, _ = app_de_prueba(config=config_prueba(limite_codigos_por_email=1))
    cliente = http(app)
    vistos: dict = {}

    async def durante(_texto: str) -> None:
        r = await _pedir(cliente, ip="198.51.100.9")
        vistos["paralelo"] = (r.status_code, r.json()["detail"]["codigo"])

    app.state.cliente_email.durante_envio = durante
    assert (await _pedir(cliente)).status_code == 202
    assert vistos["paralelo"] == (429, "demasiados_pedidos")


async def test_un_pedido_pendiente_de_mas_de_dos_minutos_ya_no_cuenta_para_el_email():
    app, pool = app_de_prueba(config=config_prueba(limite_codigos_por_email=1))
    cliente = http(app)

    async def cancelado(_texto: str) -> None:
        raise asyncio.CancelledError

    app.state.cliente_email.durante_envio = cancelado
    with pytest.raises(asyncio.CancelledError):
        await _pedir(cliente)
    app.state.cliente_email.durante_envio = None
    (fila,) = pool.conn.acceso.codigos
    assert fila["activado"] is False
    assert (await _pedir(cliente, ip="198.51.100.8")).status_code == 429  # todavía reciente: se asume en curso
    fila["edad_seg"] = 121
    assert (await _pedir(cliente, ip="198.51.100.8")).status_code == 202


async def test_una_cancelacion_durante_el_envio_deja_el_codigo_anterior_vigente():
    app, pool = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()

    async def cancelado(_texto: str) -> None:
        raise asyncio.CancelledError

    app.state.cliente_email.durante_envio = cancelado
    with pytest.raises(asyncio.CancelledError):
        await _pedir(cliente, ip="198.51.100.8")
    app.state.cliente_email.durante_envio = None
    assert [c["activado"] for c in pool.conn.acceso.codigos] == [True, False]
    assert (await _entrar(cliente, anterior)).status_code == 200


@pytest.mark.parametrize("error", [RuntimeError("explotó"), ValueError("raro"), TimeoutError()])
async def test_una_excepcion_inesperada_en_el_envio_es_503_con_codigo_y_deja_el_anterior_vigente(error):
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    app.state.cliente_email.error = error
    r = await _pedir(cliente)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    assert "explotó" not in r.text and "raro" not in r.text
    app.state.cliente_email.error = None
    assert (await _entrar(cliente, anterior)).status_code == 200


@pytest.mark.parametrize(
    "error", [asyncpg.InterfaceError("cortada"), asyncpg.PostgresError("falló"), RuntimeError("x")]
)
async def test_si_falla_la_base_al_activar_es_503_con_codigo_y_el_anterior_sigue_vigente(monkeypatch, error):
    async def falla(*_args, **_kwargs):
        raise error

    app, pool = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    monkeypatch.setattr(acceso, "activar_codigo", falla)
    r = await _pedir(cliente)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    assert r.headers["retry-after"] == "5"
    monkeypatch.undo()
    assert [c["activado"] for c in pool.conn.acceso.codigos] == [True, False]
    assert (await _entrar(cliente, anterior)).status_code == 200


async def test_si_el_pedido_ya_no_existe_al_activar_es_503_y_no_se_activa_nada():
    app, pool = app_de_prueba()

    async def borrar(_texto: str) -> None:
        pool.conn.acceso.codigos.clear()  # la poda lo borró mientras se enviaba

    app.state.cliente_email.durante_envio = borrar
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"


async def test_la_respuesta_a_un_envio_fallido_no_depende_de_si_la_ficha_existe_ni_del_estado_de_los_topes():
    app, pool = app_de_prueba()
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = uuid.uuid4()
    app.state.cliente_email.error = ErrorEmail()
    cliente = http(app)
    respuestas = []
    for _ in range(7):  # más que el tope por email: los fallos no lo consumen
        respuestas.append(await _pedir(cliente, email=EMAIL))
        respuestas.append(await _pedir(cliente, email="desconocida@ejemplo.test"))
    assert {(r.status_code, json.dumps(r.json(), sort_keys=True)) for r in respuestas} == {
        (503, json.dumps(respuestas[0].json(), sort_keys=True))
    }


@pytest.mark.parametrize(
    ("email", "codigo"),
    [
        ("", "parametros_invalidos"),
        ("   ", "email_invalido"),
        ("sin-arroba", "email_invalido"),
        ("a@b", "email_invalido"),
        ("a@@b.c", "email_invalido"),
        ("ana @ejemplo.test", "email_invalido"),
        ("ñ@ejemplo.test", "email_invalido"),
    ],
)
async def test_un_email_invalido_es_422_sin_enviar_ni_registrar_nada(email, codigo):
    app, pool = app_de_prueba()
    r = await _pedir(http(app), email=email)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo
    assert app.state.cliente_email.enviados == [] and pool.conn.acceso.codigos == []


def _cliente_email_real(handler) -> ClienteEmail:
    async def sin_espera(_segundos):
        return None

    return ClienteEmail(config_prueba().email, transporte=httpx.MockTransport(handler), dormir=sin_espera)


async def test_con_el_cliente_real_de_resend_el_mensaje_lleva_destino_y_codigo():
    vistos: list[httpx.Request] = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json={"id": "x"})

    app, pool = app_de_prueba()
    app.state.cliente_email = _cliente_email_real(handler)
    assert (await _pedir(http(app))).status_code == 202
    (pedido,) = vistos
    assert pedido.url.path == "/emails" and pedido.headers["authorization"].startswith("Bearer ")
    cuerpo = json.loads(pedido.read())
    assert cuerpo["to"] == [EMAIL_NORMALIZADO] and "10 minutos" in cuerpo["text"]
    # El código del email es el que quedó guardado (por su hash).
    codigo = re.search(r"\b(\d{6})\b", cuerpo["text"]).group(1)  # type: ignore[union-attr]
    esperado = acceso.hash_codigo(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO, codigo)
    assert pool.conn.acceso.codigos[0]["codigo_hash"] == esperado


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(429, headers={"retry-after": "1"}),
        lambda r: httpx.Response(422, json={"message": "dominio no verificado"}),
    ],
)
async def test_con_el_cliente_real_de_resend_un_rechazo_del_proveedor_da_503(handler):
    app, _ = app_de_prueba()
    app.state.cliente_email = _cliente_email_real(handler)
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    assert "dominio" not in r.text


async def test_con_el_cliente_real_de_resend_un_corte_de_red_da_503():
    def sin_red(request):
        raise httpx.ConnectError("caído")

    app, _ = app_de_prueba()
    app.state.cliente_email = _cliente_email_real(sin_red)
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"


# --- POST /codigos: topes por email y por IP ---------------------------------------------------------------------


async def _pedidos(cliente, cantidad, *, email=None, ip=None, slug="sol"):
    """Hace `cantidad` pedidos; sin `email` o `ip` fijos, cada pedido usa uno distinto. Devuelve las respuestas."""
    respuestas = []
    for n in range(cantidad):
        respuestas.append(
            await _pedir(
                cliente,
                email=email or f"persona{n}@ejemplo.test",
                ip=ip or f"198.51.100.{n + 1}",
                slug=slug,
            )
        )
    return respuestas


async def test_el_tope_por_email_es_de_cinco_en_quince_minutos_y_el_sexto_da_429_con_retry_after():
    app, pool = app_de_prueba()
    cliente = http(app)
    primeras = await _pedidos(cliente, 5, email="ana@ejemplo.test")  # cada una desde otra IP
    assert [r.status_code for r in primeras] == [202] * 5
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = 600
    sexta = await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.99")
    assert sexta.status_code == 429 and sexta.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert sexta.headers["retry-after"] == str(900 - 600)
    assert len(pool.conn.acceso.codigos) == 5 and len(app.state.cliente_email.enviados) == 5


async def test_el_tope_por_ip_es_de_veinte_por_hora_y_el_21_da_429_con_retry_after():
    app, pool = app_de_prueba()
    cliente = http(app)
    primeras = await _pedidos(cliente, 20, ip="192.0.2.5")  # cada una con otro email
    assert [r.status_code for r in primeras] == [202] * 20
    pool.conn.acceso.codigos[0]["edad_seg"] = 3000  # el más viejo es el que tiene que salir de la ventana
    excedido = await _pedir(cliente, email="nueva@ejemplo.test", ip="192.0.2.5")
    assert excedido.status_code == 429 and excedido.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert excedido.headers["retry-after"] == "600"
    assert len(pool.conn.acceso.codigos) == 20 and len(app.state.cliente_email.enviados) == 20


async def test_los_topes_son_independientes_el_de_email_no_bloquea_otros_emails_ni_otras_ips():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email="ana@ejemplo.test")
    assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429  # el email, agotado
    assert (await _pedir(cliente, email="beto@ejemplo.test", ip="192.0.2.50")).status_code == 202  # otro email
    assert (await _pedir(cliente, email="beto@ejemplo.test", ip="198.51.100.1")).status_code == 202


async def test_los_topes_son_independientes_el_de_ip_no_bloquea_otros_emails_de_otra_ip_ni_el_del_email():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 20, ip="192.0.2.5")
    assert (await _pedir(cliente, email="nueva@ejemplo.test", ip="192.0.2.5")).status_code == 429  # la IP, agotada
    assert (await _pedir(cliente, email="nueva@ejemplo.test", ip="192.0.2.6")).status_code == 202  # otra IP
    # Un email que ya pidió desde la IP agotada tampoco quedó marcado: pide desde otra IP y pasa.
    assert (await _pedir(cliente, email="persona0@ejemplo.test", ip="192.0.2.7")).status_code == 202


async def test_cada_tope_se_configura_por_separado():
    config = config_prueba(limite_codigos_por_email=2, limite_codigos_por_ip=3)
    app, _ = app_de_prueba(config=config)
    cliente = http(app)
    assert [r.status_code for r in await _pedidos(cliente, 2, email="ana@ejemplo.test")] == [202, 202]
    assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    assert [r.status_code for r in await _pedidos(cliente, 3, ip="192.0.2.5")] == [202, 202, 202]
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip="192.0.2.5")).status_code == 429


async def test_los_dos_topes_dan_la_misma_respuesta_y_no_revelan_el_contador():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email="ana@ejemplo.test")
    por_email = await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")
    await _pedidos(cliente, 20, ip="192.0.2.5")
    por_ip = await _pedir(cliente, email="nueva@ejemplo.test", ip="192.0.2.5")
    assert por_email.status_code == por_ip.status_code == 429
    assert por_email.json() == por_ip.json()
    for r in (por_email, por_ip):
        assert not any(c.isdigit() for c in r.text)  # ni cuántos pidió, ni el tope, ni la espera
        assert 1 <= int(r.headers["retry-after"]) <= 3600


async def test_los_pedidos_de_hace_mas_de_quince_minutos_no_cuentan_para_el_email():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email="ana@ejemplo.test")
    for fila in pool.conn.acceso.codigos:
        fila["edad_seg"] = 901
    assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 202


async def test_un_pedido_rechazado_por_tope_no_cuenta_ni_audita_ni_manda_email():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email="ana@ejemplo.test")
    auditadas = len(pool.conn.acceso.auditoria)
    for _ in range(3):
        assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    assert len(pool.conn.acceso.codigos) == 5 and len(pool.conn.acceso.auditoria) == auditadas
    assert len(app.state.cliente_email.enviados) == 5


async def test_los_pedidos_toman_el_lock_del_email_y_despues_el_de_la_ip_antes_de_contar():
    app, pool = app_de_prueba()
    await _pedir(http(app))
    await _pedir(http(app), slug="luna", ip="198.51.100.9")
    claves = pool.conn.acceso.bloqueos
    assert len(claves) == 4
    assert [c.split(":")[0] for c in claves] == ["email", "ip", "email", "ip"]  # siempre email primero
    assert str(TENANT_A) in claves[0] and str(TENANT_A) in claves[1]
    assert str(TENANT_B) in claves[2] and str(TENANT_B) in claves[3]
    assert len(set(claves)) == 4
    assert EMAIL_NORMALIZADO not in "".join(claves) and IP not in "".join(claves)
    # Ningún conteo ocurre antes de tener los dos locks.
    orden = pool.conn.acceso.orden
    primer_conteo = next(i for i, e in enumerate(orden) if e == "conteo")
    assert orden[:primer_conteo] == ["lock", "lock"]


async def test_dos_pedidos_de_la_misma_ip_con_emails_distintos_comparten_el_lock_de_la_ip():
    app, pool = app_de_prueba()
    await _pedir(http(app), email="uno@ejemplo.test")
    await _pedir(http(app), email="dos@ejemplo.test")
    claves = pool.conn.acceso.bloqueos
    assert claves[1] == claves[3] and claves[0] != claves[2]


async def test_dos_pedidos_del_mismo_email_desde_ips_distintas_comparten_el_lock_del_email():
    app, pool = app_de_prueba()
    await _pedir(http(app), ip="198.51.100.1")
    await _pedir(http(app), ip="198.51.100.2")
    claves = pool.conn.acceso.bloqueos
    assert claves[0] == claves[2] and claves[1] != claves[3]


async def test_el_tope_cuenta_por_negocio_el_mismo_email_en_otro_negocio_empieza_de_cero():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedidos(cliente, 5, email="ana@ejemplo.test")
    assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    assert (await _pedir(cliente, email="ana@ejemplo.test", ip="192.0.2.50", slug="luna")).status_code == 202
    assert {c["tenant_id"] for c in pool.conn.acceso.codigos} == {TENANT_A, TENANT_B}


async def test_la_ip_real_sale_del_encabezado_configurado_y_no_se_acepta_otro():
    app, pool = app_de_prueba()  # configurada con CF-Connecting-IP
    r = await http(app).post(
        "/negocios/sol/codigos",
        json={"email": EMAIL, "turnstile_token": CAPTCHA},
        headers={"Origin": ORIGEN, "CF-Connecting-IP": "192.0.2.77", "X-Forwarded-For": "192.0.2.1"},
    )
    assert r.status_code == 202
    assert pool.conn.acceso.codigos[0]["ip_hash"] == acceso.hash_ip(CLAVE_HMAC, TENANT_A, "192.0.2.77")
    assert app.state.turnstile.consultas[-1][1] == "192.0.2.77"


async def test_sin_el_encabezado_de_ip_se_cae_a_la_ip_del_socket():
    app, pool = app_de_prueba(config=config_prueba(ip=ConfigIp(header="cf-connecting-ip")))
    r = await http(app).post(
        "/negocios/sol/codigos", json={"email": EMAIL, "turnstile_token": CAPTCHA}, headers={"Origin": ORIGEN}
    )
    assert r.status_code == 202 and pool.conn.acceso.codigos[0]["ip_hash"] is not None


# --- CSRF por Origin -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ruta", ["/negocios/sol/codigos", "/negocios/sol/sesion", "/negocios/sol/sesion/cerrar"])
@pytest.mark.parametrize("origen", [None, "https://malo.ejemplo.test", ORIGEN + ".malo.test", "null"])
async def test_un_post_con_origin_ajeno_o_ausente_es_403_antes_de_tocar_nada(ruta, origen):
    app, pool = app_de_prueba()
    r = await http(app).post(
        ruta,
        json={"email": EMAIL, "codigo": "123456", "turnstile_token": CAPTCHA},
        headers=_encabezados(origen=origen),
    )
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "origen_no_permitido"
    assert pool.adquisiciones == 0 and app.state.turnstile.consultas == [] and app.state.cliente_email.enviados == []


async def test_el_origin_ajeno_no_cierra_una_sesion_aunque_traiga_la_cookie():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).post(
        "/negocios/sol/sesion/cerrar", headers=_con_cookie(token, Origin="https://malo.ejemplo.test")
    )
    assert r.status_code == 403
    assert pool.conn.acceso.sesiones[0]["revocada"] is False


# --- POST /sesion: canjear el código -----------------------------------------------------------------------------


async def test_un_codigo_correcto_abre_la_sesion_con_la_cookie_y_sin_token_en_el_cuerpo():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    codigo = app.state.cliente_email.ultimo_codigo()
    r = await _entrar(cliente, codigo, email=EMAIL.upper())
    assert r.status_code == 200
    assert r.json() == {"estado": "sesion_iniciada", "expira_en_seg": 30 * 24 * 3600}
    token = _token_de(r)
    assert token not in r.text and codigo not in r.text
    cookie = SimpleCookie(r.headers["set-cookie"])[COOKIE_A]
    assert cookie["httponly"] is True and cookie["secure"] is True
    assert cookie["samesite"].lower() == "strict"
    assert cookie["max-age"] == str(30 * 24 * 3600) and cookie["path"] == "/" and cookie["domain"] == ""
    assert len(r.headers.get_list("set-cookie")) == 1
    # En la base queda solo el hash del token.
    (sesion,) = pool.conn.acceso.sesiones
    assert sesion["token_hash"] == hashlib.sha256(token.encode()).hexdigest() and token not in repr(sesion)
    assert sesion["tenant_id"] == TENANT_A and len(token) == 43


async def test_cada_sesion_tiene_su_propio_token_aleatorio():
    app, _ = app_de_prueba()
    assert await _sesion_abierta(app, email="uno@ejemplo.test") != await _sesion_abierta(app, email="dos@ejemplo.test")


async def test_la_primera_vez_se_crea_la_ficha_con_el_email_como_canal_verificado_y_todo_queda_auditado():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    r = await _entrar(cliente, app.state.cliente_email.ultimo_codigo())
    assert r.status_code == 200
    ficha = pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)]
    assert pool.conn.acceso.canales[(TENANT_A, EMAIL_NORMALIZADO)]["ficha"] == ficha
    assert _acciones(pool) == [
        "web_codigo_pedido",
        "web_codigo_usado",
        "web_ficha_creada",
        "web_codigos_vinculados",
        "web_canal_email_verificado",
        "web_sesion_creada",
    ]
    for fila in pool.conn.acceso.auditoria:
        assert fila["tenant"] == str(TENANT_A)
        assert fila["metadata"] == ({"cantidad": 1} if fila["accion"] == "web_codigos_vinculados" else None)
    # Desde que se conoce la ficha, ella es el actor.
    assert [f["actor"] for f in pool.conn.acceso.auditoria[1:]] == [
        None,
        str(ficha),
        str(ficha),
        str(ficha),
        str(ficha),
    ]
    assert pool.conn.acceso.codigos[0]["end_customer_id"] == ficha
    assert pool.conn.acceso.auditoria[-1]["entidad"] == "sesiones_web"


async def test_con_una_ficha_existente_se_reutiliza_y_no_se_crea_otra():
    app, pool = app_de_prueba()
    ficha = uuid.uuid4()
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = ficha
    cliente = http(app)
    await _pedir(cliente)
    assert (await _entrar(cliente, app.state.cliente_email.ultimo_codigo())).status_code == 200
    assert pool.conn.acceso.sesiones[0]["end_customer_id"] == ficha
    assert "web_ficha_creada" not in _acciones(pool) and len(pool.conn.acceso.fichas) == 1


async def test_la_ficha_que_aparece_entre_la_busqueda_y_el_alta_se_reutiliza():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    estado = pool.conn.acceso
    ficha = uuid.uuid4()
    original = estado.fetchrow
    busquedas = {"n": 0}

    def con_carrera(consulta, args):
        if consulta == consultas_acceso.SQL_FICHA_POR_EMAIL:
            busquedas["n"] += 1
            if busquedas["n"] == 1:
                estado.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = ficha  # la crea otra verificación
                return None
        return original(consulta, args)

    estado.fetchrow = con_carrera  # type: ignore[method-assign]
    assert (await _entrar(cliente, app.state.cliente_email.ultimo_codigo())).status_code == 200
    assert estado.sesiones[0]["end_customer_id"] == ficha and "web_ficha_creada" not in _acciones(pool)


async def test_un_codigo_se_usa_una_sola_vez():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    codigo = app.state.cliente_email.ultimo_codigo()
    assert (await _entrar(cliente, codigo)).status_code == 200
    segundo = await _entrar(cliente, codigo)
    assert segundo.status_code == 401 and segundo.json()["detail"]["codigo"] == "codigo_invalido"
    assert "set-cookie" not in segundo.headers and len(pool.conn.acceso.sesiones) == 1


async def test_un_codigo_vencido_no_abre_sesion():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    pool.conn.acceso.codigos[0]["vencido"] = True
    r = await _entrar(cliente, app.state.cliente_email.ultimo_codigo())
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.sesiones == [] and pool.conn.acceso.codigos[0]["usado"] is False


async def test_un_codigo_equivocado_gasta_un_intento_y_queda_auditado_sin_el_valor():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    equivocado = _equivocado(app.state.cliente_email.ultimo_codigo())
    r = await _entrar(cliente, equivocado)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.codigos[0]["intentos"] == 1
    fallido = pool.conn.acceso.auditoria[-1]
    assert (fallido["accion"], fallido["metadata"]) == ("web_codigo_fallido", {"intentos": 1})
    assert equivocado not in json.dumps([a["metadata"] for a in pool.conn.acceso.auditoria])


async def test_el_sexto_intento_no_se_acepta_ni_con_el_codigo_correcto():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    correcto = app.state.cliente_email.ultimo_codigo()
    for n in range(1, 6):  # cada intento desde otra IP: el tope por IP no es lo que se prueba acá
        r = await _entrar(cliente, _equivocado(correcto), ip=f"192.0.2.{n}")
        assert r.status_code == 401 and pool.conn.acceso.codigos[0]["intentos"] == n
    sexto = await _entrar(cliente, correcto, ip="192.0.2.9")
    assert sexto.status_code == 401 and sexto.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.codigos[0]["intentos"] == 5 and pool.conn.acceso.codigos[0]["usado"] is False
    assert pool.conn.acceso.sesiones == [] and "set-cookie" not in sexto.headers
    # El sexto intento ya no gasta nada ni deja constancia de un intento más.
    assert _acciones(pool).count("web_codigo_fallido") == 5


async def test_el_quinto_intento_todavia_se_acepta_si_el_codigo_es_correcto():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    correcto = app.state.cliente_email.ultimo_codigo()
    for n in range(4):
        await _entrar(cliente, _equivocado(correcto), ip=f"192.0.2.{n + 1}")
    assert (await _entrar(cliente, correcto, ip="192.0.2.9")).status_code == 200


async def test_solo_vale_el_codigo_mas_reciente():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    primero = app.state.cliente_email.ultimo_codigo()
    await _pedir(cliente)
    segundo = app.state.cliente_email.ultimo_codigo()
    if primero != segundo:  # con 1 en un millón son iguales y el caso no distingue nada
        assert (await _entrar(cliente, primero)).status_code == 401
    assert (await _entrar(cliente, segundo)).status_code == 200


async def test_todos_los_rechazos_del_codigo_son_la_misma_respuesta():
    app, pool = app_de_prueba()
    cliente = http(app)
    sin_codigo = await _entrar(cliente, "123456", email="nadie@ejemplo.test")
    await _pedir(cliente)
    correcto = app.state.cliente_email.ultimo_codigo()
    equivocado = await _entrar(cliente, _equivocado(correcto), ip="192.0.2.1")
    pool.conn.acceso.codigos[0]["vencido"] = True
    vencido = await _entrar(cliente, correcto, ip="192.0.2.2")
    pool.conn.acceso.codigos[0].update(vencido=False, usado=True)
    usado = await _entrar(cliente, correcto, ip="192.0.2.3")
    pool.conn.acceso.codigos[0].update(usado=False, intentos=5)
    agotado = await _entrar(cliente, correcto, ip="192.0.2.4")
    respuestas = [sin_codigo, equivocado, vencido, usado, agotado]
    assert {r.status_code for r in respuestas} == {401}
    assert len({r.text for r in respuestas}) == 1 and all("set-cookie" not in r.headers for r in respuestas)


async def test_el_codigo_se_compara_en_tiempo_constante_con_o_sin_codigo_pedido(monkeypatch):
    comparaciones: list[tuple[str, str]] = []
    original = hmac.compare_digest

    def espia(a, b):
        comparaciones.append((a, b))
        return original(a, b)

    monkeypatch.setattr(acceso.hmac, "compare_digest", espia)
    app, pool = app_de_prueba()
    cliente = http(app)
    await _entrar(cliente, "123456", email="nadie@ejemplo.test")  # sin código pedido: compara contra un relleno
    await _pedir(cliente)
    await _entrar(cliente, "000000")  # con código pedido: compara los dos hashes
    assert len(comparaciones) == 2
    calculado, guardado = comparaciones[1]
    assert guardado == pool.conn.acceso.codigos[0]["codigo_hash"]
    assert calculado == acceso.hash_codigo(CLAVE_HMAC, TENANT_A, EMAIL_NORMALIZADO, "000000")
    assert len(comparaciones[0][0]) == len(comparaciones[0][1]) == 64  # el relleno tiene el largo de un hash


def test_el_modulo_de_acceso_no_compara_hashes_con_igualdad():
    import ast
    import inspect

    for nodo in ast.walk(ast.parse(inspect.getsource(acceso))):
        if isinstance(nodo, ast.Compare) and any(isinstance(op, ast.Eq | ast.NotEq) for op in nodo.ops):
            texto = ast.unparse(nodo)
            assert "codigo_hash" not in texto and "token_hash" not in texto and "calculado" not in texto, texto


@pytest.mark.parametrize("codigo", ["12345", "1234567", "abcdef", "12 456", "١٢٣٤٥٦", "12345\n"])
async def test_un_codigo_con_formato_invalido_es_422_y_no_gasta_intentos(codigo):
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    r = await _entrar(cliente, codigo)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert pool.conn.acceso.codigos[0]["intentos"] == 0


async def test_el_email_del_canje_se_normaliza_igual_que_el_del_pedido():
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente, email="  Ana.Perez@EJEMPLO.test ")
    assert (await _entrar(cliente, app.state.cliente_email.ultimo_codigo(), email=EMAIL)).status_code == 200


async def test_un_email_invalido_en_el_canje_es_422():
    app, _ = app_de_prueba()
    r = await _entrar(http(app), "123456", email="no-es-un-email")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"


# --- Aislamiento entre negocios --------------------------------------------------------------------------------------


async def test_un_codigo_de_un_negocio_no_sirve_en_otro_ni_gasta_sus_intentos():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente, slug="sol")
    codigo = app.state.cliente_email.ultimo_codigo()
    r = await _entrar(cliente, codigo, slug="luna")
    assert r.status_code == 401
    (fila,) = pool.conn.acceso.codigos
    assert fila["tenant_id"] == TENANT_A and fila["intentos"] == 0 and fila["usado"] is False
    assert (await _entrar(cliente, codigo, slug="sol")).status_code == 200


async def test_una_sesion_de_un_negocio_no_vale_en_otro():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app, slug="sol")
    cliente = http(app)
    assert (await cliente.get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code == 200
    # La cookie de un negocio no se manda al otro; aunque se mande, el token no existe ahí.
    assert (await cliente.get("/negocios/luna/sesion", headers=_con_cookie(token, COOKIE_B))).status_code == 401
    assert (await cliente.get("/negocios/luna/sesion", headers=_con_cookie(token, COOKIE_A))).status_code == 401
    cierre = await cliente.post("/negocios/luna/sesion/cerrar", headers=_con_cookie(token, COOKIE_B, Origin=ORIGEN))
    assert cierre.status_code == 401
    assert pool.conn.acceso.sesiones[0]["revocada"] is False


async def test_cada_negocio_tiene_su_cookie_y_la_misma_persona_tiene_dos_sesiones_independientes():
    app, pool = app_de_prueba()
    token_a = await _sesion_abierta(app, slug="sol")
    token_b = await _sesion_abierta(app, slug="luna")
    assert token_a != token_b and COOKIE_A != COOKIE_B
    assert {s["tenant_id"] for s in pool.conn.acceso.sesiones} == {TENANT_A, TENANT_B}
    cliente = http(app)
    await cliente.post("/negocios/sol/sesion/cerrar", headers=_con_cookie(token_a, Origin=ORIGEN))
    assert (await cliente.get("/negocios/sol/sesion", headers=_con_cookie(token_a))).status_code == 401
    assert (await cliente.get("/negocios/luna/sesion", headers=_con_cookie(token_b, COOKIE_B))).status_code == 200


async def test_las_filas_de_auditoria_de_cada_negocio_llevan_su_tenant():
    app, pool = app_de_prueba()
    await _sesion_abierta(app, slug="sol")
    await _sesion_abierta(app, slug="luna")
    assert {fila["tenant"] for fila in pool.conn.acceso.auditoria} == {str(TENANT_A), str(TENANT_B)}


# --- GET /sesion y POST /sesion/cerrar --------------------------------------------------------------------------


async def test_una_sesion_vigente_se_reconoce_por_su_cookie():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200 and r.json()["autenticada"] is True and r.json()["expira_en_seg"] > 29 * 24 * 3600
    assert token not in r.text


@pytest.mark.parametrize("estado", ["revocada", "vencida"])
async def test_una_sesion_revocada_o_vencida_da_401_y_borra_la_cookie(estado):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.sesiones[0][estado] = True
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    borrada = SimpleCookie(r.headers["set-cookie"])[COOKIE_A]
    assert borrada.value == "" and borrada["max-age"] == "0"


async def _sesion_en(segundos_despues):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(segundos_despues)
    return app, pool, token


async def _estado_de_sesion(app, token):
    return (await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code


@pytest.mark.parametrize(
    ("pasado", "esperado"),
    [
        (14 * 86400 - 3600, 200),  # 13 días y 23 horas sin uso
        (14 * 86400, 401),  # 14 días justos sin uso
        (14 * 86400 + 1, 401),
    ],
)
async def test_la_sesion_vence_a_los_14_dias_sin_uso(pasado, esperado):
    app, _, token = await _sesion_en(pasado)
    assert await _estado_de_sesion(app, token) == esperado


async def test_usar_la_sesion_cada_dia_la_mantiene_hasta_los_30_dias_absolutos():
    app, pool, token = await _sesion_en(0)
    for _ in range(29):
        pool.conn.acceso.avanzar(86400)
        assert await _estado_de_sesion(app, token) == 200  # 1..29 días desde la creación, usada a diario
    pool.conn.acceso.avanzar(86400 - 1)
    assert await _estado_de_sesion(app, token) == 200  # 29 días y 23 h 59 min 59 s
    pool.conn.acceso.avanzar(1)
    assert await _estado_de_sesion(app, token) == 401  # 30 días justos: vence aunque se haya usado ayer


async def test_la_lectura_renueva_el_ultimo_uso_a_lo_sumo_una_vez_por_hora():
    app, pool, token = await _sesion_en(0)
    acceso_falso = pool.conn.acceso
    assert await _estado_de_sesion(app, token) == 200
    assert acceso_falso.renovaciones == 0  # recién creada: el último uso es de ahora
    acceso_falso.avanzar(3600)
    assert await _estado_de_sesion(app, token) == 200
    assert acceso_falso.renovaciones == 0  # una hora justa: todavía no
    acceso_falso.avanzar(1)
    for _ in range(3):
        assert await _estado_de_sesion(app, token) == 200
    assert acceso_falso.renovaciones == 1  # la primera lectura pasada la hora la renovó; las demás no escriben
    acceso_falso.avanzar(3601)
    assert await _estado_de_sesion(app, token) == 200
    assert acceso_falso.renovaciones == 2


async def test_renovar_el_ultimo_uso_no_renueva_la_verificacion_del_codigo():
    app, pool, token = await _sesion_en(3 * 3600)
    assert await _estado_de_sesion(app, token) == 200  # renueva el último uso
    sesion = pool.conn.acceso.sesiones[0]
    assert sesion["ultimo_uso_seg"] == pool.conn.acceso.reloj_seg
    assert sesion["verificada_seg"] == 0  # el código sigue siendo el del ingreso: ver o borrar datos pide uno nuevo


async def test_una_sesion_vencida_por_inactividad_o_antiguedad_no_se_renueva():
    app, pool, token = await _sesion_en(14 * 86400)
    assert await _estado_de_sesion(app, token) == 401
    assert pool.conn.acceso.renovaciones == 0
    assert consultas_acceso.SQL_RENOVAR_USO_SESION not in [sql for sql, _ in pool.conn.ejecutado]


async def test_si_falla_la_renovacion_del_ultimo_uso_la_lectura_sigue_vigente_y_no_da_500(caplog):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(3 * 3600)
    pool.conn.falla_renovacion = True
    with caplog.at_level("WARNING", logger="web_backend.acceso"):
        r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200 and r.json()["autenticada"] is True
    sentencias = pool.conn.sentencias()
    # el fallo se aísla en un savepoint: la transacción sigue sirviendo para el resto del pedido
    assert "savepoint renovar_uso_sesion" in sentencias and "rollback to savepoint renovar_uso_sesion" in sentencias
    assert "release savepoint renovar_uso_sesion" not in sentencias
    registro = next(x for x in caplog.records if x.getMessage() == "renovacion_de_uso_fallida")
    assert registro.error_tipo == "RuntimeError"
    assert pool.conn.acceso.renovaciones == 0


async def test_una_renovacion_exitosa_libera_su_savepoint():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(3 * 3600)
    assert (await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code == 200
    sentencias = pool.conn.sentencias()
    assert "savepoint renovar_uso_sesion" in sentencias and "release savepoint renovar_uso_sesion" in sentencias


@pytest.mark.parametrize("cookie", [None, "", "corto", "x" * 44, "!" * 43, "a.b" * 15])
async def test_sin_cookie_o_con_un_token_mal_formado_da_401_sin_consultar_la_base(cookie):
    app, pool = app_de_prueba()
    encabezados = {} if cookie is None else {"Cookie": f"{COOKIE_A}={cookie}"}
    r = await http(app).get("/negocios/sol/sesion", headers=encabezados)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert consultas_acceso.SQL_SESION_VIGENTE not in [sql for sql, _ in pool.conn.ejecutado]


async def test_un_token_inventado_con_la_forma_correcta_da_401():
    app, _ = app_de_prueba()
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(acceso.generar_token()))
    assert r.status_code == 401


async def test_cerrar_la_sesion_la_revoca_al_instante_audita_y_borra_la_cookie():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    r = await cliente.post("/negocios/sol/sesion/cerrar", headers=_con_cookie(token, Origin=ORIGEN))
    assert r.status_code == 200 and r.json() == {"estado": "sesion_cerrada"}
    borrada = SimpleCookie(r.headers["set-cookie"])[COOKIE_A]
    assert borrada.value == "" and borrada["max-age"] == "0" and borrada["httponly"] is True
    assert pool.conn.acceso.sesiones[0]["revocada"] is True
    ficha = pool.conn.acceso.sesiones[0]["end_customer_id"]
    cierre = pool.conn.acceso.auditoria[-1]
    assert (cierre["accion"], cierre["entidad"], cierre["actor"]) == ("web_sesion_cerrada", "sesiones_web", str(ficha))
    # El token ya no vale, ni para ver la sesión ni para cerrarla otra vez.
    assert (await cliente.get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code == 401
    otra = await cliente.post("/negocios/sol/sesion/cerrar", headers=_con_cookie(token, Origin=ORIGEN))
    assert otra.status_code == 401


async def test_cerrar_sin_sesion_da_401_y_no_escribe_nada():
    app, pool = app_de_prueba()
    r = await http(app).post("/negocios/sol/sesion/cerrar", headers={"Origin": ORIGEN})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert pool.conn.acceso.auditoria == []


# --- Base caída --------------------------------------------------------------------------------------------------


async def test_si_la_base_falla_al_pedir_el_codigo_es_503_y_no_se_envia_nada():
    app, pool = app_de_prueba()
    original = pool.conn.fetchval

    async def falla_en_la_base(sql, *args):
        if sql == consultas_acceso.SQL_BLOQUEAR_PEDIDOS:
            raise ConnectionRefusedError("base caída")
        return await original(sql, *args)

    pool.conn.fetchval = falla_en_la_base  # type: ignore[method-assign]
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert app.state.cliente_email.enviados == []


async def test_si_la_base_falla_al_canjear_el_codigo_es_503():
    app, pool = app_de_prueba()
    original = pool.conn.fetchrow

    async def falla_en_la_base(sql, *args):
        if sql == consultas_acceso.SQL_ULTIMO_CODIGO:
            raise ConnectionResetError("conexión cortada")
        return await original(sql, *args)

    pool.conn.fetchrow = falla_en_la_base  # type: ignore[method-assign]
    r = await _entrar(http(app), "123456")
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"


# --- Piezas sueltas -------------------------------------------------------------------------------------------------


def test_normalizar_email_recorta_pasa_a_minusculas_y_rechaza_lo_demas():
    assert acceso.normalizar_email("  Ana@Ejemplo.TEST ") == "ana@ejemplo.test"
    for malo in ("", "a@b", "a@@b.cd", "a b@c.de", "á@b.cd", "x" * 250 + "@b.cd", "a@b.cd\x00"):
        with pytest.raises(acceso.ErrorEmailInvalido):
            acceso.normalizar_email(malo)


def test_las_vigencias_coinciden_con_los_checks_de_la_base():
    assert acceso.VIGENCIA_SESION_SEG == 30 * 24 * 3600 and consultas_acceso.VIGENCIA_SESION == "30 days"
    assert acceso.VIGENCIA_CODIGO_MIN == 10 and consultas_acceso.VIGENCIA_CODIGO == "10 minutes"
    assert acceso.MAX_INTENTOS == 5 and acceso.LARGO_CODIGO == 6


async def test_pedidos_simultaneos_de_distintas_personas_no_se_pisan():
    app, pool = app_de_prueba()
    cliente = http(app)
    r = await asyncio.gather(*[_pedir(cliente, email=f"p{n}@ejemplo.test", ip=f"192.0.2.{n + 1}") for n in range(5)])
    assert [x.status_code for x in r] == [202] * 5 and len(pool.conn.acceso.codigos) == 5


# --- El verificador por defecto, armado desde una Config de producción -----------------------------------------


def _config_de_produccion():
    """La Config que arma `desde_entorno` con origen público; solo se apagan las defensas de Cloudflare."""
    import dataclasses

    from turnos_seguridad_http import ConfigOrigen

    from web_backend.config import Config
    from web_backend.tests.test_config_unitario import entorno

    config = Config.desde_entorno(entorno())
    return dataclasses.replace(config, origen=ConfigOrigen(), ip=ConfigIp(header="cf-connecting-ip"))


@pytest.mark.parametrize(
    ("hostname", "action", "estado"),
    [
        ("agendemos.ar", "pedir_codigo", 202),
        ("otro.ar", "pedir_codigo", 400),
        ("agendemos.ar", "denunciar", 400),
        ("agendemos.ar", None, 400),
        (None, "pedir_codigo", 400),
    ],
)
async def test_el_verificador_por_defecto_valida_hostname_y_action_con_la_config_de_produccion(
    monkeypatch, hostname, action, estado
):
    from web_backend.app import crear_app
    from web_backend.tests.soporte import AHORA, PoolFalso
    from web_backend.tests.soporte_acceso import EmailFalso

    config = _config_de_produccion()
    assert config.turnstile_hostname == "agendemos.ar"
    cuerpo = {"success": True}
    if hostname is not None:
        cuerpo["hostname"] = hostname
    if action is not None:
        cuerpo["action"] = action
    vistos = []

    def atender(request: httpx.Request) -> httpx.Response:
        vistos.append(request.read().decode())
        return httpx.Response(200, json=cuerpo)

    monkeypatch.setattr(
        "turnos_proteccion_login.turnstile.transporte_seguro_para", lambda _url: httpx.MockTransport(atender)
    )
    pool = PoolFalso()
    app = crear_app(  # sin inyectar `turnstile`: el que arma `crear_app`
        config,
        pool=pool,
        reloj=lambda: AHORA,
        configurar_observabilidad=False,
        cliente_email=EmailFalso(pool.conn.bitacora),
    )
    r = await http(app).post(
        "/negocios/sol/codigos",
        json={"email": EMAIL, "turnstile_token": CAPTCHA},
        headers={"CF-Connecting-IP": IP, "Origin": config.web_origin},
    )
    assert len(vistos) == 1
    assert r.status_code == estado
    if estado == 400:
        assert r.json()["detail"]["codigo"] == "turnstile_invalido"
