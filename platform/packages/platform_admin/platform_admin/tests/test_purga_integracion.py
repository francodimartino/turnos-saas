"""Cascada de purga contra Postgres real, conectada como el rol `purge_job` (sin grants sobre tablas).

La Auth Admin API y Google Calendar son falsos: la API de Auth borra de `auth.users` con el superusuario de test
(lo mismo que haría la real, y la FK `on delete set null` deja `tenant_users.auth_user_id` en null) y el calendario
registra los pares que recibe. Todo lo demás es la base real: `list_tenants_due_for_purge`, `calendar_scrub_targets`,
`purge_tenant_data`, `mark_tenant_purged`, `prune_inbound_messages` y `write_audit_log`.
"""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from platform_calendar import EventoNoLimpiado, TextoNeutro

from platform_admin import ErrorEliminacionCuenta, purgar_tenants_vencidos

TEXTO_NEUTRO = TextoNeutro("Evento anonimizado", "Sin datos del cliente.")

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"


class PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class AuthFalso:
    def __init__(self, db_superuser):
        self._db = db_superuser
        self.falla = False
        self.pedidos: list[uuid.UUID] = []

    async def eliminar_usuario(self, auth_user_id):
        self.pedidos.append(auth_user_id)
        if self.falla:
            raise ErrorEliminacionCuenta("Auth Admin API respondió 500")
        borrado = await self._db.fetchval("delete from auth.users where id = $1 returning id", auth_user_id)
        return borrado is not None


class CalendarioFalso:
    def __init__(self):
        self.pares: list = []

    def para(self, conn):
        return self

    async def anonimizar_eventos(self, pares, texto):
        self.pares.append(list(pares))
        return [EventoNoLimpiado(i, e, "token_vencido") for i, e in pares]


class LogosFalso:
    """`borrar_logo` falso: registra qué tenant y qué ruta se pidieron; `falla` simula Storage caído."""

    def __init__(self):
        self.pedidos: list[tuple[uuid.UUID, str]] = []
        self.falla = False

    async def __call__(self, tenant_id, ruta):
        self.pedidos.append((tenant_id, ruta))
        if self.falla:
            raise RuntimeError("Storage caído")


class ReportadorFalso:
    def __init__(self):
        self.excepciones: list[tuple] = []
        self.mensajes: list[tuple] = []

    def capturar_excepcion(self, exc, **contexto):
        self.excepciones.append((exc, contexto))

    def capturar_mensaje(self, mensaje, **contexto):
        self.mensajes.append((mensaje, contexto))

    def de(self, tenant_id):
        return [m for m in self.mensajes if m[1].get("tenant_id") == str(tenant_id)]


@pytest.fixture
async def clave_hmac(db_superuser):
    """Siembra la clave HMAC de Vault si no estaba (anonymize_end_customer la necesita; el setup real la pone)."""
    existente = await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_HMAC)
    creada = None
    if existente is None:
        creada = await db_superuser.fetchval(
            "select vault.create_secret($1, $2)", "clave-de-prueba-integracion", CLAVE_HMAC
        )
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


