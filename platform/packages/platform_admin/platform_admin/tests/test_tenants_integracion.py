"""platform_admin contra Postgres real, conectado como el rol `platform_admin` (grants, policies, trigger y audit)."""

import json
import uuid
from contextlib import asynccontextmanager

import pytest

from platform_admin import (
    DatosTenantInvalidos,
    ErrorInvitacion,
    InvitacionNoPendiente,
    PurgaEnCurso,
    SlugEnUso,
    TenantNoEncontrado,
    TransicionInvalida,
    create_tenant,
    dar_de_baja,
    levantar_suspension,
    listar_tenants,
    obtener_tenant,
    reactivar,
    reenviar_invitacion,
    resetear_totp_owner,
    suspender,
)

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

ACTOR = uuid.uuid4()
NOMBRE = "Lucía Gómez"


def _email():
    return f"duenia-{uuid.uuid4().hex[:10]}@prueba.invalid"


class PoolDeUnaConexion:
    """Adapta una conexión de `conectar_como` a la interfaz de pool que usa `platform_tenancy`."""

    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class AuthFalso:
    """Auth Admin API falsa: 'crea' el usuario en auth.users (como lo haría el invite real) o falla.

    Con un email que ya tiene cuenta hace lo mismo que la real: si no confirmó la reutiliza y manda la invitación
    (`reenviadas`); si ya confirmó no manda nada y lo dice.
    """

    def __init__(self, db_superuser, falla=False):
        self._db = db_superuser
        self.falla = falla
        self.creados: list[uuid.UUID] = []
        self.reenviadas: list[uuid.UUID] = []
        self.emails: dict[uuid.UUID, str] = {}

    async def invitar(self, email, nombre=None):
        if self.falla:
            raise ErrorInvitacion("red caída")
        previa = await self._db.fetchrow(
            "select id, email_confirmed_at from auth.users where lower(email) = lower($1)", email
        )
        if previa is not None:
            if previa["email_confirmed_at"] is not None:
                raise ErrorInvitacion("El email ya tiene una cuenta", cuenta_existente=True)
            self.reenviadas.append(previa["id"])
            return previa["id"]
        user_id = uuid.uuid4()
        # email único por invitación: auth.users tiene índice único y los tests repiten el mismo email
        unico = f"{user_id.hex[:8]}.{email}"
        await self._db.execute(
            "insert into auth.users (id, email, raw_user_meta_data) values ($1, $2, $3::jsonb)",
            user_id,
            unico,
            json.dumps({"full_name": nombre} if nombre else {}),
        )
        self.emails[user_id] = unico
        self.creados.append(user_id)
        return user_id


@pytest.fixture
async def entorno(conectar_como, db_superuser):
    """Pool como `platform_admin`; registra los tenants creados y limpia todo al terminar."""
    pool = PoolDeUnaConexion(await conectar_como("platform_admin"))
    tenants: list[uuid.UUID] = []
    auth = AuthFalso(db_superuser)
    try:
        yield pool, tenants, auth
    finally:
        async with db_superuser.transaction():
            # Limpieza sin triggers (último owner, audit_log solo-agregar): solo vale dentro de esta transacción
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", auth.creados)


def _datos():
    return {"name": "Estética de prueba", "slug": f"it-adm-{uuid.uuid4().hex[:10]}"}


async def _crear(entorno, auth=None, email=None):
    pool, tenants, auth_por_defecto = entorno
    res = await create_tenant(
        pool, auth or auth_por_defecto, _datos(), email or _email(), owner_nombre=NOMBRE, actor_id=ACTOR
    )
    tenants.append(res.tenant_id)
    return res


async def _auditoria(db_superuser, tenant_id):
    filas = await db_superuser.fetch(
        "select action, actor_type, actor_id, entity, entity_id from public.audit_log "
        "where tenant_id = $1 order by chain_seq",
        tenant_id,
    )
    return [dict(f) for f in filas]


