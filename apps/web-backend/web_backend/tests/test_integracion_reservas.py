"""Reservas contra Postgres real con el rol `web_reservas`: el alta, los avisos en el outbox, el consentimiento,
el tope por IP con conexiones simultáneas, la auditoría con el actor `web` y el aislamiento entre negocios.

Lo que el doble en memoria de los tests unitarios no puede probar: el SQL, los checks y triggers de las tablas, los
grants por columna, la RLS con el rol real y los locks.
"""

import asyncio
import hashlib
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from platform_tenancy import tenant_tx  # noqa: E402
from turnos_negocio import ZONA_HORARIA  # noqa: E402

from web_backend import acceso, cookie_sesion  # noqa: E402
from web_backend.app import crear_app  # noqa: E402
from web_backend.politica import VERSION_POLITICA  # noqa: E402
from web_backend.reservas import hash_ip_reserva  # noqa: E402
from web_backend.tests.soporte import CAMPOS_DE_TURNO_PROPIO, CLAVE_HMAC, config_prueba, http  # noqa: E402
from web_backend.tests.soporte_acceso import EmailFalso, TurnstileFalso  # noqa: E402
from web_backend.tests.test_integracion import (  # noqa: E402
    _borrar,
    _catalogo,
    _hora,
    _negocio,
    _PoolDeUnaConexion,
)
from web_backend.tests.test_integracion_acceso import _abrir_sesion, _cookie, _encabezados  # noqa: E402
from web_backend.tests.test_integracion_datos import _borrada, _con_origen  # noqa: E402

TABLAS = (
    "claves_reserva_web",
    "audit_log",
    "notification_outbox",
    "reservas_web_ip",
    "bookings",
    "sesiones_web",
    "codigos_web",
    "canales_cliente",
    "end_customers",
    "availability_blocks",
    "availability_rules",
    "professional_services",
    "professionals",
    "services",
)
EMAIL_ANA = "ana.perez@ejemplo.test"
EMAIL_BETO = "beto.gomez@ejemplo.test"
NOMBRE = "Ana Pérez"
TELEFONO = "11 5555-0123"
TELEFONO_E164 = "+5491155550123"
IP = "203.0.113.10"


def _proximo_lunes() -> str:
    """Un lunes a más de una semana de hoy (la agenda de prueba es de los lunes), como `AAAA-MM-DD`."""
    dia = date.today() + timedelta(days=8)
    while dia.weekday() != 0:
        dia += timedelta(days=1)
    return dia.isoformat()