@pytest.fixture
async def escenario(db_superuser, clave_hmac):
    """V: inactive y vencido (100 días), con owner con cuenta y un evento de calendar. A: activo con cuenta.
    R: inactive pero con el período sin vencer."""
    sufijo = uuid.uuid4().hex[:8]
    v, a, r = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    cuentas = {"v": uuid.uuid4(), "a": uuid.uuid4(), "r": uuid.uuid4()}
    hace_100_dias = datetime.now(timezone.utc) - timedelta(days=100)  # noqa: UP017
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'A', $2)", a, f"it-pg-a-{sufijo}"
    )
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug, status, deactivated_at) values ($1, 'V', $2, 'inactive', $3)",
        v,
        f"it-pg-v-{sufijo}",
        hace_100_dias,
    )
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug, status, deactivated_at) values ($1, 'R', $2, 'inactive', now())",
        r,
        f"it-pg-r-{sufijo}",
    )
    for clave, tenant in (("v", v), ("a", a), ("r", r)):
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", cuentas[clave], f"{clave}.{sufijo}@example.test"
        )
        await db_superuser.execute(
            "insert into public.tenant_users (tenant_id, is_owner, auth_user_id) values ($1, true, $2)",
            tenant,
            cuentas[clave],
        )
    prof, serv, cliente, reserva = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Profesional')", prof, v
    )
    integracion = await db_superuser.fetchval(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id) "
        "values ($1, 'google_calendar', $2) returning id",
        v,
        prof,
    )
    await db_superuser.execute(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'Corte', 30, 10)",
        serv,
        v,
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id, phone, name) values ($1, $2, '+5491100000000', 'Nombre')",
        cliente,
        v,
    )
    await db_superuser.execute(
        "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
        "values ($1, $2, 'telegram', $3, now())",
        v,
        cliente,
        f"tg-{sufijo}",
    )
    inicio = datetime.now(timezone.utc) + timedelta(days=30)  # noqa: UP017
    await db_superuser.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
        "status, google_calendar_event_id) values ($1, $2, $3, $4, $5, tstzrange($6, $7), 'confirmed', $8)",
        reserva,
        v,
        cliente,
        serv,
        prof,
        inicio,
        inicio + timedelta(minutes=30),
        f"evt-{sufijo}",
    )
    await db_superuser.execute(
        "insert into public.inbound_messages (tenant_id, channel, external_message_id, received_at) "
        "values ($1, 'telegram', $2, now() - interval '9 days'), ($1, 'telegram', $3, now())",
        a,
        f"it-viejo-{sufijo}",
        f"it-nuevo-{sufijo}",
    )
    tenants = [v, a, r]
    try:
        yield {
            "v": v,
            "a": a,
            "r": r,
            "cuentas": cuentas,
            "integracion": integracion,
            "evento": f"evt-{sufijo}",
            "sufijo": sufijo,
        }
    finally:
        async with db_superuser.transaction():
            # Limpieza sin triggers (audit_log solo-agregar, último owner): solo vale dentro de esta transacción
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            for tabla in (
                "bookings",
                "tenant_users",
                "tenant_integrations",
                "professionals",
                "services",
                "canales_cliente",
                "end_customers",
                "bot_sessions",
                "inbound_messages",
            ):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", list(cuentas.values()))


@pytest.fixture
async def entorno(conectar_como, db_superuser):
    conn = await conectar_como("purge_job")
    return PoolDeUnaConexion(conn), AuthFalso(db_superuser), CalendarioFalso(), ReportadorFalso(), conn


async def _correr(entorno, log=None, logos=None):
    pool, auth, calendario, reportador, _ = entorno
    return await purgar_tenants_vencidos(
        pool,
        auth,
        calendario.para,
        texto_neutro=TEXTO_NEUTRO,
        borrar_logo=logos or LogosFalso(),
        reportador=reportador,
        log_paso=log,
    )