async def test_create_tenant_ok_crea_tenant_owner_cuenta_vinculada_y_audita(entorno, db_superuser):
    res = await _crear(entorno)
    assert res.estado == "ok"

    tenant = await db_superuser.fetchrow("select * from public.tenants where id = $1", res.tenant_id)
    assert tenant["status"] == "active" and tenant["deactivated_at"] is None
    owner = await db_superuser.fetchrow("select * from public.tenant_users where id = $1", res.owner_id)
    assert owner["tenant_id"] == res.tenant_id and owner["is_owner"] is True and owner["is_active"] is True
    assert owner["auth_user_id"] == entorno[2].creados[0]
    assert owner["aceptada_at"] is not None

    auditoria = await _auditoria(db_superuser, res.tenant_id)
    assert [a["action"] for a in auditoria] == ["tenant_create", "tenant_invite_sent"]
    assert all(a["actor_type"] == "platform_admin" and a["actor_id"] == ACTOR for a in auditoria)


async def test_create_tenant_invite_falla_deja_tenant_y_owner_pendientes(entorno, db_superuser):
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))
    assert res.estado == "invite_pendiente"

    assert await db_superuser.fetchval("select status from public.tenants where id = $1", res.tenant_id) == "active"
    owner = await db_superuser.fetchrow("select * from public.tenant_users where id = $1", res.owner_id)
    assert owner["is_owner"] is True and owner["auth_user_id"] is None
    assert (await obtener_tenant(entorno[0], res.tenant_id)).invitacion_pendiente is True
    acciones = [a["action"] for a in await _auditoria(db_superuser, res.tenant_id)]
    assert acciones == ["tenant_create", "tenant_invite_failed"]


async def _pendiente(db, owner_id):
    return await db.fetchval("select pending_invite_email from public.tenant_users where id = $1", owner_id)


async def test_create_tenant_ok_no_deja_email_guardado(entorno, db_superuser):
    res = await _crear(entorno)
    assert res.estado == "ok"
    assert await _pendiente(db_superuser, res.owner_id) is None


async def test_create_tenant_invite_falla_guarda_el_email_y_no_lo_audita(entorno, db_superuser):
    email = _email()
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), email)
    assert await _pendiente(db_superuser, res.owner_id) == email
    filas = await db_superuser.fetch("select * from public.audit_log where tenant_id = $1", res.tenant_id)
    assert email not in repr([dict(f) for f in filas])


async def test_reenviar_invitacion_usa_el_email_guardado_y_el_trigger_lo_anula(entorno, db_superuser):
    pool, _, auth = entorno
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))

    out = await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert out.estado == "ok"
    owner = await db_superuser.fetchrow(
        "select auth_user_id, pending_invite_email, aceptada_at from public.tenant_users where id = $1", res.owner_id
    )
    assert owner["auth_user_id"] == auth.creados[0] and owner["pending_invite_email"] is None
    assert owner["aceptada_at"] is not None
    assert (await obtener_tenant(pool, res.tenant_id)).invitacion_pendiente is False
    acciones = [a["action"] for a in await _auditoria(db_superuser, res.tenant_id)]
    assert acciones == ["tenant_create", "tenant_invite_failed", "tenant_invite_sent"]

    with pytest.raises(InvitacionNoPendiente):
        await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)


async def test_reenviar_invitacion_con_email_explicito_corrige_el_guardado(entorno, db_superuser):
    pool, _, auth = entorno
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))
    nuevo = _email()
    out = await reenviar_invitacion(pool, AuthFalso(db_superuser, falla=True), res.tenant_id, nuevo, actor_id=ACTOR)
    assert out.estado == "invite_pendiente"
    assert await _pendiente(db_superuser, res.owner_id) == nuevo
    out = await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert out.estado == "ok" and await _pendiente(db_superuser, res.owner_id) is None


