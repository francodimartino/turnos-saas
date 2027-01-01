"""Acceso por código contra Postgres real con el rol `web_reservas`: hashes, vigencias, topes por hora, intentos,
sesiones, auditoría con el actor `web` y aislamiento entre negocios.

Lo que el doble en memoria de los tests unitarios no puede probar: el SQL, los checks de las tablas, los grants por
columna y la RLS con el rol real.
"""

import asyncio
import hashlib
import re
import uuid
from datetime import timedelta
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

import asyncpg  # noqa: E402
from platform_audit import registrar  # noqa: E402
from platform_tenancy import tenant_tx  # noqa: E402

from web_backend import acceso, cookie_sesion  # noqa: E402
from web_backend import consultas_acceso as consultas  # noqa: E402
from web_backend.app import crear_app  # noqa: E402
from web_backend.tests.avance import CORTE_SI_SE_CUELGA_SEG  # noqa: E402
from web_backend.tests.soporte import CLAVE_HMAC, ORIGEN, config_prueba, http  # noqa: E402
from web_backend.tests.soporte_acceso import EmailFalso, TurnstileFalso  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _negocio, _PoolDeUnaConexion  # noqa: E402

MIGRACION_DURACION = (
    Path(__file__).resolve().parents[4] / "supabase" / "migrations" / "20260103004890_duracion_sesion_web.sql"
)
EMAIL = "Ana.Perez@Ejemplo.test"
EMAIL_NORMALIZADO = "ana.perez@ejemplo.test"
IP = "203.0.113.10"
TABLAS = ("audit_log", "sesiones_web", "codigos_web", "fallos_codigo_web", "canales_cliente", "end_customers")


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios activos."""
    sufijo = uuid.uuid4().hex[:8]
    a = await _negocio(db_superuser, nombre="Estética Sol", slug=f"it-acc-a-{sufijo}")
    b = await _negocio(db_superuser, nombre="Barbería Luna", slug=f"it-acc-b-{sufijo}")
    try:
        yield {"a": a, "b": b, "slug_a": f"it-acc-a-{sufijo}", "slug_b": f"it-acc-b-{sufijo}"}
    finally:
        for tabla in TABLAS:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", [a, b])


@pytest.fixture
async def servicio(conectar_como, escenario):
    """La app con el rol real `web_reservas`; Turnstile y el email son dobles (no hay red)."""
    conn = await conectar_como("web_reservas")
    bitacora: list[str] = []
    return crear_app(
        config_prueba(),
        pool=_PoolDeUnaConexion(conn),
        configurar_observabilidad=False,
        turnstile=TurnstileFalso(bitacora),
        cliente_email=EmailFalso(bitacora),
    )


def _encabezados(ip: str = IP) -> dict:
    return {"Origin": ORIGEN, "CF-Connecting-IP": ip}


async def _pedir(app, slug, *, email=EMAIL, ip=IP):
    return await http(app).post(
        f"/negocios/{slug}/codigos", json={"email": email, "turnstile_token": "captcha"}, headers=_encabezados(ip)
    )


async def _canjear(app, slug, codigo, *, email=EMAIL, ip=IP):
    return await http(app).post(
        f"/negocios/{slug}/sesion", json={"email": email, "codigo": codigo}, headers=_encabezados(ip)
    )


def _token(respuesta, tenant) -> str:
    return SimpleCookie(respuesta.headers["set-cookie"])[cookie_sesion.nombre(tenant)].value


def _cookie(token, tenant) -> dict:
    return {"Cookie": f"{cookie_sesion.nombre(tenant)}={token}"}


def _equivocado(correcto: str) -> str:
    return "000000" if correcto != "000000" else "111111"


async def _abrir_sesion(app, slug, tenant, *, email=EMAIL) -> str:
    assert (await _pedir(app, slug, email=email)).status_code == 202
    r = await _canjear(app, slug, app.state.cliente_email.ultimo_codigo(), email=email)
    assert r.status_code == 200
    return _token(r, tenant)


# --- Lo que se guarda -----------------------------------------------------------------------------------------------


async def test_el_pedido_guarda_solo_hashes_con_la_vigencia_de_diez_minutos(servicio, escenario, db_superuser):
    r = await _pedir(servicio, escenario["slug_a"])
    assert r.status_code == 202
    codigo = servicio.state.cliente_email.ultimo_codigo()
    fila = await db_superuser.fetchrow(
        "select tenant_id, email_hash, codigo_hash, ip_hash, intentos, usado_at, end_customer_id, "
        "expira_at - created_at as vigencia from public.codigos_web where tenant_id = $1",
        escenario["a"],
    )
    assert fila["tenant_id"] == escenario["a"] and fila["vigencia"] == timedelta(minutes=10)
    assert (fila["intentos"], fila["usado_at"], fila["end_customer_id"]) == (0, None, None)
    assert fila["email_hash"] == acceso.hash_email(CLAVE_HMAC, escenario["a"], EMAIL_NORMALIZADO)
    assert fila["ip_hash"] == acceso.hash_ip(CLAVE_HMAC, escenario["a"], IP)
    assert fila["codigo_hash"] == acceso.hash_codigo(CLAVE_HMAC, escenario["a"], EMAIL_NORMALIZADO, codigo)
    for columna in ("email_hash", "codigo_hash", "ip_hash"):
        assert re.fullmatch("[0-9a-f]{64}", fila[columna])
    # Ninguna columna lleva el email ni la IP en claro (el hash del código ya se comparó arriba).
    columnas = await db_superuser.fetchval(
        "select email_hash || codigo_hash || coalesce(ip_hash, '') from public.codigos_web"
    )
    assert EMAIL_NORMALIZADO not in columnas and IP not in columnas


async def test_si_la_ficha_ya_existe_el_codigo_queda_ligado_a_ella(servicio, escenario, db_superuser):
    ficha = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, email) values ($1, $2) returning id",
        escenario["a"],
        "ANA.PEREZ@ejemplo.test",  # el índice único no distingue mayúsculas
    )
    assert (await _pedir(servicio, escenario["slug_a"])).status_code == 202
    assert await db_superuser.fetchval("select end_customer_id from public.codigos_web") == ficha
    audit = await db_superuser.fetchrow(
        "select actor_type, actor_id, tenant_id from public.audit_log where action = 'web_codigo_pedido'"
    )
    assert (audit["actor_type"], audit["actor_id"], audit["tenant_id"]) == ("web", ficha, escenario["a"])


async def test_pedir_dos_veces_para_una_ficha_que_no_existe_deja_los_codigos_sin_ficha(
    servicio, escenario, db_superuser
):
    await _pedir(servicio, escenario["slug_a"])
    assert await db_superuser.fetchval("select count(*) from public.codigos_web where end_customer_id is null") == 1
    assert await db_superuser.fetchval("select count(*) from public.end_customers") == 0


# --- Canje: ficha, canal, sesión y auditoría ----------------------------------------------------------------------


async def test_canjear_el_codigo_crea_la_ficha_el_canal_la_sesion_y_deja_auditoria_con_actor_web(
    servicio, escenario, db_superuser
):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    ficha = await db_superuser.fetchrow("select id, email, deleted_at from public.end_customers")
    assert ficha["email"] == EMAIL_NORMALIZADO and ficha["deleted_at"] is None
    canal = await db_superuser.fetchrow("select canal, identificador, verificado_at from public.canales_cliente")
    assert (canal["canal"], canal["identificador"]) == ("email", EMAIL_NORMALIZADO) and canal["verificado_at"]
    sesion = await db_superuser.fetchrow(
        "select tenant_id, end_customer_id, token_hash, revocada_at, expira_at - created_at as vigencia "
        "from public.sesiones_web"
    )
    assert sesion["tenant_id"] == escenario["a"] and sesion["end_customer_id"] == ficha["id"]
    assert sesion["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert sesion["revocada_at"] is None and sesion["vigencia"] == timedelta(days=30)
    assert await db_superuser.fetchval("select usado_at is not null from public.codigos_web")
    filas = await db_superuser.fetch(
        "select action, actor_type, actor_id, tenant_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action like 'web\\_%' order by chain_seq",
        escenario["a"],
    )
    assert [f["action"] for f in filas] == [
        "web_codigo_pedido",
        "web_codigo_usado",
        "web_ficha_creada",
        "web_codigos_vinculados",
        "web_canal_email_verificado",
        "web_sesion_creada",
    ]
    assert {f["actor_type"] for f in filas} == {"web"}
    assert [f["actor_id"] for f in filas] == [None, None, ficha["id"], ficha["id"], ficha["id"], ficha["id"]]
    # El código pedido antes de que existiera la ficha quedó ligado a ella al verificar.
    assert await db_superuser.fetchval("select end_customer_id from public.codigos_web") == ficha["id"]
    for f in filas:
        assert EMAIL_NORMALIZADO not in (f["metadata"] or "") and token not in (f["metadata"] or "")


async def test_una_ficha_existente_se_reutiliza_aunque_el_email_este_en_otras_mayusculas(
    servicio, escenario, db_superuser
):
    ficha = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, email, name) values ($1, $2, 'Ana') returning id",
        escenario["a"],
        "Ana.Perez@EJEMPLO.test",
    )
    await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    assert await db_superuser.fetchval("select count(*) from public.end_customers") == 1
    assert await db_superuser.fetchval("select end_customer_id from public.sesiones_web") == ficha
    assert await db_superuser.fetchval("select count(*) from public.audit_log where action = 'web_ficha_creada'") == 0


async def test_la_sesion_se_consulta_y_se_cierra_al_instante(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    cliente = http(servicio)
    r = await cliente.get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token, escenario["a"]))
    assert r.status_code == 200 and r.json()["autenticada"] is True
    assert 29 * 24 * 3600 < r.json()["expira_en_seg"] <= 30 * 24 * 3600
    cierre = await cliente.post(
        f"/negocios/{escenario['slug_a']}/sesion/cerrar", headers={**_cookie(token, escenario["a"]), "Origin": ORIGEN}
    )
    assert cierre.status_code == 200
    assert await db_superuser.fetchval("select revocada_at is not null from public.sesiones_web")
    again = await cliente.get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token, escenario["a"]))
    assert again.status_code == 401 and again.json()["detail"]["codigo"] == "sesion_invalida"
    cerrada = await db_superuser.fetchrow(
        "select actor_type, actor_id from public.audit_log where action = 'web_sesion_cerrada'"
    )
    assert cerrada["actor_type"] == "web" and cerrada["actor_id"] is not None


async def test_una_sesion_vencida_da_401(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await db_superuser.execute(
        "update public.sesiones_web set created_at = now() - interval '31 days', expira_at = now() - interval '1 day'"
    )
    r = await http(servicio).get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token, escenario["a"]))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"


async def test_una_sesion_sin_uso_14_dias_da_401_y_a_13_dias_23_horas_vale(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    url = f"/negocios/{escenario['slug_a']}/sesion"
    await db_superuser.execute(
        "update public.sesiones_web set created_at = now() - interval '20 days', "
        "ultimo_uso_at = now() - interval '13 days 23 hours', expira_at = now() + interval '10 days'"
    )
    assert (await http(servicio).get(url, headers=_cookie(token, escenario["a"]))).status_code == 200
    await db_superuser.execute("update public.sesiones_web set ultimo_uso_at = now() - interval '14 days'")
    r = await http(servicio).get(url, headers=_cookie(token, escenario["a"]))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"


async def test_la_lectura_renueva_el_ultimo_uso_una_vez_por_hora(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    url = f"/negocios/{escenario['slug_a']}/sesion"
    antes = await db_superuser.fetchval("select ultimo_uso_at from public.sesiones_web")
    assert (await http(servicio).get(url, headers=_cookie(token, escenario["a"]))).status_code == 200
    assert await db_superuser.fetchval("select ultimo_uso_at from public.sesiones_web") == antes  # menos de una hora
    await db_superuser.execute(
        "update public.sesiones_web set created_at = now() - interval '3 hours', "
        "expira_at = now() + interval '30 days' - interval '3 hours', ultimo_uso_at = now() - interval '2 hours'"
    )
    assert (await http(servicio).get(url, headers=_cookie(token, escenario["a"]))).status_code == 200
    assert await db_superuser.fetchval("select now() - ultimo_uso_at < interval '1 minute' from public.sesiones_web")


async def test_una_sesion_de_30_dias_vence_aunque_se_haya_usado_hoy(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await db_superuser.execute(
        "update public.sesiones_web set created_at = now() - interval '30 days', "
        "expira_at = now(), ultimo_uso_at = now()"
    )
    r = await http(servicio).get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token, escenario["a"]))
    assert r.status_code == 401


async def _conexion_en_negocio(conectar_como, tenant):
    """Una conexión nueva de `web_reservas` con una transacción abierta en el contexto del negocio."""
    conn = await conectar_como("web_reservas")
    await conn.execute("begin")
    await conn.fetchval("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    return conn


async def _sesion_de_hace_horas(db_superuser, horas=2):
    await db_superuser.execute(
        "update public.sesiones_web set created_at = now() - make_interval(hours => $1 + 1), "
        "expira_at = now() + interval '30 days' - make_interval(hours => $1 + 1), "
        "ultimo_uso_at = now() - make_interval(hours => $1)",
        horas,
    )


async def test_dos_renovaciones_simultaneas_escriben_una_sola_vez(
    servicio, escenario, db_superuser, conectar_como, esperar_bloqueada
):
    await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await _sesion_de_hace_horas(db_superuser)
    sesion_id = await db_superuser.fetchval("select id from public.sesiones_web")
    primera = await _conexion_en_negocio(conectar_como, escenario["a"])
    segunda = await _conexion_en_negocio(conectar_como, escenario["a"])
    assert await primera.execute(consultas.SQL_RENOVAR_USO_SESION, sesion_id, escenario["a"]) == "UPDATE 1"
    # La segunda espera el bloqueo de la fila; al confirmar la primera reevalúa la condición y ya no cumple.
    pendiente = asyncio.create_task(segunda.execute(consultas.SQL_RENOVAR_USO_SESION, sesion_id, escenario["a"]))
    await esperar_bloqueada(db_superuser, segunda, pendiente)
    await primera.execute("commit")
    assert await asyncio.wait_for(pendiente, CORTE_SI_SE_CUELGA_SEG) == "UPDATE 0"
    await segunda.execute("commit")
    assert await db_superuser.fetchval("select now() - ultimo_uso_at < interval '1 minute' from public.sesiones_web")


@pytest.mark.parametrize("revoca_primero", [True, False])
async def test_una_renovacion_concurrente_con_una_revocacion_no_revive_la_sesion(
    servicio, escenario, db_superuser, conectar_como, revoca_primero, esperar_bloqueada
):
    await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await _sesion_de_hace_horas(db_superuser)
    sesion_id = await db_superuser.fetchval("select id from public.sesiones_web")
    uno = await _conexion_en_negocio(conectar_como, escenario["a"])
    otro = await _conexion_en_negocio(conectar_como, escenario["a"])
    primero, segundo = (uno, otro) if revoca_primero else (otro, uno)
    sentencias = {uno: consultas.SQL_REVOCAR_SESION, otro: consultas.SQL_RENOVAR_USO_SESION}
    await primero.execute(sentencias[primero], sesion_id, escenario["a"])
    pendiente = asyncio.create_task(segundo.execute(sentencias[segundo], sesion_id, escenario["a"]))
    await esperar_bloqueada(db_superuser, segundo, pendiente)
    await primero.execute("commit")
    await asyncio.wait_for(pendiente, CORTE_SI_SE_CUELGA_SEG)
    await segundo.execute("commit")
    revocada = await db_superuser.fetchval("select revocada_at is not null from public.sesiones_web")
    assert revocada  # la revocación nunca se pierde, gane quien gane el bloqueo
    assert not await db_superuser.fetchval(
        "select public.sesion_web_vigente(created_at, ultimo_uso_at, expira_at, revocada_at) from public.sesiones_web"
    )


async def test_el_relleno_de_la_migracion_iguala_el_ultimo_uso_a_la_creacion(db_superuser):
    """Aplica, sobre filas sembradas sin último uso, la sentencia de relleno tal como está escrita en la migración.

    La sentencia se extrae del archivo de la migración con una expresión regular (no se copia a mano): solo se
    cambia el nombre de la tabla por una temporal, así que un cambio en la migración cambia lo que se prueba acá."""
    texto = MIGRACION_DURACION.read_text(encoding="utf-8")
    relleno = re.search(r"alter table public\.sesiones_web\s+alter column ultimo_uso_at type[^;]*;", texto)
    assert relleno, "la migración no tiene la sentencia de relleno"
    sentencia = relleno.group(0).replace("public.sesiones_web", "pg_temp.sesiones_previas")
    async with db_superuser.transaction():
        await db_superuser.execute("create temp table sesiones_previas (id int, created_at timestamptz not null)")
        await db_superuser.execute("alter table pg_temp.sesiones_previas add column ultimo_uso_at timestamptz null")
        await db_superuser.execute(
            "insert into pg_temp.sesiones_previas (id, created_at) "
            "select g, now() - make_interval(days => g) from generate_series(1, 5) g"
        )
        assert (
            await db_superuser.fetchval("select count(*) from pg_temp.sesiones_previas where ultimo_uso_at is null")
            == 5
        )
        await db_superuser.execute(sentencia)
        assert await db_superuser.fetchval("select count(*) from pg_temp.sesiones_previas") == 5
        assert (
            await db_superuser.fetchval(
                "select count(*) from pg_temp.sesiones_previas where ultimo_uso_at is distinct from created_at"
            )
            == 0
        )


# --- Código: intentos, uso único y vencimiento ----------------------------------------------------------------------


async def test_un_codigo_se_usa_una_sola_vez(servicio, escenario, db_superuser):
    await _pedir(servicio, escenario["slug_a"])
    codigo = servicio.state.cliente_email.ultimo_codigo()
    assert (await _canjear(servicio, escenario["slug_a"], codigo)).status_code == 200
    segundo = await _canjear(servicio, escenario["slug_a"], codigo)
    assert segundo.status_code == 401 and segundo.json()["detail"]["codigo"] == "codigo_invalido"
    assert await db_superuser.fetchval("select count(*) from public.sesiones_web") == 1


async def test_un_codigo_vencido_no_abre_sesion(servicio, escenario, db_superuser):
    await _pedir(servicio, escenario["slug_a"])
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '11 minutes', "
        "expira_at = now() - interval '1 minute'"
    )
    r = await _canjear(servicio, escenario["slug_a"], servicio.state.cliente_email.ultimo_codigo())
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert await db_superuser.fetchval("select count(*) from public.sesiones_web") == 0
    assert await db_superuser.fetchval("select usado_at from public.codigos_web") is None


async def test_el_sexto_intento_no_se_acepta_ni_con_el_codigo_correcto(servicio, escenario, db_superuser):
    await _pedir(servicio, escenario["slug_a"])
    correcto = servicio.state.cliente_email.ultimo_codigo()
    for n in range(1, 6):  # cada intento desde otra IP: el tope por IP no es lo que se prueba acá
        r = await _canjear(servicio, escenario["slug_a"], _equivocado(correcto), ip=f"192.0.2.{n}")
        assert r.status_code == 401
        assert await db_superuser.fetchval("select intentos from public.codigos_web") == n
    sexto = await _canjear(servicio, escenario["slug_a"], correcto, ip="192.0.2.9")
    assert sexto.status_code == 401 and sexto.json()["detail"]["codigo"] == "codigo_invalido"
    assert await db_superuser.fetchval("select intentos from public.codigos_web") == 5
    assert await db_superuser.fetchval("select usado_at from public.codigos_web") is None
    assert await db_superuser.fetchval("select count(*) from public.sesiones_web") == 0
    assert await db_superuser.fetchval("select count(*) from public.audit_log where action = 'web_codigo_fallido'") == 5


async def test_el_quinto_intento_todavia_se_acepta(servicio, escenario):
    await _pedir(servicio, escenario["slug_a"])
    correcto = servicio.state.cliente_email.ultimo_codigo()
    for n in range(4):
        await _canjear(servicio, escenario["slug_a"], _equivocado(correcto), ip=f"192.0.2.{n + 1}")
    assert (await _canjear(servicio, escenario["slug_a"], correcto, ip="192.0.2.9")).status_code == 200


async def test_solo_vale_el_codigo_mas_reciente(servicio, escenario):
    await _pedir(servicio, escenario["slug_a"])
    primero = servicio.state.cliente_email.ultimo_codigo()
    await _pedir(servicio, escenario["slug_a"])
    segundo = servicio.state.cliente_email.ultimo_codigo()
    if primero != segundo:
        assert (await _canjear(servicio, escenario["slug_a"], primero)).status_code == 401
    assert (await _canjear(servicio, escenario["slug_a"], segundo)).status_code == 200


# --- Topes por hora contados en la base -------------------------------------------------------------------------------


async def test_el_tope_por_email_es_de_cinco_en_quince_minutos_con_retry_after_exacto(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    for n in range(5):
        assert (await _pedir(servicio, slug, email="ana@ejemplo.test", ip=f"198.51.100.{n + 1}")).status_code == 202
    # El más viejo se pidió hace 10 minutos: de la ventana de 15 quedan 5 por esperar.
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '10 minutes', "
        "expira_at = now() - interval '0 minutes' where id = (select id from public.codigos_web order by id limit 1)"
    )
    sexta = await _pedir(servicio, slug, email="ana@ejemplo.test", ip="192.0.2.99")
    assert sexta.status_code == 429 and sexta.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert abs(int(sexta.headers["retry-after"]) - 300) <= 5
    assert await db_superuser.fetchval("select count(*) from public.codigos_web") == 5
    assert len(servicio.state.cliente_email.enviados) == 5


async def test_los_alias_del_mismo_buzon_suman_en_el_tope_por_email_con_el_rol_real(servicio, escenario, db_superuser):
    slug = escenario["slug_a"]
    alias = ["juan+1@gmail.com", "j.u.a.n@gmail.com", "JUAN@googlemail.com", "juan+2@gmail.com", "ju.an@gmail.com"]
    for n, email in enumerate(alias):
        assert (await _pedir(servicio, slug, email=email, ip=f"198.51.100.{n + 1}")).status_code == 202
    sexta = await _pedir(servicio, slug, email="juan+otro@gmail.com", ip="192.0.2.99")
    assert sexta.status_code == 429 and sexta.json()["detail"]["codigo"] == "demasiados_pedidos"
    # Un código nuevo con el email exacto de uno anterior tampoco reinicia la cuenta.
    septima = await _pedir(servicio, slug, email="juan+1@gmail.com", ip="192.0.2.98")
    assert septima.status_code == 429
    assert await db_superuser.fetchval("select count(*) from public.codigos_web") == 5
    # Se guarda el HMAC del buzón y el de la identidad (cada alias el suyo), nunca el email normalizado.
    filas = await db_superuser.fetch("select email_hash, alias_hash from public.codigos_web")
    assert len({f["alias_hash"] for f in filas}) == 1
    assert len({f["email_hash"] for f in filas}) == 5
    assert all(len(f["alias_hash"]) == 64 for f in filas)


async def test_en_otro_dominio_los_puntos_no_juntan_los_buzones_con_el_rol_real(servicio, escenario, db_superuser):
    slug = escenario["slug_a"]
    for n, email in enumerate(["ana.perez@ejemplo.test", "anaperez@ejemplo.test"]):
        assert (await _pedir(servicio, slug, email=email, ip=f"198.51.100.{n + 1}")).status_code == 202
    assert await db_superuser.fetchval("select count(distinct alias_hash) from public.codigos_web") == 2


async def test_el_tope_por_ip_es_de_veinte_por_hora_e_independiente_del_de_email(servicio, escenario, db_superuser):
    slug = escenario["slug_a"]
    for n in range(20):
        assert (await _pedir(servicio, slug, email=f"p{n}@ejemplo.test", ip="192.0.2.5")).status_code == 202
    excedido = await _pedir(servicio, slug, email="nueva@ejemplo.test", ip="192.0.2.5")
    assert excedido.status_code == 429 and 1 <= int(excedido.headers["retry-after"]) <= 3600
    assert (await _pedir(servicio, slug, email="nueva@ejemplo.test", ip="192.0.2.6")).status_code == 202  # otra IP
    assert (await _pedir(servicio, slug, email="p0@ejemplo.test", ip="192.0.2.7")).status_code == 202  # otro email
    assert await db_superuser.fetchval("select count(*) from public.codigos_web") == 22


async def test_el_tope_por_email_no_bloquea_a_otros_emails_ni_a_la_misma_ip(servicio, escenario):
    slug = escenario["slug_a"]
    for n in range(5):
        await _pedir(servicio, slug, email="ana@ejemplo.test", ip=f"198.51.100.{n + 1}")
    assert (await _pedir(servicio, slug, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    assert (await _pedir(servicio, slug, email="beto@ejemplo.test", ip="192.0.2.50")).status_code == 202


async def test_un_pedido_de_hace_16_minutos_ya_no_cuenta_para_el_email_y_uno_de_hace_14_si(
    servicio, escenario, db_superuser
):
    slug = escenario["slug_a"]
    for n in range(5):
        await _pedir(servicio, slug, email="ana@ejemplo.test", ip=f"198.51.100.{n + 1}")
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '14 minutes', "
        "expira_at = now() - interval '4 minutes'"
    )
    assert (await _pedir(servicio, slug, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '16 minutes', "
        "expira_at = now() - interval '6 minutes'"
    )
    assert (await _pedir(servicio, slug, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 202


async def test_los_pedidos_de_hace_mas_de_una_hora_ya_no_cuentan(servicio, escenario, db_superuser):
    slug = escenario["slug_a"]
    for n in range(5):
        await _pedir(servicio, slug, email="ana@ejemplo.test", ip=f"198.51.100.{n + 1}")
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '61 minutes', "
        "expira_at = now() - interval '51 minutes'"
    )
    assert (await _pedir(servicio, slug, email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 202


async def test_los_topes_son_por_negocio(servicio, escenario):
    for n in range(5):
        await _pedir(servicio, escenario["slug_a"], email="ana@ejemplo.test", ip=f"198.51.100.{n + 1}")
    assert (await _pedir(servicio, escenario["slug_a"], email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 429
    assert (await _pedir(servicio, escenario["slug_b"], email="ana@ejemplo.test", ip="192.0.2.50")).status_code == 202


# --- Aislamiento entre negocios con el rol real --------------------------------------------------------------------


async def test_un_codigo_de_un_negocio_no_sirve_en_otro_ni_gasta_sus_intentos(servicio, escenario, db_superuser):
    await _pedir(servicio, escenario["slug_a"])
    codigo = servicio.state.cliente_email.ultimo_codigo()
    r = await _canjear(servicio, escenario["slug_b"], codigo)
    assert r.status_code == 401
    assert (
        await db_superuser.fetchval("select intentos from public.codigos_web where tenant_id = $1", escenario["a"]) == 0
    )
    assert (await _canjear(servicio, escenario["slug_a"], codigo)).status_code == 200


async def test_una_sesion_de_un_negocio_no_vale_en_otro_y_no_se_puede_cerrar_desde_el_otro(
    servicio, escenario, db_superuser
):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    cliente = http(servicio)
    for nombre in (cookie_sesion.nombre(escenario["a"]), cookie_sesion.nombre(escenario["b"])):
        r = await cliente.get(f"/negocios/{escenario['slug_b']}/sesion", headers={"Cookie": f"{nombre}={token}"})
        assert r.status_code == 401
    cierre = await cliente.post(
        f"/negocios/{escenario['slug_b']}/sesion/cerrar", headers={**_cookie(token, escenario["b"]), "Origin": ORIGEN}
    )
    assert cierre.status_code == 401
    assert await db_superuser.fetchval("select revocada_at is null from public.sesiones_web")


async def test_cada_negocio_tiene_su_ficha_su_sesion_y_su_auditoria(servicio, escenario, db_superuser):
    token_a = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    token_b = await _abrir_sesion(servicio, escenario["slug_b"], escenario["b"])
    assert token_a != token_b
    fichas = await db_superuser.fetch("select tenant_id, id from public.end_customers order by tenant_id")
    assert len(fichas) == 2 and fichas[0]["id"] != fichas[1]["id"]
    for tenant in (escenario["a"], escenario["b"]):
        tipos = await db_superuser.fetch(
            "select distinct actor_type, tenant_id from public.audit_log "
            "where action like 'web\\_%' and tenant_id = $1",
            tenant,
        )
        assert [(t["actor_type"], t["tenant_id"]) for t in tipos] == [("web", tenant)]
    assert (
        await db_superuser.fetchval("select count(*) from public.sesiones_web where tenant_id = $1", escenario["b"])
        == 1
    )


async def test_el_rol_de_la_web_solo_ve_los_codigos_y_las_sesiones_de_su_contexto(servicio, escenario, conectar_como):
    await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await _abrir_sesion(servicio, escenario["slug_b"], escenario["b"], email="otra@ejemplo.test")
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    for tabla in ("codigos_web", "sesiones_web"):
        async with tenant_tx(pool, escenario["a"]) as tx:
            tenants = {f["tenant_id"] for f in await tx.fetch(f"select tenant_id from public.{tabla}")}  # noqa: S608
        assert tenants == {escenario["a"]}
        assert await conn.fetchval(f"select count(*) from public.{tabla}") == 0  # noqa: S608 - sin contexto, nada


async def test_la_rls_rechaza_escribir_codigos_o_sesiones_de_otro_negocio(servicio, escenario, conectar_como):
    await _abrir_sesion(servicio, escenario["slug_b"], escenario["b"])
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    async with tenant_tx(pool, escenario["b"]) as tx:
        ficha_b = await tx.fetchval("select id from public.end_customers")
    with pytest.raises(asyncpg.PostgresError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.execute(
                "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, expira_at) "
                "values ($1, $2, $2, now() + interval '5 minutes')",
                escenario["b"],
                "0" * 64,
            )
    with pytest.raises(asyncpg.PostgresError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.execute(
                "insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at) "
                "values ($1, $2, $3, now() + interval '1 day')",
                escenario["b"],
                ficha_b,
                "1" * 64,
            )


async def test_la_web_no_puede_cambiar_lo_que_fija_la_base_ni_borrar(servicio, escenario, conectar_como):
    await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    for sql in (
        "update public.codigos_web set codigo_hash = $1",
        "update public.codigos_web set created_at = now()",
        "update public.sesiones_web set token_hash = $1",
        "update public.sesiones_web set expira_at = now() + interval '1 day'",
        "delete from public.codigos_web",
        "delete from public.sesiones_web",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.execute(sql, *(["2" * 64] if "$1" in sql else []))


# --- Auditoría con el rol real -------------------------------------------------------------------------------------


async def test_la_web_audita_con_actor_web_el_tenant_y_el_actor_del_contexto(escenario, conectar_como, db_superuser):
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    actor = uuid.uuid4()
    async with tenant_tx(pool, escenario["a"], actor) as tx:
        fila = await registrar(tx, "web_prueba", "codigos_web", None, {"motivo": "prueba"})
    audit = await db_superuser.fetchrow(
        "select actor_type, actor_id, tenant_id from public.audit_log where id = $1", fila
    )
    assert (audit["actor_type"], audit["actor_id"], audit["tenant_id"]) == ("web", actor, escenario["a"])


async def test_la_web_no_audita_en_otro_negocio_ni_sin_contexto(escenario, conectar_como, db_superuser):
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await registrar(tx, "web_prueba", tenant_id=escenario["b"])
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        async with conn.transaction():
            await conn.fetchval("select public.write_audit_log('web_prueba')")
    assert await db_superuser.fetchval("select count(*) from public.audit_log where action = 'web_prueba'") == 0


async def test_la_web_no_escribe_audit_log_por_otra_via(escenario, conectar_como):
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    for sql in (
        "insert into public.audit_log (tenant_id, actor_type, action) values ($1, 'web', 'x')",
        "select count(*) from public.audit_log",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.fetch(sql, *([escenario["a"]] if "$1" in sql else []))
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.fetchval(
                "select public.audit_log_append("
                "$1::uuid, 'web'::text, null::uuid, 'x'::text, null::text, null::uuid, null::jsonb)",
                escenario["a"],
            )


# --- Concurrencia: pedidos simultáneos con conexiones reales distintas ------------------------------------------------


async def _apps_concurrentes(conectar_como, cantidad: int, **limites):
    """Una app por conexión real de `web_reservas`: los pedidos se pisan de verdad en la base."""
    apps = []
    for _ in range(cantidad):
        conn = await conectar_como("web_reservas")
        bitacora: list[str] = []
        apps.append(
            crear_app(
                config_prueba(**limites),
                pool=_PoolDeUnaConexion(conn),
                configurar_observabilidad=False,
                turnstile=TurnstileFalso(bitacora),
                cliente_email=EmailFalso(bitacora),
            )
        )
    return apps


async def test_pedidos_simultaneos_desde_una_ip_con_emails_distintos_no_superan_el_tope_por_ip(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 6, limite_codigos_por_ip=3)
    # Un pedido previo deja a la IP con un solo lugar libre (tope 3, ya usó 2).
    previos = [await _pedir(apps[0], escenario["slug_a"], email=f"previo{n}@ejemplo.test") for n in range(2)]
    assert [r.status_code for r in previos] == [202, 202]
    respuestas = await asyncio.gather(
        *[_pedir(app, escenario["slug_a"], email=f"p{n}@ejemplo.test") for n, app in enumerate(apps)]
    )
    estados = sorted(r.status_code for r in respuestas)
    assert estados == [202] + [429] * 5  # entra uno solo: el lugar que quedaba
    assert (
        await db_superuser.fetchval("select count(*) from public.codigos_web where tenant_id = $1", escenario["a"]) == 3
    )


async def test_pedidos_simultaneos_del_mismo_email_desde_ips_distintas_no_superan_el_tope_por_email(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 6, limite_codigos_por_email=2)
    respuestas = await asyncio.gather(
        *[_pedir(app, escenario["slug_a"], ip=f"198.51.100.{n + 1}") for n, app in enumerate(apps)]
    )
    assert sorted(r.status_code for r in respuestas) == [202, 202] + [429] * 4
    assert (
        await db_superuser.fetchval("select count(*) from public.codigos_web where tenant_id = $1", escenario["a"]) == 2
    )


async def test_pedidos_cruzados_simultaneos_no_se_bloquean_entre_si_ni_dan_error(conectar_como, escenario):
    """Mismo orden de locks (email y después IP): muchos pedidos que comparten email o IP en cruz terminan sin
    deadlock."""
    apps = await _apps_concurrentes(conectar_como, 8)
    pedidos = [
        _pedir(app, escenario["slug_a"], email=f"e{n % 2}@ejemplo.test", ip=f"198.51.100.{n % 3 + 1}")
        for n, app in enumerate(apps)
    ]
    respuestas = await asyncio.gather(*pedidos)
    assert {r.status_code for r in respuestas} == {202}


async def _globales_de_email(db) -> int:
    """Los pedidos del tope general por email, sin los del tope del servicio entero (que tienen su propia clave)."""
    return await db.fetchval(
        "select count(*) from public.pedidos_codigo_web_global where email_hash <> $1", acceso.hash_servicio(CLAVE_HMAC)
    )


# --- Tope general por email entre negocios --------------------------------------------------------------------------


async def test_el_tope_general_suma_los_negocios_con_el_rol_real_y_no_deja_nada_del_rechazado(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 1, limite_codigos_por_email=3, limite_codigos_por_email_total=4)
    app = apps[0]
    estados = [
        (await _pedir(app, slug, email=EMAIL, ip=f"198.51.100.{n + 1}")).status_code
        for n, slug in enumerate([escenario["slug_a"]] * 3 + [escenario["slug_b"]] * 2)
    ]
    # El cuarto, de otro negocio, es el último que entra; el quinto se pasa del tope general.
    assert estados == [202, 202, 202, 202, 429]
    r = await _pedir(app, escenario["slug_b"], email=EMAIL, ip="198.51.100.77")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    assert await _globales_de_email(db_superuser) == 4
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.codigos_web where tenant_id = any($1)", [escenario["a"], escenario["b"]]
        )
        == 4
    )
    assert len(app.state.cliente_email.enviados) == 4


async def test_un_pedido_rechazado_por_el_negocio_o_la_ip_no_cuenta_en_el_tope_general(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 1, limite_codigos_por_email=1, limite_codigos_por_ip=1)
    app = apps[0]
    assert (await _pedir(app, escenario["slug_a"], email=EMAIL, ip="198.51.100.1")).status_code == 202
    assert (await _pedir(app, escenario["slug_a"], email=EMAIL, ip="198.51.100.2")).status_code == 429  # el negocio
    assert (
        await _pedir(app, escenario["slug_a"], email="otra@ejemplo.test", ip="198.51.100.1")
    ).status_code == 429  # IP
    assert await _globales_de_email(db_superuser) == 1


async def test_el_hash_guardado_no_coincide_con_el_de_codigos_web_ni_deja_el_email(
    conectar_como, escenario, db_superuser
):
    app = (await _apps_concurrentes(conectar_como, 1))[0]
    assert (await _pedir(app, escenario["slug_a"])).status_code == 202
    guardado = await db_superuser.fetchval(
        "select email_hash from public.pedidos_codigo_web_global where email_hash <> $1",
        acceso.hash_servicio(CLAVE_HMAC),
    )
    assert guardado == acceso.hash_email_global(CLAVE_HMAC, EMAIL_NORMALIZADO, acceso.periodo_de(acceso._ahora()))
    de_codigos = await db_superuser.fetchval(
        "select email_hash from public.codigos_web where tenant_id = $1", escenario["a"]
    )
    assert guardado != de_codigos
    assert EMAIL_NORMALIZADO not in guardado


async def test_la_web_no_lee_ni_escribe_el_registro_general_solo_ejecuta_la_funcion(conectar_como, escenario):
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    for sql in (
        "select count(*) from public.pedidos_codigo_web_global",
        "select email_hash from public.pedidos_codigo_web_global",
        "insert into public.pedidos_codigo_web_global (email_hash) values (repeat('a', 64))",
        "update public.pedidos_codigo_web_global set created_at = now()",
        "delete from public.pedidos_codigo_web_global",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.execute(sql)
    async with tenant_tx(pool, escenario["a"]) as tx:
        fila = await tx.fetchrow("select * from public.registrar_pedido_codigo_global(repeat('b', 64), 1)")
    assert dict(fila) == {"admitido": True, "espera_seg": 0}
    async with tenant_tx(pool, escenario["b"]) as tx:  # desde otro negocio, el mismo hash ya llegó al tope
        fila = await tx.fetchrow("select * from public.registrar_pedido_codigo_global(repeat('b', 64), 1)")
    assert fila["admitido"] is False and 1 <= fila["espera_seg"] <= 3600


async def test_los_registros_de_mas_de_una_hora_se_borran_al_llamar_aunque_sean_de_otro_email(
    conectar_como, escenario, db_superuser
):
    await db_superuser.execute(
        "insert into public.pedidos_codigo_web_global (email_hash, created_at) values "
        "(repeat('1', 64), now() - interval '61 minutes'), (repeat('2', 64), now() - interval '59 minutes')"
    )
    conn = await conectar_como("web_reservas")
    async with tenant_tx(_PoolDeUnaConexion(conn), escenario["a"]) as tx:
        await tx.fetchrow("select * from public.registrar_pedido_codigo_global(repeat('3', 64), 5)")
    restantes = await db_superuser.fetch("select email_hash from public.pedidos_codigo_web_global order by 1")
    assert [f["email_hash"] for f in restantes] == ["2" * 64, "3" * 64]


async def test_pedidos_simultaneos_del_mismo_email_en_negocios_distintos_respetan_el_tope_general(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 8, limite_codigos_por_email=3, limite_codigos_por_email_total=4)
    slugs = [escenario["slug_a"], escenario["slug_b"]]
    respuestas = await asyncio.gather(
        *[_pedir(app, slugs[n % 2], ip=f"198.51.100.{n + 1}") for n, app in enumerate(apps)]
    )
    estados = sorted(r.status_code for r in respuestas)
    assert estados == [202] * 4 + [429] * 4  # nunca 500 ni deadlock; entran exactamente los 4 del tope general
    assert await _globales_de_email(db_superuser) == 4


async def test_pedidos_cruzados_entre_negocios_con_emails_e_ips_compartidos_no_dan_deadlock_ni_error(
    conectar_como, escenario, db_superuser
):
    """Los locks por negocio (email, IP) y el general van siempre en ese orden: pedidos que comparten email o IP en
    cruz, entre los dos negocios y a la vez que canjes (lock `fallos:`), terminan sin deadlock y sin un solo 500."""
    apps = await _apps_concurrentes(conectar_como, 16)  # una conexión por pedido y por canje: nadie la comparte
    slugs = [escenario["slug_a"], escenario["slug_b"]]
    pedidos = [
        _pedir(app, slugs[(n // 2) % 2], email=f"e{n % 2}@ejemplo.test", ip=f"198.51.100.{n % 3 + 1}")
        for n, app in enumerate(apps[:12])
    ]
    canjes = [
        _canjear(app, slugs[n % 2], "000000", email=f"e{n % 2}@ejemplo.test", ip="198.51.100.9")
        for n, app in enumerate(apps[12:])
    ]
    respuestas = await asyncio.gather(*pedidos, *canjes)
    assert {r.status_code for r in respuestas[: len(pedidos)]} == {202}
    assert {r.status_code for r in respuestas[len(pedidos) :]} <= {200, 401}  # 200 solo si el código al azar acierta
    assert await _globales_de_email(db_superuser) == 12


# --- Si el envío falla, el pedido no cuenta para el email ni anula el código anterior -------------------------------


async def test_si_el_envio_falla_el_codigo_anterior_sigue_vigente_y_el_pedido_no_cuenta_para_el_email(
    conectar_como, escenario, db_superuser
):
    from turnos_email import ErrorEmail

    # El tope general cuenta los fallidos: se sube para que no tape lo que prueba este test (el del email).
    app = (await _apps_concurrentes(conectar_como, 1, limite_codigos_por_email_total=20))[0]
    slug = escenario["slug_a"]
    assert (await _pedir(app, slug, email="ana@ejemplo.test", ip="198.51.100.1")).status_code == 202
    app.state.cliente_email.error = ErrorEmail(estado_http=500)
    for n in range(6):
        r = await _pedir(app, slug, email="ana@ejemplo.test", ip=f"198.51.100.{n + 2}")
        assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    app.state.cliente_email.error = None
    # Con 1 exitoso y 6 fallidos, al volver el servicio quedan 4 pedidos exitosos libres por email.
    for n in range(4):
        assert (await _pedir(app, slug, email="ana@ejemplo.test", ip=f"192.0.2.{n + 1}")).status_code == 202
    assert (await _pedir(app, slug, email="ana@ejemplo.test", ip="192.0.2.9")).status_code == 429
    # Los fallidos quedan registrados (cuentan para la IP) pero nunca se activaron: no valen como código.
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.codigos_web where tenant_id = $1 and activado_at is null", escenario["a"]
        )
        == 6
    )


async def test_si_el_envio_falla_el_codigo_anterior_todavia_abre_sesion(conectar_como, escenario):
    from turnos_email import ErrorEmail

    app = (await _apps_concurrentes(conectar_como, 1))[0]
    slug = escenario["slug_a"]
    assert (await _pedir(app, slug)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    app.state.cliente_email.error = ErrorEmail()
    assert (await _pedir(app, slug)).status_code == 503
    assert (await _canjear(app, slug, anterior)).status_code == 200


async def test_el_envio_fallido_sigue_contando_para_la_ip_y_para_el_tope_general(
    conectar_como, escenario, db_superuser
):
    from turnos_email import ErrorEmail

    app = (await _apps_concurrentes(conectar_como, 1, limite_codigos_por_ip=3, limite_codigos_por_email_total=10))[0]
    slug = escenario["slug_a"]
    app.state.cliente_email.error = ErrorEmail()
    for n in range(3):
        assert (await _pedir(app, slug, email=f"p{n}@ejemplo.test", ip="192.0.2.5")).status_code == 503
    app.state.cliente_email.error = None
    r = await _pedir(app, slug, email="otra@ejemplo.test", ip="192.0.2.5")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert await _globales_de_email(db_superuser) == 3


async def test_seis_pedidos_simultaneos_con_el_envio_caido_no_agotan_el_tope_por_email(
    conectar_como, escenario, db_superuser
):
    from turnos_email import ErrorEmail

    apps = await _apps_concurrentes(conectar_como, 6)
    for app in apps:
        app.state.cliente_email.error = ErrorEmail()
    respuestas = await asyncio.gather(
        *[_pedir(app, escenario["slug_a"], ip=f"198.51.100.{n + 1}") for n, app in enumerate(apps)]
    )
    assert [r.status_code for r in respuestas] == [503] * 6
    for app in apps:
        app.state.cliente_email.error = None
    assert (await _pedir(apps[0], escenario["slug_a"], ip="192.0.2.77")).status_code == 202


async def test_un_pedido_exitoso_queda_activado_y_uno_fallido_no(conectar_como, escenario, db_superuser):
    from turnos_email import ErrorEmail

    app = (await _apps_concurrentes(conectar_como, 1))[0]
    slug = escenario["slug_a"]
    assert (await _pedir(app, slug)).status_code == 202
    app.state.cliente_email.error = ErrorEmail()
    assert (await _pedir(app, slug)).status_code == 503
    filas = await db_superuser.fetch(
        "select activado_at is not null as activado, usado_at is not null as usado "
        "from public.codigos_web where tenant_id = $1 order by created_at",
        escenario["a"],
    )
    assert [(f["activado"], f["usado"]) for f in filas] == [(True, False), (False, True)]


async def test_durante_el_envio_el_codigo_anterior_sigue_entrando_con_el_rol_real(conectar_como, escenario):
    app = (await _apps_concurrentes(conectar_como, 1))[0]
    slug = escenario["slug_a"]
    assert (await _pedir(app, slug)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()
    vistos: dict = {}

    async def durante(_texto: str) -> None:
        vistos["anterior"] = (await _canjear(app, slug, anterior)).status_code

    app.state.cliente_email.durante_envio = durante
    assert (await _pedir(app, slug, ip="192.0.2.9")).status_code == 202
    assert vistos == {"anterior": 200}


async def test_una_cancelacion_durante_el_envio_deja_el_pedido_sin_activar_y_el_anterior_vigente(
    conectar_como, escenario, db_superuser
):
    app = (await _apps_concurrentes(conectar_como, 1))[0]
    slug = escenario["slug_a"]
    assert (await _pedir(app, slug)).status_code == 202
    anterior = app.state.cliente_email.ultimo_codigo()

    async def cancelado(_texto: str) -> None:
        raise asyncio.CancelledError

    app.state.cliente_email.durante_envio = cancelado
    with pytest.raises(asyncio.CancelledError):
        await _pedir(app, slug, ip="192.0.2.9")
    app.state.cliente_email.durante_envio = None
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.codigos_web where tenant_id = $1 and activado_at is null", escenario["a"]
        )
        == 1
    )
    assert (await _canjear(app, slug, anterior)).status_code == 200


async def test_un_pendiente_de_mas_de_dos_minutos_no_cuenta_para_el_email_pero_si_para_la_ip(
    conectar_como, escenario, db_superuser
):
    app = (await _apps_concurrentes(conectar_como, 1, limite_codigos_por_email=1, limite_codigos_por_ip=2))[0]
    slug = escenario["slug_a"]

    async def cancelado(_texto: str) -> None:
        raise asyncio.CancelledError

    app.state.cliente_email.durante_envio = cancelado
    with pytest.raises(asyncio.CancelledError):
        await _pedir(app, slug, ip="192.0.2.9")
    app.state.cliente_email.durante_envio = None
    assert (await _pedir(app, slug, ip="192.0.2.10")).status_code == 429  # reciente: se asume un envío en curso
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '3 minutes', "
        "expira_at = now() + interval '7 minutes' where activado_at is null"
    )
    assert (await _pedir(app, slug, ip="192.0.2.9")).status_code == 202  # ya no cuenta para el email
    assert (await _pedir(app, slug, ip="192.0.2.9", email="otra@ejemplo.test")).status_code == 429  # sí para la IP


async def test_la_web_no_puede_crear_un_pedido_ya_activado_pero_si_activarlo_despues(conectar_como, escenario):
    pool = _PoolDeUnaConexion(await conectar_como("web_reservas"))
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.execute(
                "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, expira_at, activado_at) "
                "values ($1, repeat('c', 64), repeat('d', 64), now() + interval '5 minutes', now())",
                escenario["a"],
            )
    async with tenant_tx(pool, escenario["a"]) as tx:
        codigo_id = await tx.fetchval(
            "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, expira_at) "
            "values ($1, repeat('c', 64), repeat('d', 64), now() + interval '5 minutes') returning id",
            escenario["a"],
        )
        assert await acceso.activar_codigo(tx, tenant_id=escenario["a"], codigo_id=codigo_id) is True
        assert await acceso.activar_codigo(tx, tenant_id=escenario["a"], codigo_id=codigo_id) is False  # una sola vez


async def test_el_tope_del_servicio_entero_se_llena_con_el_rol_real_y_no_deja_nada_del_rechazado(
    conectar_como, escenario, db_superuser
):
    app = (await _apps_concurrentes(conectar_como, 1, limite_codigos_por_servicio=3))[0]
    estados = [
        (await _pedir(app, escenario["slug_a"], email=f"p{n}@ejemplo.test", ip=f"198.51.100.{n + 1}")).status_code
        for n in range(4)
    ]
    assert estados == [202, 202, 202, 429]
    r = await _pedir(app, escenario["slug_b"], email="otra@ejemplo.test", ip="198.51.100.50")
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 3600
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.pedidos_codigo_web_global where email_hash = $1",
            acceso.hash_servicio(CLAVE_HMAC),
        )
        == 3
    )
    assert await _globales_de_email(db_superuser) == 3 and len(app.state.cliente_email.enviados) == 3


async def test_pedidos_simultaneos_respetan_el_tope_del_servicio_sin_deadlock(conectar_como, escenario):
    apps = await _apps_concurrentes(conectar_como, 8, limite_codigos_por_servicio=5)
    slugs = [escenario["slug_a"], escenario["slug_b"]]
    respuestas = await asyncio.gather(
        *[_pedir(app, slugs[n % 2], email=f"p{n}@ejemplo.test", ip=f"198.51.100.{n + 1}") for n, app in enumerate(apps)]
    )
    assert sorted(r.status_code for r in respuestas) == [202] * 5 + [429] * 3