async def test_cascada_completa_como_purge_job(entorno, db_superuser, escenario):
    pool, auth, calendario, reportador, conn = entorno
    logs: list[tuple] = []
    assert await conn.fetchval("select session_user") == "purge_job"

    resultado = await _correr(entorno, lambda evento, **campos: logs.append((evento, campos)))

    v, a, r = escenario["v"], escenario["a"], escenario["r"]
    por_tenant = {t.tenant_id: t for t in resultado.tenants}
    assert por_tenant[v].estado == "purged", reportador.excepciones
    assert a not in por_tenant and r not in por_tenant  # activo y sin vencer: ni se listan

    fila = await db_superuser.fetchrow("select status, slug from public.tenants where id = $1", v)
    assert fila["status"] == "purged" and "-purged-" in fila["slug"]
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", a) == "active"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", r) == "inactive"
    # solo se borró la cuenta del tenant purgado
    existentes = await db_superuser.fetchval(
        "select count(*) from auth.users where id = any($1::uuid[])", list(escenario["cuentas"].values())
    )
    assert existentes == 2
    assert auth.pedidos.count(escenario["cuentas"]["v"]) == 1
    assert escenario["cuentas"]["a"] not in auth.pedidos and escenario["cuentas"]["r"] not in auth.pedidos
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.tenant_users where tenant_id = $1 and auth_user_id is not null", v
        )
        == 0
    )

    # paso 0: el evento se pidió limpiar ANTES de borrar credenciales y el fallo quedó en audit como system
    assert calendario.pares == [[(escenario["integracion"], escenario["evento"])]]
    fallos = await db_superuser.fetch(
        "select actor_type, metadata from public.audit_log where tenant_id = $1 and action = 'calendar_scrub_failed'",
        v,
    )
    assert [f["actor_type"] for f in fallos] == ["system"] and escenario["evento"] in fallos[0]["metadata"]

    # cada paso deja audit tenant_purge_step (los de la base y los de la cascada) y un log estructurado
    pasos = {
        f["paso"]
        for f in await db_superuser.fetch(
            "select metadata ->> 'step' as paso from public.audit_log "
            "where tenant_id = $1 and action = 'tenant_purge_step'",
            v,
        )
    }
    assert pasos >= {
        "begin_tenant_purge",
        "calendar_scrub",
        "anonymize_end_customers",
        "delete_auth_accounts",
        "delete_logo",
        "mark_tenant_purged",
    }
    assert {c["step"] for e, c in logs if e == "tenant_purge_step" and c["tenant_id"] == str(v)} == {
        "begin_tenant_purge",
        "calendar_scrub",
        "purge_tenant_data",
        "delete_auth_accounts",
        "delete_logo",
        "mark_tenant_purged",
    }

    # la misma corrida poda inbound_messages viejos; el reciente queda
    assert resultado.mensajes_podados >= 1
    restantes = {
        f["external_message_id"]
        for f in await db_superuser.fetch(
            "select external_message_id from public.inbound_messages where tenant_id = $1", a
        )
    }
    assert restantes == {f"it-nuevo-{escenario['sufijo']}"}
    assert reportador.de(v) == []


async def test_interrumpida_en_la_eliminacion_de_cuentas_la_corrida_siguiente_llega_a_purged(
    entorno, db_superuser, escenario
):
    _, auth, _, reportador, _ = entorno
    v = escenario["v"]
    auth.falla = True

    primera = await _correr(entorno)
    assert {t.tenant_id: t for t in primera.tenants}[v].paso_fallido == "delete_auth_accounts", reportador.excepciones
    # la purga ya empezó (purging): no se puede reactivar y el próximo reintento la retoma
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", v) == "purging"
    assert [c["paso"] for e, c in reportador.excepciones if c.get("tenant_id") == str(v)] == ["delete_auth_accounts"]
    # 10 días de atraso (> 3) sin purgar: se reporta como mensaje además de la excepción
    assert len(reportador.de(v)) == 1 and reportador.de(v)[0][1]["dias_vencido"] == 10

    auth.falla = False
    segunda = await _correr(entorno)
    assert {t.tenant_id: t for t in segunda.tenants}[v].estado == "purged"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", v) == "purged"
    assert len(reportador.de(v)) == 1  # la segunda corrida no reporta de nuevo


async def _poner_logo(db_superuser, tenant):
    ruta = f"{tenant}/logo-{uuid.uuid4().hex}.png"
    await db_superuser.execute(
        "update public.tenants set settings = jsonb_build_object('logo_ruta', $2::text) where id = $1", tenant, ruta
    )
    return ruta