async def test_reenviar_invitacion_sin_email_guardado_es_no_pendiente(entorno, db_superuser):
    pool, _, auth = entorno
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))
    await db_superuser.execute("update public.tenant_users set pending_invite_email = null where id = $1", res.owner_id)
    with pytest.raises(InvitacionNoPendiente):
        await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert auth.creados == []


async def test_reenviar_invitacion_tenant_inexistente(entorno):
    with pytest.raises(TenantNoEncontrado):
        await reenviar_invitacion(entorno[0], entorno[2], uuid.uuid4(), actor_id=ACTOR)


async def test_create_tenant_slug_repetido_es_error_de_dominio_y_no_deja_basura(entorno, db_superuser):
    pool, tenants, auth = entorno
    datos = _datos()
    res = await create_tenant(pool, auth, datos, _email(), owner_nombre=NOMBRE, actor_id=ACTOR)
    tenants.append(res.tenant_id)
    invitados_antes = len(auth.creados)
    with pytest.raises(SlugEnUso):
        await create_tenant(pool, auth, datos, _email(), owner_nombre=NOMBRE, actor_id=ACTOR)
    assert len(auth.creados) == invitados_antes  # no se invitó a nadie
    assert await db_superuser.fetchval("select count(*) from public.tenants where slug = $1", datos["slug"]) == 1


async def _tenants_con_slug(db, slug):
    return await db.fetchval("select count(*) from public.tenants where slug = $1", slug)


async def _owner_de(db, owner_id):
    return await db.fetchrow(
        "select auth_user_id, aceptada_at, display_name, pending_invite_email from public.tenant_users where id = $1",
        owner_id,
    )


async def _confirmar(db, cuenta):
    await db.execute("update auth.users set email_confirmed_at = now() where id = $1", cuenta)


async def test_create_tenant_con_cuenta_nueva_escribe_aceptada_at(entorno, db_superuser):
    res = await _crear(entorno)
    assert (await _owner_de(db_superuser, res.owner_id))["aceptada_at"] is not None


async def test_owner_con_cuenta_existente_queda_como_owner_de_los_dos_negocios(entorno, db_superuser):
    pool, _, auth = entorno
    previo = await _crear(entorno)
    cuenta = auth.creados[-1]
    email = auth.emails[cuenta]
    await _confirmar(db_superuser, cuenta)
    otro = AuthFalso(db_superuser)

    res = await create_tenant(pool, otro, _datos(), email.upper(), owner_nombre="Lu G.", actor_id=ACTOR)
    entorno[1].append(res.tenant_id)

    assert res.estado == "ok" and res.avisar_a == email.upper() and otro.creados == []
    owner = await _owner_de(db_superuser, res.owner_id)
    assert owner["auth_user_id"] == cuenta and owner["aceptada_at"] is not None
    # cada negocio muestra su propio nombre y el mismo email
    a = await obtener_tenant(pool, previo.tenant_id, actor_id=ACTOR)
    b = await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)
    assert (a.owner_nombre, a.owner_email) == (NOMBRE, email)
    assert (b.owner_nombre, b.owner_email) == ("Lu G.", email)
    assert [x["action"] for x in await _auditoria(db_superuser, res.tenant_id)] == [
        "tenant_create",
        "tenant_invite_sent",
    ]


async def test_el_reenvio_vincula_una_cuenta_que_ya_existe(entorno, db_superuser):
    pool, _, auth = entorno
    await _crear(entorno)
    cuenta = auth.creados[-1]
    await _confirmar(db_superuser, cuenta)
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))

    out = await reenviar_invitacion(pool, auth, res.tenant_id, auth.emails[cuenta], actor_id=ACTOR)

    assert out.estado == "ok" and out.avisar_a == auth.emails[cuenta] and auth.creados == [cuenta]
    owner = await _owner_de(db_superuser, res.owner_id)
    assert owner["auth_user_id"] == cuenta and owner["aceptada_at"] is not None
    assert owner["display_name"] == NOMBRE and owner["pending_invite_email"] is None


