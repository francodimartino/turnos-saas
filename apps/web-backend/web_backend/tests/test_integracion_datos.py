"""Ver y borrar los propios datos contra Postgres real con el rol `web_reservas`.

Lo que el doble en memoria no puede probar: la verificación reciente con el reloj de la base, los grants por columna de
la columna nueva, `anonymize_end_customer` (con el actor `web`, los turnos futuros y los códigos ligados a la ficha),
la auditoría y el aislamiento entre negocios con dos tenants.
"""

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend import cookie_sesion  # noqa: E402
from web_backend.app import crear_app  # noqa: E402
from web_backend.tests import test_integracion_acceso as _acceso  # noqa: E402
from web_backend.tests.soporte import ORIGEN, config_prueba, http  # noqa: E402
from web_backend.tests.soporte_acceso import EmailFalso, TurnstileFalso  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _catalogo  # noqa: E402
from web_backend.tests.test_integracion_acceso import (  # noqa: E402
    EMAIL,
    EMAIL_NORMALIZADO,
    _abrir_sesion,
    _canjear,
    _cookie,
    _equivocado,
    _pedir,
)

UTC = timezone.utc  # noqa: UP017 - datetime.UTC no existe en Python 3.10
# Los escenarios de la prueba de acceso (dos negocios activos y la app con el rol real) sirven tal cual.
escenario = _acceso.escenario
servicio = _acceso.servicio
TABLAS_DE_LA_AGENDA = ("bookings", "availability_rules", "professional_services", "professionals", "services")


def _con_origen(token, tenant) -> dict:
    return {**_cookie(token, tenant), "Origin": ORIGEN}


async def _ficha(db, tenant, email=EMAIL_NORMALIZADO):
    return await db.fetchval(
        "select id from public.end_customers where tenant_id = $1 and lower(email) = $2", tenant, email
    )


async def _envejecer_verificacion(db, segundos):
    """Hace que la última verificación de las sesiones sea de hace `segundos` (el reloj es el de la base)."""
    await db.execute(
        "update public.sesiones_web set codigo_verificado_at = now() - make_interval(secs => $1)", segundos
    )


def _borrada(respuesta, tenant) -> bool:
    cookie = SimpleCookie(respuesta.headers["set-cookie"])[cookie_sesion.nombre(tenant)]
    return cookie.value == "" and cookie["max-age"] == "0"


# --- La verificación reciente ---------------------------------------------------------------------------------------


async def test_la_sesion_recien_abierta_ve_sus_datos_y_la_verificacion_queda_en_la_sesion(
    servicio, escenario, db_superuser
):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    ficha = await _ficha(db_superuser, escenario["a"])
    await db_superuser.execute(
        "update public.end_customers set name = 'Ana Pérez', phone = '+5491155550123', politica_version = 'v1', "
        "politica_aceptada_at = '2026-10-01T12:00:00Z' where id = $1",
        ficha,
    )
    r = await http(servicio).get(f"/negocios/{escenario['slug_a']}/mis-datos", headers=_cookie(token, escenario["a"]))
    assert r.status_code == 200
    assert r.json() == {
        "nombre": "Ana Pérez",
        "telefono": "+5491155550123",
        "email": EMAIL_NORMALIZADO,
        "canales": [{"canal": "email", "identificador": EMAIL_NORMALIZADO, "verificado": True}],
        "politica": {"version": "v1", "aceptada_at": "2026-10-01T12:00:00Z"},
        "lista_espera": [],
    }
    verificada = await db_superuser.fetchval("select codigo_verificado_at - created_at from public.sesiones_web")
    assert abs(verificada.total_seconds()) < 5