async def test_el_logo_del_tenant_purgado_se_borra_antes_de_marcar_purged_y_el_de_otro_no_se_toca(
    entorno, db_superuser, escenario
):
    v, a = escenario["v"], escenario["a"]
    ruta_v = await _poner_logo(db_superuser, v)
    await _poner_logo(db_superuser, a)
    logos = LogosFalso()

    resultado = await _correr(entorno, logos=logos)

    assert {t.tenant_id: t for t in resultado.tenants}[v].estado == "purged", entorno[3].excepciones
    assert logos.pedidos == [(v, ruta_v)]  # solo el del tenant purgado
    paso = await db_superuser.fetchrow(
        "select metadata from public.audit_log where tenant_id = $1 and action = 'tenant_purge_step' "
        "and metadata ->> 'step' = 'delete_logo'",
        v,
    )
    assert paso is not None and ruta_v not in str(paso["metadata"])


async def test_si_storage_falla_el_tenant_no_pasa_a_purged_y_la_corrida_siguiente_vuelve_a_recibir_la_ruta(
    entorno, db_superuser, escenario
):
    v = escenario["v"]
    ruta = await _poner_logo(db_superuser, v)
    logos = LogosFalso()
    logos.falla = True

    primera = await _correr(entorno, logos=logos)
    assert {t.tenant_id: t for t in primera.tenants}[v].paso_fallido == "delete_logo"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", v) == "purging"
    assert await db_superuser.fetchval("select settings ->> 'logo_ruta' from public.tenants where id = $1", v) == ruta

    logos.falla = False
    segunda = await _correr(entorno, logos=logos)
    assert {t.tenant_id: t for t in segunda.tenants}[v].estado == "purged"
    assert logos.pedidos == [(v, ruta), (v, ruta)]  # las cuentas ya no estaban: la ruta vino en la fila sin cuenta


async def test_ejecutar_la_cascada_a_mano_sobre_un_activo_falla_y_no_borra_nada(entorno, db_superuser, escenario):
    from platform_admin import PasoPurgaFallido, purgar_tenant

    pool, auth, calendario, _, _ = entorno
    with pytest.raises(PasoPurgaFallido) as exc:
        await purgar_tenant(
            pool, escenario["a"], auth, calendario.para, texto_neutro=TEXTO_NEUTRO, borrar_logo=LogosFalso()
        )
    assert exc.value.paso == "begin_tenant_purge"
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", escenario["a"]) == "active"
    assert auth.pedidos == []


async def test_la_purga_de_un_tenant_cuyo_owner_es_platform_admin_no_borra_su_cuenta(entorno, db_superuser, escenario):
    pool, auth, _, reportador, _ = entorno
    v, admin = escenario["v"], escenario["cuentas"]["v"]
    await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", admin)
    try:
        resultado = await _correr(entorno)

        por_tenant = {t.tenant_id: t for t in resultado.tenants}
        assert por_tenant[v].estado == "purged", reportador.excepciones
        assert await db_superuser.fetchval("select status from public.tenants where id = $1", v) == "purged"
        assert admin not in auth.pedidos  # nunca se pidió borrar la cuenta del admin
        assert await db_superuser.fetchval("select count(*) from auth.users where id = $1", admin) == 1
        sigue_admin = await db_superuser.fetchval(
            "select count(*) from public.platform_admins where auth_user_id = $1", admin
        )
        assert sigue_admin == 1
        # los datos sí se borraron y el tenant quedó sin cuentas vinculadas
        assert (
            await db_superuser.fetchval(
                "select count(*) from public.tenant_users where tenant_id = $1 and auth_user_id is not null", v
            )
            == 0
        )
        assert await db_superuser.fetchval("select count(*) from public.bot_sessions where tenant_id = $1", v) == 0
        omitidos = await db_superuser.fetchval(
            "select (metadata ->> 'omitidos')::int from public.audit_log "
            "where tenant_id = $1 and action = 'tenant_purge_step' and metadata ->> 'step' = 'delete_auth_accounts'",
            v,
        )
        assert omitidos == 1
    finally:
        # DELETE de limpieza sin triggers: la invariante del último platform admin lo frenaría
        await db_superuser.execute("set session_replication_role = replica")
        try:
            await db_superuser.execute("delete from public.platform_admins where auth_user_id = $1", admin)
        finally:
            await db_superuser.execute("set session_replication_role = origin")