_PERTENENCIAS = "select tenant_id, aceptada_at is not null as aceptada from public.tenant_users where auth_user_id = $1"


async def _acciones(db, tenant_id):
    return [a["action"] for a in await _auditoria(db, tenant_id)]


async def test_alta_con_una_cuenta_sin_confirmar_la_invita_y_queda_owner_de_los_dos_negocios(entorno, db_superuser):
    pool, tenants, auth = entorno
    previo = await _crear(entorno)
    cuenta = auth.creados[-1]
    email = auth.emails[cuenta]
    otro = AuthFalso(db_superuser)

    res = await create_tenant(pool, otro, _datos(), email.upper(), owner_nombre="Lu G.", actor_id=ACTOR)
    tenants.append(res.tenant_id)

    # recibe la invitación (la misma cuenta), no el aviso, y el rastro es el de una cuenta nueva
    assert (res.estado, res.avisar_a) == ("ok", None)
    assert otro.reenviadas == [cuenta] and otro.creados == []
    assert (await _owner_de(db_superuser, res.owner_id))["auth_user_id"] == cuenta
    assert await _acciones(db_superuser, res.tenant_id) == ["tenant_create", "tenant_invite_sent"]

    # aceptar la invitación confirma el email (corre el disparador): entra a los dos negocios, ya aceptados
    await _confirmar(db_superuser, cuenta)
    filas = await db_superuser.fetch(_PERTENENCIAS, cuenta)
    assert {(f["tenant_id"], f["aceptada"]) for f in filas} == {(previo.tenant_id, True), (res.tenant_id, True)}


@pytest.mark.parametrize("estado_cuenta", ["sin_cuenta", "sin_confirmar", "confirmada"])
async def test_reenvio_segun_el_estado_de_la_cuenta(entorno, db_superuser, estado_cuenta):
    pool, _, auth = entorno
    email, cuenta = _email(), None
    if estado_cuenta != "sin_cuenta":
        await _crear(entorno)
        cuenta = auth.creados[-1]
        email = auth.emails[cuenta]
        if estado_cuenta == "confirmada":
            await _confirmar(db_superuser, cuenta)
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), email)
    creados_antes = len(auth.creados)

    out = await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)

    assert out.estado == "ok"
    assert out.avisar_a == (email if estado_cuenta == "confirmada" else None)
    assert auth.reenviadas == ([cuenta] if estado_cuenta == "sin_confirmar" else [])
    assert len(auth.creados) - creados_antes == (1 if estado_cuenta == "sin_cuenta" else 0)
    owner = await _owner_de(db_superuser, res.owner_id)
    assert owner["auth_user_id"] == (cuenta or auth.creados[-1])
    assert owner["aceptada_at"] is not None and owner["pending_invite_email"] is None
    assert await _acciones(db_superuser, res.tenant_id) == [
        "tenant_create",
        "tenant_invite_failed",
        "tenant_invite_sent",
    ]


@pytest.mark.parametrize("confirmada", [False, True], ids=["sin_confirmar", "confirmada"])
async def test_alta_con_una_cuenta_existente_y_envio_fallido_queda_pendiente_y_se_reenvia(
    entorno, db_superuser, confirmada
):
    pool, _, auth = entorno
    await _crear(entorno)
    cuenta = auth.creados[-1]
    email = auth.emails[cuenta]
    if confirmada:
        await _confirmar(db_superuser, cuenta)

    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), email)

    assert (res.estado, res.avisar_a) == ("invite_pendiente", None)
    owner = await _owner_de(db_superuser, res.owner_id)
    assert owner["auth_user_id"] is None and owner["pending_invite_email"] == email

    out = await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert out.estado == "ok" and out.avisar_a == (email if confirmada else None)
    assert (await _owner_de(db_superuser, res.owner_id))["auth_user_id"] == cuenta