@pytest.mark.parametrize(("segundos", "estado"), [(9 * 60 + 59, 200), (10 * 60 + 1, 403)], ids=["9:59", "10:01"])
async def test_el_borde_de_los_diez_minutos_lo_decide_el_reloj_de_la_base(
    servicio, escenario, db_superuser, segundos, estado
):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    await _envejecer_verificacion(db_superuser, segundos)
    ruta = f"/negocios/{escenario['slug_a']}/mis-datos"
    r = await http(servicio).get(ruta, headers=_cookie(token, escenario["a"]))
    assert r.status_code == estado
    if estado == 403:
        assert r.json()["detail"]["codigo"] == "requiere_codigo_reciente"
        borrar = await http(servicio).delete(ruta, headers=_con_origen(token, escenario["a"]))
        assert borrar.status_code == 403
        assert await db_superuser.fetchval("select deleted_at is null from public.end_customers")


async def test_reautenticar_con_un_codigo_nuevo_renueva_la_verificacion_y_audita_con_el_actor_web(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    token = await _abrir_sesion(servicio, slug, tenant)
    await _envejecer_verificacion(db_superuser, 3600)
    cliente = http(servicio)
    assert (await cliente.get(f"/negocios/{slug}/mis-datos", headers=_cookie(token, tenant))).status_code == 403
    assert (await _pedir(servicio, slug)).status_code == 202
    codigo = servicio.state.cliente_email.ultimo_codigo()
    r = await cliente.post(
        f"/negocios/{slug}/sesion/reautenticar",
        json={"email": EMAIL, "codigo": codigo},
        headers=_con_origen(token, tenant),
    )
    assert r.status_code == 200 and r.json() == {"estado": "reautenticada", "vigencia_minutos": 10}
    assert await db_superuser.fetchval(
        "select now() - codigo_verificado_at < interval '1 minute' from public.sesiones_web"
    )
    assert (await cliente.get(f"/negocios/{slug}/mis-datos", headers=_cookie(token, tenant))).status_code == 200
    fila = await db_superuser.fetchrow(
        "select actor_type, actor_id, tenant_id, entity, metadata::text as metadata from public.audit_log "
        "where action = 'web_sesion_reautenticada'"
    )
    ficha = await _ficha(db_superuser, tenant)
    assert (fila["actor_type"], fila["actor_id"], fila["tenant_id"], fila["entity"]) == (
        "web",
        ficha,
        tenant,
        "sesiones_web",
    )
    assert EMAIL_NORMALIZADO not in (fila["metadata"] or "") and codigo not in (fila["metadata"] or "")


async def test_reautenticar_rechaza_codigo_usado_vencido_equivocado_sexto_intento_y_email_ajeno(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    cliente = http(servicio)
    assert (await _pedir(servicio, slug)).status_code == 202
    codigo_del_ingreso = servicio.state.cliente_email.ultimo_codigo()
    r = await _canjear(servicio, slug, codigo_del_ingreso)
    token = SimpleCookie(r.headers["set-cookie"])[cookie_sesion.nombre(tenant)].value
    await _envejecer_verificacion(db_superuser, 3600)
    ruta = f"/negocios/{slug}/sesion/reautenticar"

    async def reautenticar(codigo, email=EMAIL, ip="203.0.113.10"):
        return await cliente.post(
            ruta,
            json={"email": email, "codigo": codigo},
            headers={**_con_origen(token, tenant), "CF-Connecting-IP": ip},
        )

    # El código con el que se abrió la sesión ya se usó.
    usado = await reautenticar(codigo_del_ingreso)
    assert usado.status_code == 401 and usado.json()["detail"]["codigo"] == "codigo_invalido"

    # Un código vencido.
    await _pedir(servicio, slug)
    vencido = servicio.state.cliente_email.ultimo_codigo()
    await db_superuser.execute(
        "update public.codigos_web set created_at = now() - interval '11 minutes', "
        "expira_at = now() - interval '1 minute' where usado_at is null"
    )
    assert (await reautenticar(vencido)).status_code == 401

    # Cinco equivocados y el sexto, aunque sea el correcto.
    await _pedir(servicio, slug)
    correcto = servicio.state.cliente_email.ultimo_codigo()
    for n in range(1, 6):
        assert (await reautenticar(_equivocado(correcto), ip=f"192.0.2.{n}")).status_code == 401
        assert (
            await db_superuser.fetchval("select intentos from public.codigos_web order by created_at desc limit 1") == n
        )
    assert (await reautenticar(correcto, ip="192.0.2.9")).status_code == 401

    # El código de otra persona, con su email: la sesión no es suya y no se gasta nada de ella.
    otro = "otra.persona@ejemplo.test"
    await _pedir(servicio, slug, email=otro, ip="203.0.113.99")
    ajeno = servicio.state.cliente_email.ultimo_codigo()
    assert (await reautenticar(ajeno, email=otro)).status_code == 401
    assert (await reautenticar(ajeno)).status_code == 401
    ultimo = await db_superuser.fetchrow(
        "select intentos, usado_at from public.codigos_web order by created_at desc limit 1"
    )
    assert ultimo["intentos"] == 0 and ultimo["usado_at"] is None  # no se gastó ningún intento del código ajeno
    assert (await cliente.get(f"/negocios/{slug}/mis-datos", headers=_cookie(token, tenant))).status_code == 403


# --- El borrado -----------------------------------------------------------------------------------------------------


async def _agenda_con_turnos(db, tenant, ficha):
    """Un turno pendiente futuro, uno confirmado futuro y uno confirmado de otra persona."""
    servicio_id, profesional = await _catalogo(db, tenant, servicio="Corte", profesional="Ana")
    otra = await db.fetchval(
        "insert into public.end_customers (tenant_id, name, phone) values ($1, 'Otra Persona', '+5491100009999') "
        "returning id",
        tenant,
    )
    turnos = {}
    for nombre, cliente, hora, estado in (
        ("pendiente", ficha, 10, "pending"),
        ("confirmado", ficha, 11, "confirmed"),
        ("ajeno", otra, 12, "pending"),
    ):
        inicio = datetime(2031, 2, 4, hora, 0, tzinfo=UTC)
        fin = inicio + timedelta(minutes=30)
        turnos[nombre] = await db.fetchval(
            "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status, "
            "pending_expires_at) values ($1, $2, $3, $4, tstzrange($5, $6), $7::text, "
            "case when $7::text = 'pending' then now() + interval '1 hour' end) returning id",
            tenant,
            cliente,
            servicio_id,
            profesional,
            inicio,
            fin,
            estado,
        )
    return turnos, otra


async def test_borrar_anonimiza_la_ficha_trata_los_turnos_futuros_como_la_anonimizacion_y_deja_la_sesion_en_401(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    try:
        # Dos pedidos antes de que exista la ficha: al verificar el email quedan ligados a ella.
        await _pedir(servicio, slug)
        token = await _abrir_sesion(servicio, slug, tenant)
        ficha = await _ficha(db_superuser, tenant)
        assert await db_superuser.fetchval("select count(*) from public.codigos_web where end_customer_id is null") == 0
        await db_superuser.execute(
            "update public.end_customers set name = 'Ana Pérez', phone = '+5491155550123', politica_version = 'v1', "
            "politica_aceptada_at = now() where id = $1",
            ficha,
        )
        turnos, otra = await _agenda_con_turnos(db_superuser, tenant, ficha)
        await db_superuser.execute(
            "update public.bookings set google_calendar_event_id = 'evento-de-google' where id = $1",
            turnos["confirmado"],
        )
        cliente = http(servicio)
        ruta = f"/negocios/{slug}/mis-datos"

        r = await cliente.delete(ruta, headers=_con_origen(token, tenant))
        assert r.status_code == 204 and r.content == b"" and _borrada(r, tenant)

        # El turno confirmado tiene un evento en Google con su nombre: queda la sincronización para que el enviador lo
        # reescriba anonimizado, en la misma transacción del borrado.
        sincronizaciones = await db_superuser.fetch(
            "select destino, params->>'booking_id' as turno, status from public.notification_outbox "
            "where tenant_id = $1 and template = 'sincronizacion_calendar'",
            tenant,
        )
        assert [(f["destino"], f["turno"], f["status"]) for f in sincronizaciones] == [
            ("negocio", str(turnos["confirmado"]), "pending")
        ]

        fila = await db_superuser.fetchrow(
            "select name, phone, email, politica_version, politica_aceptada_at, deleted_at "
            "from public.end_customers where id = $1",
            ficha,
        )
        assert fila["name"] is None and fila["phone"] is None and fila["email"] is None
        assert fila["politica_version"] is None and fila["politica_aceptada_at"] is None
        assert fila["deleted_at"] is not None
        for tabla in ("canales_cliente", "sesiones_web", "codigos_web"):
            assert (
                await db_superuser.fetchval(f"select count(*) from public.{tabla} where end_customer_id = $1", ficha)
                == 0
            )
        assert await db_superuser.fetchval("select count(*) from public.sesiones_web") == 0
        assert await db_superuser.fetchval("select count(*) from public.codigos_web") == 0

        # Turnos futuros como en la anonimización existente: el pendiente se cancela y libera el horario, el
        # confirmado queda (el dashboard lo muestra sin cliente identificable) y el de otra persona no se toca.
        estados = {
            nombre: await db_superuser.fetchval("select status from public.bookings where id = $1", id_)
            for nombre, id_ in turnos.items()
        }
        assert estados == {"pendiente": "cancelled", "confirmado": "confirmed", "ajeno": "pending"}
        assert (
            await db_superuser.fetchval("select name from public.end_customers where id = $1", otra) == "Otra Persona"
        )

        # La constancia: una acción del cliente por web, sin ningún valor original.
        constancia = await db_superuser.fetch(
            "select actor_type, actor_id, tenant_id, metadata::text as metadata from public.audit_log "
            "where action = 'anonymize_end_customer' and entity_id = $1",
            ficha,
        )
        assert len(constancia) == 1
        assert (constancia[0]["actor_type"], constancia[0]["actor_id"], constancia[0]["tenant_id"]) == (
            "web",
            ficha,
            tenant,
        )
        assert json.loads(constancia[0]["metadata"])["bookings_cancelled"] == 1
        todo = await db_superuser.fetch("select metadata::text as m from public.audit_log where tenant_id = $1", tenant)
        texto = " ".join(f["m"] or "" for f in todo)
        for dato in (EMAIL_NORMALIZADO, "Ana", "5491155550123", token):
            assert dato not in texto

        # Después: la sesión da 401, la cookie se borra, y borrar otra vez también.
        for respuesta in (
            await cliente.get(f"/negocios/{slug}/sesion", headers=_cookie(token, tenant)),
            await cliente.get(ruta, headers=_cookie(token, tenant)),
            await cliente.delete(ruta, headers=_con_origen(token, tenant)),
        ):
            assert respuesta.status_code == 401 and respuesta.json()["detail"]["codigo"] == "sesion_invalida"
            assert _borrada(respuesta, tenant)
        assert (
            await db_superuser.fetchval(
                "select count(*) from public.audit_log where action = 'anonymize_end_customer' and entity_id = $1",
                ficha,
            )
            == 1
        )
    finally:
        for tabla in TABLAS_DE_LA_AGENDA:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = $1", tenant)


async def _turnos_confirmados(db, tenant, ficha, cantidad):
    """`cantidad` turnos confirmados futuros de la ficha, uno por hora, y sus ids."""
    servicio_id, profesional = await _catalogo(db, tenant, servicio="Corte", profesional="Ana")
    return [
        f["id"]
        for f in await db.fetch(
            "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
            "select $1, $2, $3, $4, tstzrange($5::timestamptz + n * interval '1 hour', "
            "$5::timestamptz + n * interval '1 hour' + interval '30 minutes'), 'confirmed' "
            "from generate_series(0, $6 - 1) as n returning id",
            tenant,
            ficha,
            servicio_id,
            profesional,
            datetime(2032, 1, 1, 0, 0, tzinfo=UTC),
            cantidad,
        )
    ]


@pytest.mark.parametrize("cantidad", [501, 1200])
async def test_borrar_encola_la_sincronizacion_de_todos_los_turnos_con_evento_sin_tope_y_sin_tocar_a_otro_negocio(
    servicio, escenario, db_superuser, cantidad
):
    slug, tenant, otro = escenario["slug_a"], escenario["a"], escenario["b"]
    try:
        token = await _abrir_sesion(servicio, slug, tenant)
        ficha = await _ficha(db_superuser, tenant)
        propios = await _turnos_confirmados(db_superuser, tenant, ficha, cantidad)
        ficha_ajena = await db_superuser.fetchval(
            "insert into public.end_customers (tenant_id, name, phone) values ($1, 'Otra Persona', '+5491100008888') "
            "returning id",
            otro,
        )
        ajenos = await _turnos_confirmados(db_superuser, otro, ficha_ajena, 3)

        r = await http(servicio).delete(f"/negocios/{slug}/mis-datos", headers=_con_origen(token, tenant))
        assert r.status_code == 204

        encolados = [
            f["turno"]
            for f in await db_superuser.fetch(
                "select params->>'booking_id' as turno from public.notification_outbox "
                "where template = 'sincronizacion_calendar' and tenant_id = any($1::uuid[])",
                [tenant, otro],
            )
        ]
        assert len(encolados) == cantidad and set(encolados) == {str(i) for i in propios}
        assert not set(encolados) & {str(i) for i in ajenos}
    finally:
        for t in (tenant, otro):
            # Las sincronizaciones pendientes no se dejan: otras pruebas reclaman las filas más viejas del outbox.
            await _borrar(db_superuser, "delete from public.notification_outbox where tenant_id = $1", t)
            for tabla in TABLAS_DE_LA_AGENDA:
                await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = $1", t)


async def test_la_misma_persona_puede_volver_a_entrar_despues_de_borrar_y_empieza_de_cero(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    token = await _abrir_sesion(servicio, slug, tenant)
    anterior = await _ficha(db_superuser, tenant)
    assert (
        await http(servicio).delete(f"/negocios/{slug}/mis-datos", headers=_con_origen(token, tenant))
    ).status_code == 204
    nuevo = await _abrir_sesion(servicio, slug, tenant)
    ficha = await _ficha(db_superuser, tenant)
    assert ficha is not None and ficha != anterior
    r = await http(servicio).get(f"/negocios/{slug}/mis-datos", headers=_cookie(nuevo, tenant))
    assert r.status_code == 200 and r.json()["nombre"] is None and r.json()["politica"] is None


# --- Aislamiento entre negocios y entre personas -------------------------------------------------------------------


async def test_borrar_en_un_negocio_no_toca_a_la_misma_persona_en_otro_ni_a_otras_personas(
    servicio, escenario, db_superuser
):
    a, b = escenario["a"], escenario["b"]
    token_a = await _abrir_sesion(servicio, escenario["slug_a"], a)
    token_b = await _abrir_sesion(servicio, escenario["slug_b"], b)
    otra = await _abrir_sesion(servicio, escenario["slug_a"], a, email="otra.persona@ejemplo.test")
    await db_superuser.execute("update public.end_customers set name = 'Ana de B' where tenant_id = $1", b)
    cliente = http(servicio)

    # El token de un negocio no sirve en el otro (la cookie lleva el negocio en el nombre y el token se busca con él).
    cruzada = await cliente.get(
        f"/negocios/{escenario['slug_b']}/mis-datos",
        headers={"Cookie": f"{cookie_sesion.nombre(b)}={token_a}"},
    )
    assert cruzada.status_code == 401
    cruzada = await cliente.delete(
        f"/negocios/{escenario['slug_b']}/mis-datos",
        headers={"Cookie": f"{cookie_sesion.nombre(b)}={token_a}", "Origin": ORIGEN},
    )
    assert cruzada.status_code == 401
    assert await db_superuser.fetchval(
        "select email from public.end_customers where tenant_id = $1 and name = 'Ana de B'", b
    )

    assert (
        await cliente.delete(f"/negocios/{escenario['slug_a']}/mis-datos", headers=_con_origen(token_a, a))
    ).status_code == 204

    # B y la otra persona de A siguen enteras.
    assert await db_superuser.fetchval("select count(*) from public.sesiones_web where tenant_id = $1", b) == 1
    assert await db_superuser.fetchval("select count(*) from public.canales_cliente where tenant_id = $1", b) == 1
    assert await db_superuser.fetchval("select count(*) from public.codigos_web where tenant_id = $1", b) == 1
    en_b = await cliente.get(f"/negocios/{escenario['slug_b']}/mis-datos", headers=_cookie(token_b, b))
    assert en_b.status_code == 200 and en_b.json()["nombre"] == "Ana de B" and en_b.json()["email"] == EMAIL_NORMALIZADO
    en_a = await cliente.get(f"/negocios/{escenario['slug_a']}/mis-datos", headers=_cookie(otra, a))
    assert en_a.status_code == 200 and en_a.json()["email"] == "otra.persona@ejemplo.test"
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where action = 'anonymize_end_customer' and tenant_id = $1", b
        )
        == 0
    )


async def test_cada_persona_ve_solo_su_ficha_aunque_haya_otras_en_el_mismo_negocio(servicio, escenario, db_superuser):
    uno = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    dos = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"], email="dos@ejemplo.test")
    await db_superuser.execute("update public.end_customers set name = 'Dos' where email = 'dos@ejemplo.test'")
    cliente = http(servicio)
    ruta = f"/negocios/{escenario['slug_a']}/mis-datos"
    r1 = await cliente.get(ruta, headers=_cookie(uno, escenario["a"]))
    r2 = await cliente.get(ruta, headers=_cookie(dos, escenario["a"]))
    assert r1.json()["email"] == EMAIL_NORMALIZADO and r1.json()["nombre"] is None
    assert r2.json()["email"] == "dos@ejemplo.test" and r2.json()["nombre"] == "Dos"
    assert "dos@ejemplo.test" not in r1.text and EMAIL_NORMALIZADO not in r2.text


# --- Ficha con email y Telegram verificados: el borrado necesita la clave que pseudonimiza el chat -----------

NOMBRE_CLAVE_CANAL = "channel_user_hmac_key"


@asynccontextmanager
async def _clave_de_canales(db, *, presente: bool):
    """Deja la clave de Vault que usa la anonimización presente o ausente mientras dura el bloque, y la restaura."""
    original = await db.fetchval(
        "select decrypted_secret from vault.decrypted_secrets where name = $1 order by created_at desc limit 1",
        NOMBRE_CLAVE_CANAL,
    )
    await db.execute("delete from vault.secrets where name = $1", NOMBRE_CLAVE_CANAL)
    if presente:
        await db.fetchval("select vault.create_secret($1, $2)", original or secrets.token_hex(16), NOMBRE_CLAVE_CANAL)
    try:
        yield
    finally:
        await db.execute("delete from vault.secrets where name = $1", NOMBRE_CLAVE_CANAL)
        if original:
            await db.fetchval("select vault.create_secret($1, $2)", original, NOMBRE_CLAVE_CANAL)


async def _ficha_con_telegram(db, tenant):
    ficha = await db.fetchval(
        "insert into public.end_customers (tenant_id, email) values ($1, $2) returning id",
        tenant,
        EMAIL_NORMALIZADO,
    )
    await db.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', $3, now())",
        tenant,
        ficha,
        "tg-" + secrets.token_hex(4),
    )
    return ficha


async def test_borrar_una_ficha_con_email_y_telegram_verificados_borra_todo_y_deja_la_sesion_en_401(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    ficha = await _ficha_con_telegram(db_superuser, tenant)
    async with _clave_de_canales(db_superuser, presente=True):
        token = await _abrir_sesion(servicio, slug, tenant)
        cliente = http(servicio)
        ruta = f"/negocios/{slug}/mis-datos"
        ver = await cliente.get(ruta, headers=_cookie(token, tenant))
        assert sorted(c["canal"] for c in ver.json()["canales"]) == ["email", "telegram"]
        r = await cliente.delete(ruta, headers=_con_origen(token, tenant))
        assert r.status_code == 204 and _borrada(r, tenant)
    fila = await db_superuser.fetchrow(
        "select email, channel_user_hash, deleted_at from public.end_customers where id = $1", ficha
    )
    assert fila["email"] is None and fila["deleted_at"] is not None
    assert fila["channel_user_hash"] is not None  # el pseudónimo que permite el recontacto, sin el identificador
    for tabla in ("canales_cliente", "sesiones_web", "codigos_web"):
        assert await db_superuser.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", tenant) == 0
    assert (await cliente.get(ruta, headers=_cookie(token, tenant))).status_code == 401


async def test_sin_la_clave_de_vault_el_borrado_es_503_y_no_deja_la_ficha_a_medias(servicio, escenario, db_superuser):
    slug, tenant = escenario["slug_a"], escenario["a"]
    ficha = await _ficha_con_telegram(db_superuser, tenant)
    token = await _abrir_sesion(servicio, slug, tenant)
    cliente = http(servicio)
    ruta = f"/negocios/{slug}/mis-datos"
    async with _clave_de_canales(db_superuser, presente=False):
        r = await cliente.delete(ruta, headers=_con_origen(token, tenant))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "borrado_no_disponible"
    assert EMAIL_NORMALIZADO not in r.text and "set-cookie" not in r.headers
    fila = await db_superuser.fetchrow("select email, deleted_at from public.end_customers where id = $1", ficha)
    assert fila["email"] == EMAIL_NORMALIZADO and fila["deleted_at"] is None
    assert await db_superuser.fetchval("select count(*) from public.canales_cliente where tenant_id = $1", tenant) == 2
    assert await db_superuser.fetchval("select count(*) from public.sesiones_web where revocada_at is null") == 1
    assert (
        await db_superuser.fetchval("select count(*) from public.audit_log where action = 'anonymize_end_customer'")
        == 0
    )
    # La conexión sigue sana y la sesión vale: con la clave puesta de nuevo, el borrado funciona.
    async with _clave_de_canales(db_superuser, presente=True):
        assert (await cliente.delete(ruta, headers=_con_origen(token, tenant))).status_code == 204


class _PoolDeVariasConexiones:
    """Un pool real con conexiones distintas: cada pedido toma la suya y los pedidos corren de verdad a la vez."""

    def __init__(self, conexiones):
        self._libres: asyncio.Queue = asyncio.Queue()
        for conn in conexiones:
            self._libres.put_nowait(conn)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


@pytest.mark.parametrize("pedidos", [2, 6])
async def test_borrados_simultaneos_con_la_misma_sesion_uno_completa_y_el_resto_es_401_con_una_sola_auditoria(
    servicio, escenario, db_superuser, conectar_como, pedidos, caplog
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    try:
        token = await _abrir_sesion(servicio, slug, tenant)
        ficha = await _ficha(db_superuser, tenant)
        await _turnos_confirmados(db_superuser, tenant, ficha, 40)
        ruta = f"/negocios/{slug}/mis-datos"
        # Una conexión por pedido: con una sola, el servicio atendería los pedidos de a uno y no habría carrera.
        pool = _PoolDeVariasConexiones([await conectar_como("web_reservas") for _ in range(pedidos)])
        concurrente = crear_app(
            config_prueba(),
            pool=pool,
            configurar_observabilidad=False,
            turnstile=TurnstileFalso([]),
            cliente_email=EmailFalso([]),
        )
        respuestas = await asyncio.gather(
            *(http(concurrente).delete(ruta, headers=_con_origen(token, tenant)) for _ in range(pedidos))
        )
        estados = sorted(r.status_code for r in respuestas)
        detalle = [(getattr(r, "error_tipo", None), getattr(r, "sqlstate", None)) for r in caplog.records]
        assert estados == [204] + [401] * (pedidos - 1), detalle
        for r in respuestas:
            assert _borrada(r, tenant)
            if r.status_code == 401:
                assert r.json()["detail"]["codigo"] == "sesion_invalida"
        assert (
            await db_superuser.fetchval(
                "select count(*) from public.audit_log where action = 'anonymize_end_customer' and entity_id = $1",
                ficha,
            )
            == 1
        )
        assert await db_superuser.fetchval("select count(*) from public.sesiones_web where tenant_id = $1", tenant) == 0
        # Los turnos se encolaron una sola vez: el borrado repetido no duplica nada.
        assert (
            await db_superuser.fetchval(
                "select count(*) from public.notification_outbox "
                "where tenant_id = $1 and template = 'sincronizacion_calendar'",
                tenant,
            )
            == 40
        )
    finally:
        await _borrar(db_superuser, "delete from public.notification_outbox where tenant_id = $1", tenant)
        for tabla in TABLAS_DE_LA_AGENDA:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = $1", tenant)


async def test_borrados_simultaneos_de_dos_personas_del_mismo_negocio_encolan_cada_turno_una_vez_y_sin_500(
    servicio, escenario, db_superuser, conectar_como
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    otro_email = "otra.persona@ejemplo.test"
    try:
        token_uno = await _abrir_sesion(servicio, slug, tenant)
        token_dos = await _abrir_sesion(servicio, slug, tenant, email=otro_email)
        ficha_uno = await _ficha(db_superuser, tenant)
        ficha_dos = await _ficha(db_superuser, tenant, otro_email)
        assert ficha_uno != ficha_dos
        # Más de un lote cada una (500 por lote): las lecturas de los dos borrados se intercalan.
        turnos_uno = await _turnos_confirmados(db_superuser, tenant, ficha_uno, 1100)
        turnos_dos = await _turnos_confirmados(db_superuser, tenant, ficha_dos, 700)
        ruta = f"/negocios/{slug}/mis-datos"
        pool = _PoolDeVariasConexiones([await conectar_como("web_reservas") for _ in range(2)])
        concurrente = crear_app(
            config_prueba(),
            pool=pool,
            configurar_observabilidad=False,
            turnstile=TurnstileFalso([]),
            cliente_email=EmailFalso([]),
        )
        respuestas = await asyncio.gather(
            http(concurrente).delete(ruta, headers=_con_origen(token_uno, tenant)),
            http(concurrente).delete(ruta, headers=_con_origen(token_dos, tenant)),
        )
        assert [r.status_code for r in respuestas] == [204, 204]

        encolados = [
            f["turno"]
            for f in await db_superuser.fetch(
                "select params->>'booking_id' as turno from public.notification_outbox "
                "where tenant_id = $1 and template = 'sincronizacion_calendar'",
                tenant,
            )
        ]
        # Ningún turno queda sin sincronizar y ninguno se procesa dos veces.
        assert len(encolados) == len(turnos_uno) + len(turnos_dos)
        assert set(encolados) == {str(i) for i in [*turnos_uno, *turnos_dos]}
        for ficha in (ficha_uno, ficha_dos):
            assert (
                await db_superuser.fetchval(
                    "select count(*) from public.audit_log where action = 'anonymize_end_customer' and entity_id = $1",
                    ficha,
                )
                == 1
            )
        assert await db_superuser.fetchval("select count(*) from public.sesiones_web where tenant_id = $1", tenant) == 0
    finally:
        await _borrar(db_superuser, "delete from public.notification_outbox where tenant_id = $1", tenant)
        for tabla in TABLAS_DE_LA_AGENDA:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = $1", tenant)


async def test_borrar_con_una_sesion_inexistente_es_401_y_repetir_el_borrado_sigue_siendo_401(
    servicio, escenario, db_superuser
):
    slug, tenant = escenario["slug_a"], escenario["a"]
    token = await _abrir_sesion(servicio, slug, tenant)
    cliente = http(servicio)
    ruta = f"/negocios/{slug}/mis-datos"
    assert (await cliente.delete(ruta, headers=_con_origen(token, tenant))).status_code == 204
    for _ in range(2):
        r = await cliente.delete(ruta, headers=_con_origen(token, tenant))
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida" and _borrada(r, tenant)
    desconocido = secrets.token_urlsafe(32)
    r = await cliente.delete(ruta, headers=_con_origen(desconocido, tenant))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert (
        await db_superuser.fetchval("select count(*) from public.audit_log where action = 'anonymize_end_customer'")
        == 1
    )