async def _sumar_staff(db_superuser, tenant, cuenta, nombre):
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, is_owner, auth_user_id, display_name) values ($1, false, $2, $3)",
        tenant,
        cuenta,
        nombre,
    )


async def _nueva_cuenta(db_superuser, escenario, clave):
    # Queda en `escenario["cuentas"]`, que la limpieza del escenario borra.
    cuenta = escenario["cuentas"][clave] = uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", cuenta, f"{clave}.{escenario['sufijo']}@example.test"
    )
    return cuenta


async def _cuenta_existe(db_superuser, cuenta):
    return await db_superuser.fetchval("select count(*) from auth.users where id = $1", cuenta) == 1


async def _pasos_de_cuentas(db_superuser, tenant):
    return await db_superuser.fetchrow(
        "select (metadata ->> 'count')::int as count, (metadata ->> 'omitidos')::int as omitidos, "
        "(metadata ->> 'omitidos_al_borrar')::int as al_borrar from public.audit_log "
        "where tenant_id = $1 and action = 'tenant_purge_step' and metadata ->> 'step' = 'delete_auth_accounts'",
        tenant,
    )


async def test_purgar_un_negocio_borra_la_cuenta_exclusiva_y_conserva_la_compartida_con_el_otro_intacto(
    entorno, db_superuser, escenario
):
    _, auth, _, reportador, _ = entorno
    v, a, exclusiva = escenario["v"], escenario["a"], escenario["cuentas"]["v"]
    compartida = await _nueva_cuenta(db_superuser, escenario, "compartida")
    await _sumar_staff(db_superuser, v, compartida, "Nombre en V")
    await _sumar_staff(db_superuser, a, compartida, "Nombre en A")
    consulta_b = "select * from public.tenant_users where tenant_id = $1 order by id"
    filas_b = await db_superuser.fetch(consulta_b, a)

    resultado = await _correr(entorno)

    assert {t.tenant_id: t for t in resultado.tenants}[v].estado == "purged", reportador.excepciones
    assert auth.pedidos == [exclusiva]
    assert not await _cuenta_existe(db_superuser, exclusiva)
    assert await _cuenta_existe(db_superuser, compartida)
    # el otro negocio queda como estaba y su auditoría no recibe nada de la purga ajena
    assert await db_superuser.fetch(consulta_b, a) == filas_b
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", a) == "active"
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and action = 'tenant_purge_step'", a
        )
        == 0
    )
    assert tuple(await _pasos_de_cuentas(db_superuser, v)) == (1, 1, 0)


async def test_una_invitacion_que_llega_mientras_se_borran_cuentas_salva_la_cuenta(entorno, db_superuser, escenario):
    _, auth, _, reportador, _ = entorno
    v, a = escenario["v"], escenario["a"]
    otra = await _nueva_cuenta(db_superuser, escenario, "tardia")
    await _sumar_staff(db_superuser, v, otra, "Nombre en V")
    del_negocio = {escenario["cuentas"]["v"], otra}
    borrar = auth.eliminar_usuario
    invitadas: list[uuid.UUID] = []

    async def invitar_a_la_pendiente_y_borrar(cuenta):
        if not invitadas:  # la otra cuenta del negocio todavía no se borró: la suman a A en este momento
            (pendiente,) = del_negocio - {cuenta}
            await _sumar_staff(db_superuser, a, pendiente, "Nombre en A")
            invitadas.append(pendiente)
        return await borrar(cuenta)

    auth.eliminar_usuario = invitar_a_la_pendiente_y_borrar

    resultado = await _correr(entorno)

    assert {t.tenant_id: t for t in resultado.tenants}[v].estado == "purged", reportador.excepciones
    (salvada,) = invitadas
    assert auth.pedidos == list(del_negocio - {salvada})
    assert await _cuenta_existe(db_superuser, salvada)
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.tenant_users where tenant_id = $1 and auth_user_id = $2", a, salvada
        )
        == 1
    )
    assert tuple(await _pasos_de_cuentas(db_superuser, v)) == (1, 1, 1)