async def test_el_reenvio_no_pisa_al_owner_que_se_vinculo_mientras_se_llamaba_a_la_api(entorno, db_superuser):
    pool, _, auth = entorno
    await _crear(entorno)
    otra_cuenta = auth.creados[-1]
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True))

    class SeVinculaEnElMedio(AuthFalso):
        async def invitar(self, email, nombre=None):
            user_id = await super().invitar(email, nombre)
            await self._db.execute(
                "update public.tenant_users set auth_user_id = $2 where id = $1", res.owner_id, otra_cuenta
            )
            return user_id

    medio = SeVinculaEnElMedio(db_superuser)
    try:
        await reenviar_invitacion(pool, medio, res.tenant_id, actor_id=ACTOR)
        assert (await _owner_de(db_superuser, res.owner_id))["auth_user_id"] == otra_cuenta
    finally:
        auth.creados += medio.creados  # las borra la limpieza del fixture


async def test_una_invitacion_pendiente_en_otro_negocio_no_frena_el_alta(entorno, db_superuser):
    email = _email()
    await _crear(entorno, AuthFalso(db_superuser, falla=True), email)
    res = await _crear(entorno, email=email)
    assert res.estado == "ok"


async def test_sin_nombre_de_negocio_se_muestra_el_de_auth(entorno, db_superuser):
    res = await _crear(entorno)
    await db_superuser.execute("update public.tenant_users set display_name = null where id = $1", res.owner_id)
    assert (await obtener_tenant(entorno[0], res.tenant_id)).owner_nombre == NOMBRE


async def test_reset_de_totp_de_una_cuenta_compartida_audita_en_cada_negocio(entorno, db_superuser):
    pool, _, auth = entorno
    a = await _crear(entorno)
    email = auth.emails[auth.creados[-1]]
    b = await _crear(entorno, email=email)
    ajeno = await _crear(entorno)

    class SinFactores:
        async def listar_factores_totp(self, auth_user_id):
            return ["factor"]

        async def eliminar_factor(self, auth_user_id, factor_id):
            return True

    res = await resetear_totp_owner(pool, SinFactores(), a.tenant_id, "llamada a Estética A", actor_id=ACTOR)

    assert res.otros_negocios == 1
    filas = await db_superuser.fetch(
        "select action, entity_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action like '%totp%'",
        b.tenant_id,
    )
    assert [(f["action"], f["entity_id"]) for f in filas] == [("account_totp_reset", b.owner_id)]
    assert "Estética A" not in filas[0]["metadata"] and str(a.tenant_id) not in filas[0]["metadata"]
    assert [x["action"] for x in await _auditoria(db_superuser, a.tenant_id)][-2:] == [
        "owner_totp_reset_requested",
        "owner_totp_reset",
    ]
    assert not [x for x in await _auditoria(db_superuser, ajeno.tenant_id) if "totp" in x["action"]]


async def test_ciclo_de_vida_completo_con_deactivated_at_y_audit(entorno, db_superuser):
    pool = entorno[0]
    t = (await _crear(entorno)).tenant_id

    async def _fila():
        return await db_superuser.fetchrow("select status, deactivated_at from public.tenants where id = $1", t)

    await suspender(pool, t, actor_id=ACTOR)
    fila = await _fila()
    assert fila["status"] == "suspended" and fila["deactivated_at"] is None

    await levantar_suspension(pool, t, actor_id=ACTOR)
    assert (await _fila())["status"] == "active"

    await dar_de_baja(pool, t, actor_id=ACTOR)
    fila = await _fila()
    assert fila["status"] == "inactive" and fila["deactivated_at"] is not None

    await reactivar(pool, t, actor_id=ACTOR)
    fila = await _fila()
    assert fila["status"] == "active" and fila["deactivated_at"] is None

    await suspender(pool, t, actor_id=ACTOR)
    await dar_de_baja(pool, t, actor_id=ACTOR)  # suspended -> inactive también es válido
    assert (await _fila())["status"] == "inactive"

    auditoria = await _auditoria(db_superuser, t)
    acciones = [a["action"] for a in auditoria]
    assert acciones == [
        "tenant_create",
        "tenant_invite_sent",
        "tenant_suspend",
        "tenant_unsuspend",
        "tenant_deactivate",
        "tenant_reactivate",
        "tenant_suspend",
        "tenant_deactivate",
    ]
    assert all(a["actor_type"] == "platform_admin" for a in auditoria)
    assert all(a["actor_id"] == ACTOR for a in auditoria)
    assert all(a["entity_id"] == t for a in auditoria if a["entity"] == "tenants")