def _inicio(hhmm: str) -> str:
    return _hora(_proximo_lunes(), hhmm).astimezone(ZONA_HORARIA).isoformat()


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios activos con su catálogo: servicio y profesional en modo `auto`, agenda los lunes de 9 a 12."""
    sufijo = uuid.uuid4().hex[:8]
    a = await _negocio(db_superuser, nombre="Estética Sol", slug=f"it-res-a-{sufijo}")
    b = await _negocio(db_superuser, nombre="Barbería Luna", slug=f"it-res-b-{sufijo}")
    s_a, p_a = await _catalogo(db_superuser, a, servicio="Corte", profesional="Ana")
    s_b, p_b = await _catalogo(db_superuser, b, servicio="Barba", profesional="Beto")
    try:
        yield {
            "a": a,
            "b": b,
            "slug_a": f"it-res-a-{sufijo}",
            "slug_b": f"it-res-b-{sufijo}",
            "servicio_a": s_a,
            "profesional_a": p_a,
            "servicio_b": s_b,
            "profesional_b": p_b,
        }
    finally:
        for tabla in TABLAS:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", [a, b])


async def _app(conectar_como, **config):
    conn = await conectar_como("web_reservas")
    bitacora: list[str] = []
    return crear_app(
        config_prueba(**config),
        pool=_PoolDeUnaConexion(conn),
        configurar_observabilidad=False,
        turnstile=TurnstileFalso(bitacora),
        cliente_email=EmailFalso(bitacora),
    )


@pytest.fixture
async def servicio(conectar_como, escenario):
    return await _app(conectar_como)


def _cuerpo(escenario, **cambios) -> dict:
    base = {
        "servicio_id": str(escenario["servicio_a"]),
        "profesional_id": str(escenario["profesional_a"]),
        "inicio": _inicio("10:00"),
        "nombre": NOMBRE,
        "telefono": TELEFONO,
        "acepta_politica": True,
        "version_politica": VERSION_POLITICA,
    }
    base.update(cambios)
    return {k: v for k, v in base.items() if v is not ...}


async def _reservar(app, escenario, token, *, slug=None, tenant=None, ip=IP, **cambios):
    tenant = tenant or escenario["a"]
    return await http(app).post(
        f"/negocios/{slug or escenario['slug_a']}/reservas",
        json=_cuerpo(escenario, **cambios),
        headers={**_encabezados(ip), **_cookie(token, tenant)},
    )


async def _sesion(app, escenario, email=EMAIL_ANA, *, slug=None, tenant=None) -> str:
    return await _abrir_sesion(app, slug or escenario["slug_a"], tenant or escenario["a"], email=email)


async def _ficha(db, tenant, email=EMAIL_ANA):
    return await db.fetchrow(
        "select id, name, phone, email, politica_version, politica_aceptada_at from public.end_customers "
        "where tenant_id = $1 and lower(email) = $2",
        tenant,
        email,
    )


async def _contar(db, tabla: str, tenant) -> int:
    return await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


# --- La reserva ---


async def test_reservar_crea_el_turno_la_politica_los_avisos_y_la_auditoria_en_una_transaccion(
    servicio, escenario, db_superuser
):
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token)
    assert r.status_code == 201, r.text
    cuerpo = r.json()
    assert (cuerpo["estado"], cuerpo["servicio"], cuerpo["profesional"], cuerpo["vence_en"]) == (
        "confirmed",
        "Corte",
        "Ana",
        None,
    )
    ficha = await _ficha(db_superuser, escenario["a"])
    assert (ficha["name"], ficha["phone"], ficha["politica_version"]) == (NOMBRE, TELEFONO_E164, VERSION_POLITICA)
    assert ficha["politica_aceptada_at"] is not None
    turno = await db_superuser.fetchrow(
        "select id, end_customer_id, service_id, professional_id, status, pending_expires_at, "
        "lower(time_range) as inicio, upper(time_range) - lower(time_range) as duracion "
        "from public.bookings where tenant_id = $1",
        escenario["a"],
    )
    assert str(turno["id"]) == cuerpo["id"] and turno["end_customer_id"] == ficha["id"]
    assert (turno["service_id"], turno["professional_id"]) == (escenario["servicio_a"], escenario["profesional_a"])
    assert (turno["status"], turno["pending_expires_at"], turno["duracion"]) == (
        "confirmed",
        None,
        timedelta(minutes=30),
    )
    assert turno["inicio"] == _hora(_proximo_lunes(), "10:00")
    # Los avisos quedan en el outbox, pendientes, sin enviar nada desde la web.
    avisos = await db_superuser.fetch(
        "select destino, template, end_customer_id, channel, status, params->>'booking_id' as turno "
        "from public.notification_outbox where tenant_id = $1 order by destino, template",
        escenario["a"],
    )
    # y, por ser un turno confirmado, la sincronización de Google Calendar (sin texto ni destinatarios)
    assert [(f["destino"], f["template"], f["status"]) for f in avisos] == [
        ("cliente", "reserva_confirmada", "pending"),
        ("negocio", "aviso_negocio_reserva", "pending"),
        ("negocio", "sincronizacion_calendar", "pending"),
    ]
    assert {f["turno"] for f in avisos} == {str(turno["id"])}
    assert avisos[0]["end_customer_id"] == ficha["id"] and avisos[0]["channel"] == "email"
    assert servicio.state.cliente_email.enviados[-1]["asunto"] != ""  # el único envío fue el del código de acceso
    assert len(servicio.state.cliente_email.enviados) == 1
    # La auditoría: actor `web` con la ficha como actor, sin datos de la persona.
    filas = await db_superuser.fetch(
        "select action, actor_type, actor_id, entity, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action in ('booking_created', 'web_politica_aceptada', 'web_ficha_completada') "
        "order by chain_seq",
        escenario["a"],
    )
    assert [f["action"] for f in filas] == ["web_ficha_completada", "web_politica_aceptada", "booking_created"]
    assert {(f["actor_type"], f["actor_id"]) for f in filas} == {("web", ficha["id"])}
    for f in filas:
        assert NOMBRE not in f["metadata"] and TELEFONO_E164 not in f["metadata"] and EMAIL_ANA not in f["metadata"]
    # El tope por IP guardó solo el HMAC de la IP.
    hashes = [f["ip_hash"] for f in await db_superuser.fetch("select ip_hash from public.reservas_web_ip")]
    assert hashes == [hash_ip_reserva(CLAVE_HMAC, escenario["a"], IP)]


async def test_en_modo_aprobacion_el_turno_queda_pendiente_con_vencimiento(servicio, escenario, db_superuser):
    await db_superuser.execute(
        "update public.professional_services set confirmation_mode = 'approval' where tenant_id = $1", escenario["a"]
    )
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token)
    assert r.status_code == 201 and r.json()["estado"] == "pending" and r.json()["vence_en"] is not None
    turno = await db_superuser.fetchrow(
        "select status, pending_expires_at from public.bookings where tenant_id = $1", escenario["a"]
    )
    assert turno["status"] == "pending" and turno["pending_expires_at"] is not None
    plantillas = await db_superuser.fetch(
        "select template from public.notification_outbox where tenant_id = $1 order by destino", escenario["a"]
    )
    # un pendiente no va al calendario: no hay sincronización
    assert [f["template"] for f in plantillas] == ["reserva_pendiente", "aviso_negocio_aprobacion"]


async def test_sin_consentimiento_no_se_escribe_nada(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    antes = await db_superuser.fetchval("select count(*) from public.audit_log where tenant_id = $1", escenario["a"])
    for cambios, estado, codigo in (
        ({"acepta_politica": False}, 422, "consentimiento_requerido"),
        ({"version_politica": "otra-version"}, 409, "politica_desactualizada"),
    ):
        r = await _reservar(servicio, escenario, token, **cambios)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (estado, codigo)
    ficha = await _ficha(db_superuser, escenario["a"])
    assert (ficha["name"], ficha["phone"], ficha["politica_version"], ficha["politica_aceptada_at"]) == (
        None,
        None,
        None,
        None,
    )
    for tabla in ("bookings", "notification_outbox", "reservas_web_ip"):
        assert await _contar(db_superuser, tabla, escenario["a"]) == 0
    assert (
        await db_superuser.fetchval("select count(*) from public.audit_log where tenant_id = $1", escenario["a"])
        == antes
    )


async def test_quien_ya_acepto_la_politica_vigente_reserva_de_nuevo_sin_aceptarla(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    r = await _reservar(
        servicio,
        escenario,
        token,
        inicio=_inicio("11:00"),
        acepta_politica=...,
        version_politica=...,
        nombre=...,
        telefono=...,
    )
    assert r.status_code == 201
    acciones = [
        f["action"]
        for f in await db_superuser.fetch("select action from public.audit_log where tenant_id = $1", escenario["a"])
    ]
    assert acciones.count("web_politica_aceptada") == 1


async def test_un_horario_ocupado_da_409_y_no_deja_nada_de_esa_reserva(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    assert (await _reservar(servicio, escenario, ana)).status_code == 201
    r = await _reservar(servicio, escenario, beto)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    ficha = await _ficha(db_superuser, escenario["a"], EMAIL_BETO)
    assert (ficha["politica_version"], ficha["name"], ficha["phone"]) == (None, None, None)


async def test_el_telefono_de_otro_cliente_no_da_acceso_a_su_ficha(servicio, escenario, db_superuser):
    ajena = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, name, phone) values ($1, 'Beto Gómez', $2) returning id",
        escenario["a"],
        TELEFONO_E164,
    )
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token)
    assert r.status_code == 201
    ana = await _ficha(db_superuser, escenario["a"])
    assert ana["id"] != ajena
    assert await db_superuser.fetchval("select count(*) from public.bookings where end_customer_id = $1", ajena) == 0
    otra = await db_superuser.fetchrow(
        "select name, phone, politica_version from public.end_customers where id = $1", ajena
    )
    assert (otra["name"], otra["phone"], otra["politica_version"]) == ("Beto Gómez", TELEFONO_E164, None)
    assert "Beto" not in r.text
    mis = (
        await http(servicio).get(f"/negocios/{escenario['slug_a']}/mis-turnos", headers=_cookie(token, escenario["a"]))
    ).json()
    assert len(mis["turnos"]) == 1


async def test_un_servicio_o_profesional_de_otro_negocio_da_404(servicio, escenario, db_superuser):
    token = await _sesion(servicio, escenario)
    for cambios in (
        {"servicio_id": str(escenario["servicio_b"])},
        {"profesional_id": str(escenario["profesional_b"])},
    ):
        r = await _reservar(servicio, escenario, token, **cambios)
        assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"
    assert (
        await _contar(db_superuser, "bookings", escenario["a"]) == 0
        and await _contar(db_superuser, "bookings", escenario["b"]) == 0
    )


async def test_los_alias_de_un_mismo_buzon_comparten_el_cupo_de_turnos_activos(servicio, escenario, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = settings || "
        "'{\"booking_max_active_per_customer\": 1}'::jsonb where id = $1",
        escenario["a"],
    )
    primero = await _sesion(servicio, escenario, "ana.perez@gmail.com")
    assert (await _reservar(servicio, escenario, primero)).status_code == 201
    for hhmm, variante in (("09:00", "anaperez@gmail.com"), ("11:00", "ana.perez+1@gmail.com")):
        token = await _sesion(servicio, escenario, variante)
        r = await _reservar(servicio, escenario, token, inicio=_inicio(hhmm))
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "tope_de_turnos_activos"
    # otro buzón no comparte el cupo y la ficha conserva el email tal como lo cargó la persona
    otro = await _sesion(servicio, escenario, "beto@gmail.com")
    assert (await _reservar(servicio, escenario, otro, inicio=_inicio("11:00"))).status_code == 201
    assert (await _ficha(db_superuser, escenario["a"], "ana.perez+1@gmail.com"))["email"] == "ana.perez+1@gmail.com"


async def test_los_limites_del_negocio_se_aplican(servicio, escenario, db_superuser):
    await db_superuser.execute(
        "update public.tenants set settings = settings || "
        "'{\"booking_max_active_per_customer\": 1}'::jsonb where id = $1",
        escenario["a"],
    )
    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    r = await _reservar(servicio, escenario, token, inicio=_inicio("11:00"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "tope_de_turnos_activos"
    ayer = (date.today() - timedelta(days=1)).isoformat()
    r = await _reservar(servicio, escenario, token, inicio=f"{ayer}T10:00:00-03:00")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_insuficiente"


async def test_reservar_sobre_un_pendiente_vencido_lo_cancela_y_avisa(servicio, escenario, db_superuser):
    ficha_beto = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, name, email) values ($1, 'Beto', $2) returning id",
        escenario["a"],
        EMAIL_BETO,
    )
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'email', $3, now())",
        escenario["a"],
        ficha_beto,
        EMAIL_BETO,
    )
    vencido = await db_superuser.fetchval(
        "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status, "
        "pending_expires_at) values ($1, $2, $3, $4, tstzrange($5, $6), 'pending', now() - interval '5 minutes') "
        "returning id",
        escenario["a"],
        ficha_beto,
        escenario["servicio_a"],
        escenario["profesional_a"],
        _hora(_proximo_lunes(), "10:00"),
        _hora(_proximo_lunes(), "10:30"),
    )
    token = await _sesion(servicio, escenario)
    r = await _reservar(servicio, escenario, token)
    assert r.status_code == 201, r.text
    assert await db_superuser.fetchval("select status from public.bookings where id = $1", vencido) == "cancelled"
    plantillas = {
        (f["template"], f["end_customer_id"])
        for f in await db_superuser.fetch(
            "select template, end_customer_id from public.notification_outbox where tenant_id = $1", escenario["a"]
        )
    }
    assert ("turno_vencido", ficha_beto) in plantillas


# --- Mis turnos y aislamiento ---


async def test_mis_turnos_lista_solo_los_de_la_ficha_y_del_negocio(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    ana_en_b = await _sesion(servicio, escenario, EMAIL_ANA, slug=escenario["slug_b"], tenant=escenario["b"])
    assert (await _reservar(servicio, escenario, ana)).status_code == 201
    assert (
        await _reservar(servicio, escenario, beto, inicio=_inicio("11:00"), nombre="Beto", telefono="11 4444-0001")
    ).status_code == 201
    r = await _reservar(
        servicio,
        escenario,
        ana_en_b,
        slug=escenario["slug_b"],
        tenant=escenario["b"],
        servicio_id=str(escenario["servicio_b"]),
        profesional_id=str(escenario["profesional_b"]),
    )
    assert r.status_code == 201

    async def _mis(token, slug, tenant):
        r = await http(servicio).get(f"/negocios/{slug}/mis-turnos", headers=_cookie(token, tenant))
        assert r.status_code == 200
        return r.json()["turnos"]

    de_ana = await _mis(ana, escenario["slug_a"], escenario["a"])
    de_beto = await _mis(beto, escenario["slug_a"], escenario["a"])
    de_ana_en_b = await _mis(ana_en_b, escenario["slug_b"], escenario["b"])
    assert [t["servicio"] for t in de_ana] == ["Corte"] and [t["inicio"][11:16] for t in de_ana] == ["10:00"]
    assert [t["inicio"][11:16] for t in de_beto] == ["11:00"]
    assert [t["servicio"] for t in de_ana_en_b] == ["Barba"]
    assert all(set(t) == CAMPOS_DE_TURNO_PROPIO for t in de_ana)
    # Las fichas de la misma persona en dos negocios son distintas.
    assert (await _ficha(db_superuser, escenario["a"]))["id"] != (await _ficha(db_superuser, escenario["b"]))["id"]


async def test_la_sesion_de_un_negocio_no_reserva_ni_lista_en_el_otro(servicio, escenario, db_superuser):
    token_a = await _sesion(servicio, escenario)
    r = await _reservar(
        servicio,
        escenario,
        token_a,
        slug=escenario["slug_b"],
        tenant=escenario["a"],
        servicio_id=str(escenario["servicio_b"]),
        profesional_id=str(escenario["profesional_b"]),
    )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    # Ni siquiera con el token de A puesto en la cookie de B.
    ajena = {"Cookie": f"{cookie_sesion.nombre(escenario['b'])}={token_a}"}
    assert (await http(servicio).get(f"/negocios/{escenario['slug_b']}/mis-turnos", headers=ajena)).status_code == 401
    assert await _contar(db_superuser, "bookings", escenario["b"]) == 0


async def test_el_rol_de_la_web_solo_ve_las_reservas_de_su_contexto(servicio, escenario, conectar_como):
    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    async with tenant_tx(pool, escenario["b"]) as tx:
        for tabla in ("bookings", "reservas_web_ip", "notification_outbox"):
            if tabla == "notification_outbox":
                continue  # la web no lee el outbox (ni el suyo): solo lo escribe por funciones
            assert await tx.fetchval(f"select count(*) from public.{tabla}") == 0  # noqa: S608
    async with tenant_tx(pool, escenario["a"]) as tx:
        assert await tx.fetchval("select count(*) from public.reservas_web_ip") == 1
    assert await conn.fetchval("select count(*) from public.reservas_web_ip") == 0  # sin contexto, nada


# --- Concurrencia real ---


async def _apps_concurrentes(conectar_como, cantidad: int, **config):
    return [await _app(conectar_como, **config) for _ in range(cantidad)]


async def test_reservas_simultaneas_del_mismo_horario_terminan_en_un_turno_y_los_demas_409(
    conectar_como, escenario, db_superuser
):
    apps = await _apps_concurrentes(conectar_como, 5)
    tokens = [await _sesion(apps[0], escenario, f"p{n}@ejemplo.test") for n in range(5)]
    respuestas = await asyncio.gather(
        *[
            # Cada persona desde su red: desde una sola, la que no consigue el candado de la IP es 429, no 409.
            _reservar(
                app, escenario, token, ip=f"198.51.100.{n + 1}", nombre=f"Persona {n}", telefono=f"11 5555-010{n}"
            )
            for n, (app, token) in enumerate(zip(apps, tokens, strict=True))
        ]
    )
    assert sorted(r.status_code for r in respuestas) == [201] + [409] * 4
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 1


async def test_reservas_simultaneas_desde_una_ip_no_superan_el_tope_por_ip(conectar_como, escenario, db_superuser):
    apps = await _apps_concurrentes(conectar_como, 6, limite_reservas_por_ip=3)
    tokens = [await _sesion(apps[0], escenario, f"q{n}@ejemplo.test") for n in range(6)]
    horas = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]

    def pedir(n):
        datos = {"inicio": _inicio(horas[n]), "nombre": f"Persona {n}", "telefono": f"11 5555-020{n}"}
        return _reservar(apps[n], escenario, tokens[n], **datos)

    respuestas = await asyncio.gather(*[pedir(n) for n in range(6)])
    # Sin esperar el candado de la IP: a la vez entran como mucho las del tope y las demás piden reintentar.
    assert {r.status_code for r in respuestas} <= {201, 429}
    assert 1 <= sum(r.status_code == 201 for r in respuestas) <= 3
    assert all("retry-after" in r.headers for r in respuestas if r.status_code == 429)
    finales = [r if r.status_code == 201 else await pedir(n) for n, r in enumerate(respuestas)]
    assert sorted(r.status_code for r in finales) == [201] * 3 + [429] * 3
    assert {r.json()["detail"]["codigo"] for r in finales if r.status_code == 429} == {"demasiadas_reservas"}
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 3
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 3


async def test_el_tope_por_ip_no_cruza_negocios_ni_ips(conectar_como, escenario):
    app = await _app(conectar_como, limite_reservas_por_ip=1)
    token_a = await _sesion(app, escenario)
    token_b = await _sesion(app, escenario, slug=escenario["slug_b"], tenant=escenario["b"])
    assert (await _reservar(app, escenario, token_a)).status_code == 201
    assert (await _reservar(app, escenario, token_a, inicio=_inicio("11:00"))).status_code == 429
    assert (await _reservar(app, escenario, token_a, inicio=_inicio("11:00"), ip="198.51.100.7")).status_code == 201
    r = await _reservar(
        app,
        escenario,
        token_b,
        slug=escenario["slug_b"],
        tenant=escenario["b"],
        servicio_id=str(escenario["servicio_b"]),
        profesional_id=str(escenario["profesional_b"]),
    )
    assert r.status_code == 201


# --- Privilegios del rol real ---


async def test_la_web_no_puede_cambiar_lo_que_fija_la_base_de_la_tabla_de_ips_ni_borrar(
    servicio, escenario, conectar_como
):
    import asyncpg

    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    for sql in (
        "update public.reservas_web_ip set ip_hash = $1",
        "delete from public.reservas_web_ip",
        "insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) values ($2, $1, now())",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                if "$2" in sql:
                    await tx.execute(sql, hashlib.sha256(b"x").hexdigest(), escenario["a"])
                elif "$1" in sql:
                    await tx.execute(sql, hashlib.sha256(b"x").hexdigest())
                else:
                    await tx.execute(sql)
    with pytest.raises(asyncpg.PostgresError):
        async with tenant_tx(pool, escenario["a"]) as tx:
            await tx.execute(
                "insert into public.reservas_web_ip (tenant_id, ip_hash) values ($1, $2)",
                escenario["b"],
                hashlib.sha256(b"y").hexdigest(),
            )


# --- Interacción con el borrado de los propios datos -----------------------------------------------------------------


async def test_borrar_los_propios_datos_funciona_con_una_ficha_que_reservo_por_la_web(
    servicio, escenario, db_superuser
):
    """Consentimiento, nombre, teléfono, un turno confirmado y uno pendiente a futuro; después `DELETE /mis-datos`."""
    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    await db_superuser.execute(
        "update public.professional_services set confirmation_mode = 'approval' where tenant_id = $1", escenario["a"]
    )
    assert (await _reservar(servicio, escenario, token, inicio=_inicio("11:00"))).status_code == 201
    ficha = (await _ficha(db_superuser, escenario["a"]))["id"]
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.bookings where end_customer_id = $1 and status in ('confirmed', 'pending')",
            ficha,
        )
        == 2
    )

    ruta = f"/negocios/{escenario['slug_a']}/mis-datos"
    r = await http(servicio).delete(ruta, headers=_con_origen(token, escenario["a"]))
    assert r.status_code == 204 and _borrada(r, escenario["a"])

    fila = await db_superuser.fetchrow(
        "select name, phone, email, politica_version, politica_aceptada_at, deleted_at "
        "from public.end_customers where id = $1",
        ficha,
    )
    assert (fila["name"], fila["phone"], fila["email"], fila["politica_version"], fila["politica_aceptada_at"]) == (
        None,
        None,
        None,
        None,
        None,
    )
    assert fila["deleted_at"] is not None
    estados = {
        f["status"]
        for f in await db_superuser.fetch("select status from public.bookings where end_customer_id = $1", ficha)
    }
    assert estados == {"confirmed", "cancelled"}  # el pendiente futuro se cancela; el confirmado queda sin datos
    assert (
        await db_superuser.fetchval("select count(*) from public.sesiones_web where end_customer_id = $1", ficha) == 0
    )
    # Después, la sesión ya no existe: ni reservar ni ver turnos.
    assert (await _reservar(servicio, escenario, token, inicio=_inicio("09:00"))).status_code == 401
    assert (
        await http(servicio).get(f"/negocios/{escenario['slug_a']}/mis-turnos", headers=_cookie(token, escenario["a"]))
    ).status_code == 401


async def test_reservas_web_ip_no_guarda_nada_ligado_a_la_persona(servicio, escenario, db_superuser):
    columnas = {
        f["column_name"]
        for f in await db_superuser.fetch(
            "select column_name from information_schema.columns "
            "where table_schema = 'public' and table_name = 'reservas_web_ip'"
        )
    }
    assert columnas == {"id", "tenant_id", "ip_hash", "created_at"}
    token = await _sesion(servicio, escenario)
    assert (await _reservar(servicio, escenario, token)).status_code == 201
    fila = await db_superuser.fetchrow(
        "select ip_hash from public.reservas_web_ip where tenant_id = $1", escenario["a"]
    )
    assert fila["ip_hash"] == hash_ip_reserva(CLAVE_HMAC, escenario["a"], IP) and IP not in fila["ip_hash"]


# --- Reservas idempotentes (cabecera `Idempotency-Key`) ---

CLAVE = "3f2b8c1e-5a4d-4e6f-9b0a-1c2d3e4f5a6b"
OTRA_CLAVE = "9d1c7a20-6b3e-4f81-8a52-0e4f6b7c8d9a"


async def _reservar_con_clave(app, escenario, token, clave=CLAVE, *, slug=None, tenant=None, ip=IP, **cambios):
    tenant = tenant or escenario["a"]
    encabezados = {**_encabezados(ip), **_cookie(token, tenant)}
    if clave is not None:
        encabezados["Idempotency-Key"] = clave
    return await http(app).post(
        f"/negocios/{slug or escenario['slug_a']}/reservas", json=_cuerpo(escenario, **cambios), headers=encabezados
    )


async def _segundo_profesional(db, escenario) -> uuid.UUID:
    """Otro profesional que atiende el mismo servicio, con la misma agenda (lo que ofrece 'cualquiera')."""
    p = uuid.uuid4()
    await db.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Bruno')", p, escenario["a"]
    )
    await db.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) "
        "values ($1, $2, $3, 'auto')",
        escenario["a"],
        p,
        escenario["servicio_a"],
    )
    await db.execute(
        "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
        "values ($1, $2, 1, '09:00', '12:00')",
        escenario["a"],
        p,
    )
    return p


async def test_el_reintento_con_la_misma_clave_devuelve_el_mismo_turno_sin_crear_otro(
    servicio, escenario, db_superuser
):
    token = await _sesion(servicio, escenario)
    primera = await _reservar_con_clave(servicio, escenario, token)
    assert primera.status_code == 201, primera.text
    assert "idempotent-replayed" not in primera.headers
    asentado = [
        await _contar(db_superuser, t, escenario["a"])
        for t in ("bookings", "notification_outbox", "reservas_web_ip", "claves_reserva_web")
    ]
    assert asentado == [1, 3, 1, 1]
    repetida = await _reservar_con_clave(servicio, escenario, token)
    assert repetida.status_code == 201 and repetida.json() == primera.json()
    assert repetida.headers["idempotent-replayed"] == "true"
    assert [
        await _contar(db_superuser, t, escenario["a"])
        for t in ("bookings", "notification_outbox", "reservas_web_ip", "claves_reserva_web")
    ] == asentado
    clave = await db_superuser.fetchrow(
        "select booking_id, clave from public.claves_reserva_web where tenant_id = $1", escenario["a"]
    )
    assert str(clave["booking_id"]) == primera.json()["id"] and clave["clave"] == CLAVE


async def test_el_reintento_no_gasta_cupo_aunque_el_tope_por_ip_y_el_de_activos_esten_al_limite(
    conectar_como, escenario, db_superuser
):
    app = await _app(conectar_como, limite_reservas_por_ip=1)
    await db_superuser.execute(
        "update public.tenants set settings = settings || '{\"booking_max_active_per_customer\": 1}'::jsonb "
        "where id = $1",
        escenario["a"],
    )
    token = await _sesion(app, escenario)
    assert (await _reservar_con_clave(app, escenario, token)).status_code == 201
    sin_clave = await _reservar_con_clave(app, escenario, token, None, inicio=_inicio("11:00"))
    assert sin_clave.status_code in (409, 429)
    repetida = await _reservar_con_clave(app, escenario, token)
    assert repetida.status_code == 201 and repetida.headers["idempotent-replayed"] == "true"
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


async def test_reintento_tras_un_corte_despues_del_commit_con_cualquiera_no_salta_al_siguiente_profesional(
    servicio, escenario, db_superuser
):
    """El turno se confirmó pero la respuesta nunca llegó: el cliente reintenta con la misma clave. Ni con el mismo
    pedido ni con el siguiente profesional de 'cualquiera' se crea un segundo turno."""
    segundo = await _segundo_profesional(db_superuser, escenario)
    token = await _sesion(servicio, escenario)
    await _reservar_con_clave(servicio, escenario, token)  # la respuesta se pierde: nadie la lee
    turno = await db_superuser.fetchrow(
        "select id, professional_id from public.bookings where tenant_id = $1", escenario["a"]
    )
    mismo = await _reservar_con_clave(servicio, escenario, token)
    assert mismo.status_code == 201 and mismo.json()["id"] == str(turno["id"])
    siguiente = await _reservar_con_clave(servicio, escenario, token, profesional_id=str(segundo))
    assert siguiente.status_code == 409 and siguiente.json()["detail"]["codigo"] == "clave_reutilizada"
    filas = await db_superuser.fetch("select professional_id from public.bookings where tenant_id = $1", escenario["a"])
    assert [f["professional_id"] for f in filas] == [turno["professional_id"]]


@pytest.mark.parametrize(
    "cambio",
    [{"inicio": "otro"}, {"nombre": "Otra Persona"}, {"profesional_id": "otro"}],
    ids=["inicio", "nombre", "profesional"],
)
async def test_la_misma_clave_con_otro_cuerpo_es_409_clave_reutilizada(servicio, escenario, db_superuser, cambio):
    segundo = await _segundo_profesional(db_superuser, escenario)
    token = await _sesion(servicio, escenario)
    primera = await _reservar_con_clave(servicio, escenario, token)
    cambio = {
        k: (_inicio("11:00") if k == "inicio" else str(segundo) if k == "profesional_id" else v)
        for k, v in cambio.items()
    }
    r = await _reservar_con_clave(servicio, escenario, token, **cambio)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "clave_reutilizada"
    assert primera.json()["id"] not in r.text
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


async def test_la_clave_de_otra_persona_o_de_otro_negocio_no_devuelve_turnos_ajenos(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    de_ana = await _reservar_con_clave(servicio, escenario, ana)
    de_beto = await _reservar_con_clave(servicio, escenario, beto, inicio=_inicio("11:00"))
    assert de_beto.status_code == 201 and "idempotent-replayed" not in de_beto.headers
    assert de_beto.json()["id"] != de_ana.json()["id"]
    # Otro negocio, la misma clave: su propio turno, nunca el de A.
    token_b = await _sesion(servicio, escenario, slug=escenario["slug_b"], tenant=escenario["b"])
    de_b = await _reservar_con_clave(
        servicio,
        escenario,
        token_b,
        slug=escenario["slug_b"],
        tenant=escenario["b"],
        servicio_id=str(escenario["servicio_b"]),
        profesional_id=str(escenario["profesional_b"]),
    )
    assert de_b.status_code == 201 and "idempotent-replayed" not in de_b.headers
    assert de_b.json()["id"] not in (de_ana.json()["id"], de_beto.json()["id"])
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 2
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 1


async def test_reintentos_simultaneos_con_la_misma_clave_crean_un_solo_turno(conectar_como, escenario, db_superuser):
    apps = await _apps_concurrentes(conectar_como, 5)
    token = await _sesion(apps[0], escenario)
    respuestas = await asyncio.gather(*[_reservar_con_clave(app, escenario, token) for app in apps])
    assert [r.status_code for r in respuestas] == [201] * 5
    assert len({r.json()["id"] for r in respuestas}) == 1
    assert sum("idempotent-replayed" not in r.headers for r in respuestas) == 1
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 1


async def test_una_reserva_que_falla_no_deja_la_clave(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    beto = await _sesion(servicio, escenario, EMAIL_BETO)
    assert (await _reservar_con_clave(servicio, escenario, ana, OTRA_CLAVE)).status_code == 201
    r = await _reservar_con_clave(servicio, escenario, beto)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1
    libre = await _reservar_con_clave(servicio, escenario, beto, inicio=_inicio("11:00"))
    assert libre.status_code == 201 and await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 2


@pytest.mark.parametrize("estado", ["cancelled", "completed"])
async def test_si_el_turno_ya_no_esta_vigente_el_reintento_da_409_y_no_lo_presenta_como_reserva(
    servicio, escenario, db_superuser, estado
):
    token = await _sesion(servicio, escenario)
    primera = await _reservar_con_clave(servicio, escenario, token)
    await db_superuser.execute("update public.bookings set status = $2 where tenant_id = $1", escenario["a"], estado)
    r = await _reservar_con_clave(servicio, escenario, token)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "reserva_ya_no_vigente"
    assert "idempotent-replayed" not in r.headers and primera.json()["id"] not in r.text
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


@pytest.mark.parametrize("clave", ["", "abc", CLAVE + "0", CLAVE.replace("-", ""), "x" * 5000])
async def test_una_clave_invalida_es_422_con_su_codigo_y_no_toca_la_base(servicio, escenario, db_superuser, clave):
    token = await _sesion(servicio, escenario)
    r = await _reservar_con_clave(servicio, escenario, token, clave)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "clave_idempotencia_invalida"
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 0
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 0


async def test_si_el_turno_no_llega_a_insertarse_el_cierre_de_la_transaccion_da_409_y_no_500(
    servicio, escenario, db_superuser, monkeypatch
):
    """La FK de la clave al turno se verifica al cerrar la transacción (23503): es un error de dominio."""
    from turnos_dominio import alta  # noqa: PLC0415 - solo este test falsea el alta

    async def sin_insertar(conn, **datos):
        return alta.TurnoCreado(datos["turno_id"], datos["estado"], datos["pending_expires_at"])

    async def sin_avisos(*_args, **_kwargs):
        return None

    monkeypatch.setattr("web_backend.reservas.alta.crear_turno", sin_insertar)
    monkeypatch.setattr("web_backend.reservas._avisar", sin_avisos)
    token = await _sesion(servicio, escenario)
    r = await _reservar_con_clave(servicio, escenario, token)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "reserva_no_completada"
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 0
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 0


async def test_la_poda_de_claves_vencidas_no_rompe_la_reserva(servicio, escenario, db_superuser):
    """La poda global de cada llamada borra las claves de más de 24 horas, también las de otros negocios."""
    token_b = await _sesion(servicio, escenario, slug=escenario["slug_b"], tenant=escenario["b"])
    vieja = await _reservar_con_clave(
        servicio,
        escenario,
        token_b,
        OTRA_CLAVE,
        slug=escenario["slug_b"],
        tenant=escenario["b"],
        servicio_id=str(escenario["servicio_b"]),
        profesional_id=str(escenario["profesional_b"]),
    )
    assert vieja.status_code == 201
    await db_superuser.execute(
        "update public.claves_reserva_web set created_at = now() - interval '25 hours' where tenant_id = $1",
        escenario["b"],
    )
    token = await _sesion(servicio, escenario)
    assert (await _reservar_con_clave(servicio, escenario, token)).status_code == 201
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 0
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1


EMAILS_DEL_ALIAS = (
    "Ana.Perez@Gmail.com",
    "ana.perez+tienda@gmail.com",
    "a.b.c+x@googlemail.com",
    "..@gmail.com",
    "+.a@gmail.com",
    "Juan.Perez+1@Ejemplo.test",
    "juan.perez@ejemplo.test",
    "+a@ejemplo.test",
    "a++b@ejemplo.test",
    "a+@ejemplo.test",
    "Ñandú.Pérez+x@Ejemplo.TEST",
    "ana.perez@gmail.com.ar",
    "ana.perez@mail.googlemail.com",
)


async def test_el_alias_de_la_columna_generada_es_el_mismo_que_calcula_el_backend(escenario, db_superuser):
    """La regla está escrita dos veces (`acceso.email_alias` y la columna generada): mismos casos."""
    for email in EMAILS_DEL_ALIAS:
        await db_superuser.execute(
            "insert into public.end_customers (tenant_id, email) values ($1, $2)", escenario["a"], email
        )
    filas = await db_superuser.fetch(
        "select email, email_alias from public.end_customers where tenant_id = $1", escenario["a"]
    )
    assert {f["email"] for f in filas} == set(EMAILS_DEL_ALIAS)
    for fila in filas:
        assert fila["email_alias"] == acceso.email_alias(fila["email"]), fila["email"]


async def test_mis_turnos_distingue_rechazado_vencido_y_cancelado(servicio, escenario, db_superuser):
    ana = await _sesion(servicio, escenario)
    ana_en_b = await _sesion(servicio, escenario, EMAIL_ANA, slug=escenario["slug_b"], tenant=escenario["b"])
    ids = []
    for hora in ("10:00", "11:00"):
        r = await _reservar(servicio, escenario, ana, inicio=_inicio(hora))
        assert r.status_code == 201, r.text
        ids.append(uuid.UUID(r.json()["id"]))
    rechazado, cancelado = ids
    await db_superuser.execute(
        "update public.bookings set status = 'cancelled', cierre = 'rechazado' where id = $1", rechazado
    )
    await db_superuser.execute(
        "insert into public.rechazos_turno (tenant_id, booking_id, motivo) values ($1, $2, 'No atendemos ese día')",
        escenario["a"],
        rechazado,
    )
    # Vencido como lo deja cualquier camino: un pendiente con el plazo cumplido que se cancela.
    vencido = await db_superuser.fetchval(
        "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status,"
        " pending_expires_at) select tenant_id, end_customer_id, service_id, professional_id,"
        " tstzrange(lower(time_range) + interval '5 hours', upper(time_range) + interval '5 hours'), 'pending',"
        " now() - interval '1 minute' from public.bookings where id = $1 returning id",
        cancelado,
    )
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", vencido)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", cancelado)

    async def _cancelados(token, slug, tenant):
        r = await http(servicio).get(f"/negocios/{slug}/mis-turnos", headers=_cookie(token, tenant))
        assert r.status_code == 200, r.text
        return {t["id"]: (t["desenlace"], t["motivo"]) for t in r.json()["cancelados"]}

    assert await _cancelados(ana, escenario["slug_a"], escenario["a"]) == {
        str(rechazado): ("rechazado", "No atendemos ese día"),
        str(vencido): ("vencido", None),
        str(cancelado): ("cancelado", None),
    }
    assert await _cancelados(ana_en_b, escenario["slug_b"], escenario["b"]) == {}