async def test_transicion_invalida_devuelve_error_de_dominio_y_no_cambia_nada(entorno, db_superuser):
    pool = entorno[0]
    t = (await _crear(entorno)).tenant_id
    for accion in (levantar_suspension, reactivar):  # un tenant activo no se "levanta" ni se "reactiva"
        with pytest.raises(TransicionInvalida):
            await accion(pool, t, actor_id=ACTOR)
    await suspender(pool, t, actor_id=ACTOR)
    with pytest.raises(TransicionInvalida):
        await suspender(pool, t, actor_id=ACTOR)
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", t) == "suspended"
    # los intentos fallidos no dejan auditoría de transición
    acciones = [a["action"] for a in await _auditoria(db_superuser, t)]
    assert acciones.count("tenant_suspend") == 1 and "tenant_reactivate" not in acciones


async def test_un_tenant_en_purging_se_rechaza_con_purga_en_curso_y_no_cambia(entorno, db_superuser):
    pool = entorno[0]
    t = (await _crear(entorno)).tenant_id
    await dar_de_baja(pool, t, actor_id=ACTOR)
    # begin_tenant_purge lo hace el job (purge_job); en el test se simula con el superusuario, respetando el trigger
    await db_superuser.execute("update public.tenants set status = 'purging' where id = $1", t)
    for accion in (reactivar, suspender, dar_de_baja, levantar_suspension):
        with pytest.raises(PurgaEnCurso):
            await accion(pool, t, actor_id=ACTOR)
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", t) == "purging"
    assert t in {x.id for x in await listar_tenants(pool, status="purging")}


async def test_reactivar_un_purged_se_rechaza(entorno, db_superuser):
    pool = entorno[0]
    t = (await _crear(entorno)).tenant_id
    await dar_de_baja(pool, t, actor_id=ACTOR)
    # la purga la hace el job (purge_job); en el test se simula con el superusuario, respetando el trigger
    await db_superuser.execute("update public.tenants set status = 'purging' where id = $1", t)
    await db_superuser.execute("update public.tenants set status = 'purged' where id = $1", t)
    for accion in (reactivar, suspender, dar_de_baja, levantar_suspension):
        with pytest.raises(TransicionInvalida):
            await accion(pool, t, actor_id=ACTOR)
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", t) == "purged"


async def test_el_trigger_de_la_base_rechaza_la_transicion_aunque_se_salte_la_validacion_de_python(entorno):
    """Defensa en profundidad: un UPDATE directo como platform_admin sobre un estado inválido falla en la base."""
    pool = entorno[0]
    t = (await _crear(entorno)).tenant_id
    conn = pool._conn
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute("update public.tenants set status = 'purged' where id = $1", t)


async def test_ciclo_de_vida_de_un_tenant_inexistente(entorno):
    with pytest.raises(TenantNoEncontrado):
        await suspender(entorno[0], uuid.uuid4(), actor_id=ACTOR)


async def test_sin_contexto_de_tenant_platform_admin_lista_y_ve_todos_los_tenants(entorno):
    pool = entorno[0]
    a = (await _crear(entorno)).tenant_id
    b = (await _crear(entorno)).tenant_id
    await suspender(pool, b, actor_id=ACTOR)

    todos = {t.id: t for t in await listar_tenants(pool, actor_id=ACTOR)}
    assert a in todos and b in todos
    assert todos[a].status == "active" and todos[b].status == "suspended"
    assert {t.id for t in await listar_tenants(pool, status="suspended")} >= {b}
    assert a not in {t.id for t in await listar_tenants(pool, status="suspended")}
    assert (await obtener_tenant(pool, a)).id == a
    assert (await obtener_tenant(pool, b)).slug == todos[b].slug


# --- identidad (nombre y email) del owner ----------------------------------------------------------------


async def test_obtener_y_listar_devuelven_nombre_y_email_del_owner_con_cuenta(entorno):
    pool, _, auth = entorno
    res = await _crear(entorno)
    esperado_email = auth.emails[auth.creados[-1]]

    ficha = await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)
    assert (ficha.owner_nombre, ficha.owner_email) == (NOMBRE, esperado_email)
    en_lista = {t.id: t for t in await listar_tenants(pool, actor_id=ACTOR)}[res.tenant_id]
    assert (en_lista.owner_nombre, en_lista.owner_email) == (NOMBRE, esperado_email)


async def test_con_invitacion_pendiente_la_ficha_muestra_email_y_nombre_y_el_reenvio_los_usa(entorno, db_superuser):
    pool, _, auth = entorno
    email = _email()
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), email)
    ficha = await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)
    assert ficha.invitacion_pendiente is True
    assert (ficha.owner_email, ficha.owner_nombre) == (email, NOMBRE)

    # reenviar sin nombre usa el guardado y lo deja en la cuenta; el trigger anula el pendiente
    out = await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert out.estado == "ok"
    ficha = await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)
    assert ficha.owner_nombre == NOMBRE and ficha.owner_email == auth.emails[auth.creados[-1]]
    guardado = await db_superuser.fetchval(
        "select pending_invite_name from public.tenant_users where id = $1", res.owner_id
    )
    assert guardado is None


async def test_reenviar_con_nombre_nuevo_reemplaza_al_guardado(entorno, db_superuser):
    pool, _, auth = entorno
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), _email())
    nuevo = "María Pérez"
    out = await reenviar_invitacion(
        pool, AuthFalso(db_superuser, falla=True), res.tenant_id, owner_nombre=nuevo, actor_id=ACTOR
    )
    assert out.estado == "invite_pendiente"
    assert (await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)).owner_nombre == nuevo
    await reenviar_invitacion(pool, auth, res.tenant_id, actor_id=ACTOR)
    assert (await obtener_tenant(pool, res.tenant_id, actor_id=ACTOR)).owner_nombre == nuevo
    filas = await db_superuser.fetch("select * from public.audit_log where tenant_id = $1", res.tenant_id)
    assert "María" not in repr([dict(f) for f in filas])


async def test_nombre_y_email_no_quedan_en_audit_log(entorno, db_superuser):
    res = await _crear(entorno, AuthFalso(db_superuser, falla=True), _email())
    filas = await db_superuser.fetch("select * from public.audit_log where tenant_id = $1", res.tenant_id)
    assert "Lucía" not in repr([dict(f) for f in filas])


async def test_nombre_invalido_no_crea_el_tenant(entorno, db_superuser):
    pool, _, auth = entorno
    datos = _datos()
    with pytest.raises(DatosTenantInvalidos):
        await create_tenant(pool, auth, datos, _email(), owner_nombre="  ", actor_id=ACTOR)
    assert await db_superuser.fetchval("select count(*) from public.tenants where slug = $1", datos["slug"]) == 0


async def test_dashboard_service_de_otro_tenant_no_ve_la_identidad_del_owner(entorno, conectar_como):
    res = await _crear(entorno)
    otro = await _crear(entorno)
    dashboard = await conectar_como("dashboard_service")
    tx = dashboard.transaction()
    await tx.start()
    try:
        await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(otro.tenant_id))
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await dashboard.fetch("select * from public.get_tenant_staff_identity($1)", res.tenant_id)
    finally:
        await tx.rollback()
