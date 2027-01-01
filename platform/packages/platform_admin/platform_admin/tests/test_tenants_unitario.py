"""Tests unitarios de platform_admin: conexión y cliente de Auth Admin falsos, sin base ni red."""

import re
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_auth import sesion_dashboard_en_vivo
from platform_auth.identidad import IdentidadDashboard
from platform_tenancy.testing import TransaccionPorExecute

from platform_admin import (
    DatosTenantInvalidos,
    ErrorEliminacionCuenta,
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
    reactivar,
    reenviar_invitacion,
    suspender,
)
from platform_admin.cambio_slug import validar_slug

ACTOR = uuid.UUID("22222222-2222-2222-2222-222222222222")
TENANT = uuid.UUID("33333333-3333-3333-3333-333333333333")
OWNER = uuid.UUID("44444444-4444-4444-4444-444444444444")
USUARIO_AUTH = uuid.UUID("55555555-5555-5555-5555-555555555555")
EMAIL = f"duenia-{uuid.uuid4().hex[:8]}@prueba.invalid"
NOMBRE = "Lucía Gómez"
EMAIL_NUEVO = f"nuevo-{uuid.uuid4().hex[:8]}@prueba.invalid"


class ConexionFalsa(TransaccionPorExecute):
    """Responde por fragmento de SQL; guarda todo lo ejecutado."""

    def __init__(self, respuestas=None, falla_en=None):
        self.respuestas = respuestas or {}
        self.falla_en = falla_en  # (fragmento, excepción)
        self.comandos: list[tuple[str, tuple]] = []

    def _responder(self, sql, args):
        self.comandos.append((sql, args))
        if self.falla_en and self.falla_en[0] in sql:
            raise self.falla_en[1]
        if "write_audit_log" in sql:
            return uuid.uuid4()
        for fragmento, valor in self.respuestas.items():
            if fragmento in sql:
                return valor
        return None

    async def execute(self, sql, *args):
        self._responder(sql, args)
        return "OK"

    async def fetchval(self, sql, *args):
        return self._responder(sql, args)

    async def fetchrow(self, sql, *args):
        return self._responder(sql, args)

    async def fetch(self, sql, *args):
        return self._responder(sql, args) or []

    def sqls(self):
        return [c[0] for c in self.comandos]

    def auditorias(self):
        return [c[1] for c in self.comandos if "write_audit_log" in c[0]]


class PoolFalso:
    """Cada `acquire` devuelve la siguiente conexión de la lista (una por transacción)."""

    def __init__(self, *conexiones):
        self.conexiones = list(conexiones)
        self.usadas: list[ConexionFalsa] = []

    @asynccontextmanager
    async def acquire(self):
        conn = self.conexiones.pop(0)
        self.usadas.append(conn)
        yield conn


class ClienteAuthFalso:
    """Como la Auth Admin API: `invitados` son los pedidos y `enviados`, las invitaciones que de verdad salieron.
    Con `confirmada` la cuenta ya confirmó su email: la API no manda nada y lo dice."""

    def __init__(self, falla=False, confirmada=False, cuenta=USUARIO_AUTH):
        self.falla = falla
        self.confirmada = confirmada
        self.cuenta = cuenta
        self.invitados: list[str] = []
        self.enviados: list[str] = []
        self.nombres: list[str | None] = []

    async def invitar(self, email, nombre=None):
        self.invitados.append(email)
        self.nombres.append(nombre)
        if self.falla:
            raise ErrorInvitacion("red caída", reintentable=True)
        if self.confirmada:
            raise ErrorInvitacion("El email ya tiene una cuenta", cuenta_existente=True)
        self.enviados.append(email)
        return self.cuenta


def _conn_creacion(respuestas_extra=None, **kw):
    return ConexionFalsa(
        respuestas={
            "insert into public.tenants": TENANT,
            "insert into public.tenant_users": OWNER,
            **(respuestas_extra or {}),
        },
        **kw,
    )


DATOS = {"name": "Estética Sol", "slug": "estetica-sol"}


# --- create_tenant ---------------------------------------------------------------------------------------


async def test_create_tenant_ok_crea_tenant_y_owner_y_invita_en_una_sola_transaccion():
    conn = _conn_creacion()
    pool, cliente = PoolFalso(conn), ClienteAuthFalso()

    res = await create_tenant(pool, cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)

    assert res.estado == "ok"
    assert res.tenant_id == TENANT and res.owner_id == OWNER
    s1 = conn.sqls()
    assert s1[0] == "BEGIN" and s1[-1] == "COMMIT" and s1.count("COMMIT") == 1
    assert any("insert into public.tenants" in s for s in s1)
    insert_owner = [c for c in conn.comandos if "insert into public.tenant_users" in c[0]][0]
    assert "true" in insert_owner[0].lower() and insert_owner[1][0] == TENANT
    assert cliente.invitados == [EMAIL]
    assert any("update public.tenant_users" in s and "auth_user_id" in s for s in s1)
    assert [a[0] for a in conn.auditorias()] == ["tenant_create", "tenant_invite_sent"]


async def test_create_tenant_invite_falla_deja_tenant_y_owner_y_devuelve_invite_pendiente():
    conn = _conn_creacion()
    pool, cliente = PoolFalso(conn), ClienteAuthFalso(falla=True)

    res = await create_tenant(pool, cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)

    assert res.estado == "invite_pendiente"
    assert res.tenant_id == TENANT
    assert conn.sqls()[-1] == "COMMIT"  # no se revierte la creación
    assert not any("update public.tenant_users set auth_user_id" in s for s in conn.sqls())
    assert [a[0] for a in conn.auditorias()] == ["tenant_create", "tenant_invite_failed"]


async def _entra_al_panel_con_lo_que_dejo_la_vinculacion(conn):
    """Lee las columnas que escribió la vinculación del owner y pasa con ellas la validación en vivo del panel."""
    ((sql, args),) = [c for c in conn.comandos if c[0].startswith("update public.tenant_users set auth_user_id")]
    # `columna = valor`; el valor puede ser una llamada con comas (`coalesce(...)`)
    asignaciones = dict(
        re.findall(r"(\w+) = ((?:\([^)]*\)|[^,(]|\w+\([^)]*\))+)", sql.split(" set ")[1].split(" where ")[0])
    )
    assert args[:2] == (OWNER, USUARIO_AUTH)
    assert asignaciones.get("aceptada_at") == "now()"

    class _ConnViva:
        async def fetchrow(self, sql, negocio, user_id):
            assert (negocio, user_id) == (TENANT, USUARIO_AUTH)
            return {"status": "active", "is_owner": True, "is_active": True, "aceptada": "aceptada_at" in asignaciones}

    identidad = IdentidadDashboard(
        user_id=USUARIO_AUTH,
        is_owner=True,
        is_platform_admin=False,
        aal="aal2",
        has_mfa=True,
        tiene_negocio=True,
        negocio_pedido=TENANT,
    )
    sesion = await sesion_dashboard_en_vivo(_ConnViva(), identidad)
    assert sesion.tenant_id == TENANT and sesion.is_owner is True


async def test_create_tenant_deja_la_pertenencia_del_owner_aceptada():
    conn = _conn_creacion()
    await create_tenant(PoolFalso(conn), ClienteAuthFalso(), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    await _entra_al_panel_con_lo_que_dejo_la_vinculacion(conn)


async def test_reenviar_la_invitacion_deja_la_pertenencia_del_owner_aceptada():
    pendiente = {"id": OWNER, "auth_user_id": None, "pending_invite_email": EMAIL, "pending_invite_name": NOMBRE}
    lectura = ConexionFalsa(respuestas={"select id, auth_user_id": pendiente})
    vinculacion = ConexionFalsa()
    out = await reenviar_invitacion(PoolFalso(lectura, vinculacion), ClienteAuthFalso(), TENANT, actor_id=ACTOR)
    assert out.estado == "ok"
    await _entra_al_panel_con_lo_que_dejo_la_vinculacion(vinculacion)


def _guardados(conn):
    return [c for c in conn.comandos if "pending_invite_email" in c[0] and "update" in c[0]]


async def test_create_tenant_ok_no_guarda_el_email_ni_lo_manda_a_la_base():
    conn = _conn_creacion()
    await create_tenant(PoolFalso(conn), ClienteAuthFalso(), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    # solo la consulta de la cuenta lo lleva
    comandos_sin_consulta = [c for c in conn.comandos if "buscar_cuenta_por_email" not in c[0]]
    assert EMAIL not in repr(comandos_sin_consulta)


async def test_create_tenant_invite_falla_guarda_el_email_pendiente_pero_no_lo_audita():
    conn = _conn_creacion()
    cliente = ClienteAuthFalso(falla=True)
    await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    (guardado,) = _guardados(conn)
    assert guardado[1] == (OWNER, EMAIL, NOMBRE) and "auth_user_id is null" in guardado[0]
    assert EMAIL not in repr(conn.auditorias())
    assert conn.sqls()[-1] == "COMMIT"


# --- owner con una cuenta ya confirmada ------------------------------------------------------------------

CUENTA_PREVIA = uuid.UUID("66666666-6666-6666-6666-666666666666")


def _vinculos(conn):
    return [c for c in conn.comandos if "update public.tenant_users set auth_user_id" in c[0]]


async def test_create_tenant_con_cuenta_confirmada_la_vincula_sin_invitacion_y_pide_avisarle():
    conn = _conn_creacion(respuestas_extra={"buscar_cuenta_por_email": CUENTA_PREVIA})
    cliente = ClienteAuthFalso(confirmada=True)

    res = await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)

    assert res.estado == "ok" and res.avisar_a == EMAIL
    assert EMAIL not in repr(res)
    assert cliente.enviados == []
    ((sql, args),) = _vinculos(conn)
    assert "aceptada_at = now()" in sql and "display_name" in sql
    assert args == (OWNER, CUENTA_PREVIA, NOMBRE)
    assert conn.sqls()[-1] == "COMMIT"
    # la misma auditoría que una cuenta nueva: nada en el negocio delata que la cuenta ya existía
    assert [a[0] for a in conn.auditorias()] == ["tenant_create", "tenant_invite_sent"]
    assert EMAIL not in repr(conn.auditorias())


async def test_vincular_toma_el_lock_de_la_cuenta_antes_de_escribir():
    conn = _conn_creacion(respuestas_extra={"buscar_cuenta_por_email": CUENTA_PREVIA})
    cliente = ClienteAuthFalso(confirmada=True)
    await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    s = conn.sqls()
    lock = next(i for i, x in enumerate(s) if "pg_advisory_xact_lock" in x and "cuenta_staff:" in x)
    assert lock < s.index(_vinculos(conn)[0][0])


async def test_create_tenant_con_cuenta_nueva_invita_y_escribe_aceptada_at_sin_nada_que_avisar():
    conn = _conn_creacion()
    cliente = ClienteAuthFalso()
    res = await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert cliente.invitados == [EMAIL] and res.avisar_a is None
    ((sql, args),) = _vinculos(conn)
    assert "aceptada_at = now()" in sql and args == (OWNER, USUARIO_AUTH, NOMBRE)


async def test_create_tenant_no_consulta_invitaciones_ni_cuentas_de_otros_negocios():
    conn = _conn_creacion(respuestas_extra={"pending_invite_email) = lower": True})
    res = await create_tenant(PoolFalso(conn), ClienteAuthFalso(), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert res.estado == "ok"


def test_owner_no_disponible_ya_no_existe():
    import platform_admin

    assert not hasattr(platform_admin, "OwnerNoDisponible")
    assert not hasattr(platform_admin.errores, "OwnerNoDisponible")


async def test_reenviar_a_una_cuenta_confirmada_la_vincula_sin_invitacion_y_pide_avisarle():
    lectura = ConexionFalsa(respuestas=_owner(nombre=NOMBRE))
    vinculacion = ConexionFalsa(respuestas={"buscar_cuenta_por_email": CUENTA_PREVIA})
    cliente = ClienteAuthFalso(confirmada=True)
    res = await reenviar_invitacion(PoolFalso(lectura, vinculacion), cliente, TENANT, actor_id=ACTOR)
    assert res.estado == "ok" and res.avisar_a == EMAIL and cliente.enviados == []
    ((sql, args),) = _vinculos(vinculacion)
    assert "aceptada_at = now()" in sql and args == (OWNER, CUENTA_PREVIA, NOMBRE)
    assert [a[0] for a in vinculacion.auditorias()] == ["tenant_invite_sent"]


async def test_reenviar_a_quien_ya_esta_en_el_equipo_de_este_negocio_es_error_de_dominio():
    class Unica(Exception):
        sqlstate = "23505"

    lectura = ConexionFalsa(respuestas=_owner())
    vinculacion = ConexionFalsa(
        respuestas={"buscar_cuenta_por_email": CUENTA_PREVIA},
        falla_en=("update public.tenant_users set auth_user_id", Unica("duplicate key")),
    )
    with pytest.raises(InvitacionNoPendiente):
        await reenviar_invitacion(
            PoolFalso(lectura, vinculacion), ClienteAuthFalso(confirmada=True), TENANT, actor_id=ACTOR
        )
    assert vinculacion.sqls()[-1] == "ROLLBACK"


async def test_create_tenant_otro_error_de_base_al_vincular_no_se_disfraza():
    conn = _conn_creacion(falla_en=("update public.tenant_users set auth_user_id", RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        await create_tenant(PoolFalso(conn), ClienteAuthFalso(), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)


@pytest.mark.parametrize(
    "datos",
    [
        {"slug": "x"},
        {"name": "  ", "slug": "x"},
        {"name": "A"},
        {"name": "A", "slug": "Con Espacios"},
        {"name": "A", "slug": "-malo"},
        {"name": "A", "slug": "ok", "status": "purged"},
        {"name": "A", "slug": "ok", "plan": "otro"},
        {"name": "A", "slug": "ok", "settings": "no-dict"},
        "no-es-dict",
    ],
)
async def test_create_tenant_datos_invalidos_no_toca_la_base_ni_invita(datos):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos):
        await create_tenant(pool, cliente, datos, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert pool.usadas == [] and cliente.invitados == []


@pytest.mark.parametrize(
    "slug",
    [
        "admin\n",
        "api\n",
        "mi-negocio\n",
        "\nmi-negocio",
        " mi-negocio",
        "mi-negocio ",
        "Mi-Negocio",
        "mi negocio",
        "mi_negocio",
        "negocío",
        "аdmin",  # la primera letra es cirílica
        "ｍｉｎｅｇｏｃｉｏ",  # anchos completos
        "٣٣٣",  # dígitos árabes
        "ab",
        "a",
        "",
        "a" * 41,
        "a" * 100,
        "-abc",
        "abc-",
        "a--b",
    ],
)
async def test_alta_rechaza_slugs_con_formato_o_largo_invalido_sin_tocar_la_base_ni_invitar(slug):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos):
        await create_tenant(
            pool, cliente, {"name": "Negocio", "slug": slug}, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR
        )
    assert pool.usadas == [] and cliente.invitados == []


@pytest.mark.parametrize("nombre", ["Neg\x00ocio", "\x00", "Negocio\x00"])
async def test_alta_rechaza_un_nombre_con_caracter_nul_sin_tocar_la_base_ni_invitar(nombre):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos):
        await create_tenant(pool, cliente, {"name": nombre, "slug": "abc"}, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert pool.usadas == [] and cliente.invitados == []


@pytest.mark.parametrize("slug", ["abc", "a" * 40, "mi-negocio-2", "123"])
def test_el_validador_acepta_los_bordes_validos_del_slug(slug):
    assert validar_slug(slug) == slug


@pytest.mark.parametrize("email", ["", "sin-arroba", "a@b", "a b@c.com", None])
async def test_create_tenant_email_invalido(email):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos):
        await create_tenant(pool, cliente, DATOS, email, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert pool.usadas == [] and cliente.invitados == []


async def test_create_tenant_slug_duplicado_es_error_de_dominio_y_no_invita():
    class Unica(Exception):
        sqlstate = "23505"

    paso1 = ConexionFalsa(falla_en=("insert into public.tenants", Unica("duplicate key")))
    cliente = ClienteAuthFalso()
    with pytest.raises(SlugEnUso):
        await create_tenant(PoolFalso(paso1), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert paso1.sqls()[-1] == "ROLLBACK"
    assert cliente.invitados == []


# --- reenviar_invitacion ---------------------------------------------------------------------------------


def _owner(pendiente=EMAIL, auth=None, nombre=None):
    return {
        "from public.tenant_users": {
            "id": OWNER,
            "auth_user_id": auth,
            "pending_invite_email": pendiente,
            "pending_invite_name": nombre,
        }
    }


async def test_reenviar_invitacion_usa_el_email_guardado_sin_que_se_lo_pasen():
    conn1 = ConexionFalsa(respuestas=_owner())
    conn2 = ConexionFalsa()
    cliente = ClienteAuthFalso()
    res = await reenviar_invitacion(PoolFalso(conn1, conn2), cliente, TENANT, actor_id=ACTOR)
    assert res.estado == "ok"
    assert cliente.invitados == [EMAIL]
    assert [a[0] for a in conn2.auditorias()] == ["tenant_invite_sent"]
    assert EMAIL not in repr(conn2.auditorias())


async def test_reenviar_invitacion_sin_email_guardado_ni_explicito_es_no_pendiente():
    cliente = ClienteAuthFalso()
    conn1 = ConexionFalsa(respuestas=_owner(pendiente=None))
    with pytest.raises(InvitacionNoPendiente):
        await reenviar_invitacion(PoolFalso(conn1), cliente, TENANT, actor_id=ACTOR)
    assert cliente.invitados == []


async def test_reenviar_invitacion_con_email_explicito_reemplaza_al_guardado():
    conn1 = ConexionFalsa(respuestas=_owner())
    conn2 = ConexionFalsa()
    cliente = ClienteAuthFalso(falla=True)
    res = await reenviar_invitacion(PoolFalso(conn1, conn2), cliente, TENANT, EMAIL_NUEVO, actor_id=ACTOR)
    assert res.estado == "invite_pendiente"
    assert cliente.invitados == [EMAIL_NUEVO]
    (guardado,) = _guardados(conn2)
    assert guardado[1][:2] == (OWNER, EMAIL_NUEVO)
    assert EMAIL_NUEVO not in repr(conn2.auditorias()) and EMAIL not in repr(conn2.comandos)


async def test_reenviar_invitacion_email_explicito_invalido():
    pool = PoolFalso()
    with pytest.raises(DatosTenantInvalidos):
        await reenviar_invitacion(pool, ClienteAuthFalso(), TENANT, "sin-arroba", actor_id=ACTOR)
    assert pool.usadas == []


async def test_reenviar_invitacion_si_falla_sigue_pendiente_y_audita_sin_email():
    conn1 = ConexionFalsa(respuestas=_owner())
    conn2 = ConexionFalsa()
    res = await reenviar_invitacion(PoolFalso(conn1, conn2), ClienteAuthFalso(falla=True), TENANT, actor_id=ACTOR)
    assert res.estado == "invite_pendiente"
    assert [a[0] for a in conn2.auditorias()] == ["tenant_invite_failed"]
    assert EMAIL not in repr(conn2.auditorias())


async def test_reenviar_invitacion_owner_ya_vinculado_es_error_de_dominio():
    conn1 = ConexionFalsa(respuestas=_owner(pendiente=None, auth=USUARIO_AUTH))
    cliente = ClienteAuthFalso()
    with pytest.raises(InvitacionNoPendiente):
        await reenviar_invitacion(PoolFalso(conn1), cliente, TENANT, EMAIL_NUEVO, actor_id=ACTOR)
    assert cliente.invitados == []


async def test_reenviar_invitacion_tenant_inexistente():
    conn1 = ConexionFalsa()
    with pytest.raises(TenantNoEncontrado):
        await reenviar_invitacion(PoolFalso(conn1), ClienteAuthFalso(), TENANT, actor_id=ACTOR)


# --- cuenta sin confirmar (la API reutiliza la cuenta y manda la invitación) ------------------------------


def _esperar_alta(conn):
    """Lo que ve y deja un alta cuya invitación salió: igual para una cuenta nueva y para una sin confirmar."""
    assert [a[0] for a in conn.auditorias()] == ["tenant_create", "tenant_invite_sent"]
    assert EMAIL not in repr(conn.auditorias())


async def test_create_tenant_con_cuenta_sin_confirmar_manda_la_invitacion_y_no_pide_avisar():
    conn = _conn_creacion(respuestas_extra={"buscar_cuenta_por_email": CUENTA_PREVIA})
    cliente = ClienteAuthFalso(cuenta=CUENTA_PREVIA)

    res = await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)

    assert cliente.enviados == [EMAIL] and cliente.nombres == [NOMBRE]
    assert res.estado == "ok" and res.avisar_a is None
    ((sql, args),) = _vinculos(conn)
    assert "aceptada_at = now()" in sql and args == (OWNER, CUENTA_PREVIA, NOMBRE)
    _esperar_alta(conn)


async def test_create_tenant_con_cuenta_sin_confirmar_y_envio_fallido_queda_pendiente_sin_vincular():
    conn = _conn_creacion(respuestas_extra={"buscar_cuenta_por_email": CUENTA_PREVIA})

    res = await create_tenant(
        PoolFalso(conn), ClienteAuthFalso(falla=True), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR
    )

    assert res.estado == "invite_pendiente" and res.avisar_a is None
    assert _vinculos(conn) == []
    (guardado,) = _guardados(conn)
    assert guardado[1] == (OWNER, EMAIL, NOMBRE)
    assert [a[0] for a in conn.auditorias()] == ["tenant_create", "tenant_invite_failed"]
    assert conn.sqls()[-1] == "COMMIT"


async def test_si_la_api_dice_que_existe_y_no_se_encuentra_la_cuenta_queda_pendiente():
    conn = _conn_creacion()
    res = await create_tenant(
        PoolFalso(conn), ClienteAuthFalso(confirmada=True), DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR
    )
    assert res.estado == "invite_pendiente" and res.avisar_a is None
    assert _vinculos(conn) == [] and len(_guardados(conn)) == 1


class _ClienteFueraDeTransaccion(ClienteAuthFalso):
    """Exige que la llamada externa del reenvío ocurra sin ninguna transacción abierta."""

    def __init__(self, pool, **kw):
        super().__init__(**kw)
        self.pool = pool

    async def invitar(self, email, nombre=None):
        assert [c.sqls()[-1] for c in self.pool.usadas] == ["COMMIT"]
        return await super().invitar(email, nombre)


@pytest.mark.parametrize(
    ("cuenta_en_la_base", "cliente_kw", "estado", "enviados", "avisar"),
    [
        (None, {}, "ok", [EMAIL], None),
        (CUENTA_PREVIA, {"cuenta": CUENTA_PREVIA}, "ok", [EMAIL], None),
        (CUENTA_PREVIA, {"confirmada": True}, "ok", [], EMAIL),
        (None, {"falla": True}, "invite_pendiente", [], None),
        (CUENTA_PREVIA, {"falla": True}, "invite_pendiente", [], None),
    ],
    ids=["sin_cuenta", "sin_confirmar", "confirmada", "sin_cuenta_falla", "con_cuenta_falla"],
)
async def test_reenvio_segun_el_estado_de_la_cuenta_llama_a_la_api_fuera_de_la_transaccion(
    cuenta_en_la_base, cliente_kw, estado, enviados, avisar
):
    lectura = ConexionFalsa(respuestas=_owner(nombre=NOMBRE))
    escritura = ConexionFalsa(respuestas={"buscar_cuenta_por_email": cuenta_en_la_base})
    pool = PoolFalso(lectura, escritura)
    cliente = _ClienteFueraDeTransaccion(pool, **cliente_kw)

    res = await reenviar_invitacion(pool, cliente, TENANT, actor_id=ACTOR)

    assert (res.estado, cliente.enviados, res.avisar_a) == (estado, enviados, avisar)
    accion = "tenant_invite_sent" if estado == "ok" else "tenant_invite_failed"
    assert [a[0] for a in escritura.auditorias()] == [accion]
    assert EMAIL not in repr(escritura.auditorias())
    assert len(_vinculos(escritura)) == (1 if estado == "ok" else 0)


# --- reenviar_invitacion con el negocio en purga ---------------------------------------------------------

CUENTA_NUEVA = uuid.UUID("99999999-9999-9999-9999-999999999999")


class _ClienteConBorrado(ClienteAuthFalso):
    def __init__(self, falla_al_borrar=False, **kw):
        super().__init__(cuenta=CUENTA_NUEVA, **kw)
        self.falla_al_borrar = falla_al_borrar
        self.eliminadas: list[uuid.UUID] = []

    async def eliminar_usuario(self, auth_user_id):
        if self.falla_al_borrar:
            raise ErrorEliminacionCuenta("red caída")
        self.eliminadas.append(auth_user_id)
        return True


class _BuscaCuenta(ConexionFalsa):
    """La cuenta del email no existe antes de invitar y sí después (la creó la llamada)."""

    async def fetchval(self, sql, *args):
        self._responder(sql, args)
        if "buscar_cuenta_por_email" in sql:
            return CUENTA_NUEVA
        return "purging" if "select status" in sql else None


def _lectura(estado="inactive", cuenta_previa=None):
    return ConexionFalsa(respuestas={"select status": estado, "buscar_cuenta_por_email": cuenta_previa, **_owner()})


def _sin_rastro(conn):
    assert _vinculos(conn) == [] and _guardados(conn) == [] and conn.auditorias() == []


@pytest.mark.parametrize(("estado", "error"), [("purging", PurgaEnCurso), ("purged", TransicionInvalida)])
async def test_reenviar_en_un_negocio_en_purga_o_purgado_se_rechaza_sin_llamar_a_auth(estado, error):
    conn = _lectura(estado)
    cliente = _ClienteConBorrado()
    with pytest.raises(error):
        await reenviar_invitacion(PoolFalso(conn), cliente, TENANT, EMAIL_NUEVO, actor_id=ACTOR)
    assert cliente.invitados == [] and cliente.eliminadas == []
    _sin_rastro(conn)


@pytest.mark.parametrize(("estado", "error"), [("purging", PurgaEnCurso), ("purged", TransicionInvalida)])
async def test_si_la_purga_empieza_durante_la_invitacion_no_se_vincula_y_se_borra_la_cuenta_nueva(estado, error):
    escritura = ConexionFalsa(respuestas={"select status": estado})
    cliente = _ClienteConBorrado()
    with pytest.raises(error):
        await reenviar_invitacion(PoolFalso(_lectura(), escritura), cliente, TENANT, actor_id=ACTOR)
    assert cliente.eliminadas == [CUENTA_NUEVA]
    _sin_rastro(escritura)
    assert "for update" in next(s for s in escritura.sqls() if "select status" in s)


async def test_si_la_purga_empieza_no_se_borra_una_cuenta_que_ya_existia():
    escritura = ConexionFalsa(respuestas={"select status": "purging"})
    cliente = _ClienteConBorrado()
    with pytest.raises(PurgaEnCurso):
        await reenviar_invitacion(
            PoolFalso(_lectura(cuenta_previa=CUENTA_NUEVA), escritura), cliente, TENANT, actor_id=ACTOR
        )
    assert cliente.eliminadas == []
    _sin_rastro(escritura)


async def test_si_la_purga_empieza_no_se_borra_una_cuenta_que_otro_negocio_ya_vinculo():
    escritura = ConexionFalsa(respuestas={"select status": "purging", "where auth_user_id = $1": 1})
    cliente = _ClienteConBorrado()
    with pytest.raises(PurgaEnCurso):
        await reenviar_invitacion(PoolFalso(_lectura(), escritura), cliente, TENANT, actor_id=ACTOR)
    assert cliente.eliminadas == []


async def test_si_la_purga_empieza_y_la_invitacion_falla_se_borra_la_cuenta_que_haya_quedado():
    escritura = _BuscaCuenta()
    cliente = _ClienteConBorrado(falla=True)
    with pytest.raises(PurgaEnCurso):
        await reenviar_invitacion(PoolFalso(_lectura(), escritura), cliente, TENANT, actor_id=ACTOR)
    assert cliente.eliminadas == [CUENTA_NUEVA]
    _sin_rastro(escritura)


async def test_si_no_se_puede_borrar_la_cuenta_se_rechaza_igual_y_queda_el_aviso_sin_datos(caplog):
    escritura = ConexionFalsa(respuestas={"select status": "purging"})
    cliente = _ClienteConBorrado(falla_al_borrar=True)
    with pytest.raises(PurgaEnCurso):
        await reenviar_invitacion(PoolFalso(_lectura(), escritura), cliente, TENANT, actor_id=ACTOR)
    assert "reenvio_cuenta_sin_borrar" in caplog.text
    assert EMAIL not in caplog.text and str(CUENTA_NUEVA) not in caplog.text


# --- ciclo de vida ---------------------------------------------------------------------------------------

ACCIONES = [
    (suspender, "active", "suspended", "tenant_suspend"),
    (levantar_suspension, "suspended", "active", "tenant_unsuspend"),
    (dar_de_baja, "active", "inactive", "tenant_deactivate"),
    (dar_de_baja, "suspended", "inactive", "tenant_deactivate"),
    (reactivar, "inactive", "active", "tenant_reactivate"),
]


@pytest.mark.parametrize(("accion", "desde", "hasta", "auditoria"), ACCIONES)
async def test_transicion_valida_actualiza_y_audita(accion, desde, hasta, auditoria):
    conn = ConexionFalsa(respuestas={"select status": desde})
    await accion(PoolFalso(conn), TENANT, actor_id=ACTOR)
    update = [c for c in conn.comandos if "update public.tenants" in c[0]]
    assert len(update) == 1 and update[0][1] == (TENANT, hasta)
    (aud,) = conn.auditorias()
    assert aud[0] == auditoria and aud[1] == "tenants" and aud[2] == TENANT
    assert conn.sqls()[-1] == "COMMIT"


INVALIDAS = [
    (suspender, "suspended"),
    (suspender, "inactive"),
    (suspender, "purged"),
    (levantar_suspension, "active"),
    (levantar_suspension, "inactive"),
    (dar_de_baja, "inactive"),
    (dar_de_baja, "purged"),
    (reactivar, "active"),
    (reactivar, "suspended"),
    (reactivar, "purged"),
]

EN_PURGA = [suspender, levantar_suspension, dar_de_baja, reactivar]


@pytest.mark.parametrize(("accion", "desde"), INVALIDAS)
async def test_transicion_invalida_es_error_de_dominio_sin_escribir(accion, desde):
    conn = ConexionFalsa(respuestas={"select status": desde})
    with pytest.raises(TransicionInvalida) as exc:
        await accion(PoolFalso(conn), TENANT, actor_id=ACTOR)
    assert exc.value.desde == desde
    assert not any("update public.tenants" in s for s in conn.sqls())
    assert conn.auditorias() == []
    assert conn.sqls()[-1] == "ROLLBACK"


@pytest.mark.parametrize("accion", EN_PURGA)
async def test_un_tenant_en_purging_no_admite_ninguna_accion_y_el_error_es_purga_en_curso(accion):
    conn = ConexionFalsa(respuestas={"select status": "purging"})
    with pytest.raises(PurgaEnCurso) as exc:
        await accion(PoolFalso(conn), TENANT, actor_id=ACTOR)
    assert isinstance(exc.value, TransicionInvalida) and exc.value.desde == "purging"
    assert "purga" in str(exc.value)
    assert not any("update public.tenants" in s for s in conn.sqls())
    assert conn.auditorias() == [] and conn.sqls()[-1] == "ROLLBACK"


async def test_listar_tenants_acepta_el_estado_purging():
    conn = ConexionFalsa()
    assert await listar_tenants(PoolFalso(conn), status="purging") == []
    assert [c[1] for c in conn.comandos if "where t.status = $1" in c[0]] == [("purging",)]
    with pytest.raises(DatosTenantInvalidos):
        await listar_tenants(PoolFalso(ConexionFalsa()), status="otro")


async def test_el_trigger_de_la_base_tambien_se_traduce_a_error_de_dominio():
    class Check(Exception):
        sqlstate = "23514"

    conn = ConexionFalsa(respuestas={"select status": "active"}, falla_en=("update public.tenants", Check("x")))
    with pytest.raises(TransicionInvalida):
        await suspender(PoolFalso(conn), TENANT, actor_id=ACTOR)


async def test_tenant_inexistente_en_ciclo_de_vida():
    with pytest.raises(TenantNoEncontrado):
        await suspender(PoolFalso(ConexionFalsa()), TENANT, actor_id=ACTOR)


async def test_otros_errores_de_base_no_se_disfrazan():
    conn = ConexionFalsa(
        respuestas={"select status": "active"}, falla_en=("update public.tenants", RuntimeError("boom"))
    )
    with pytest.raises(RuntimeError):
        await suspender(PoolFalso(conn), TENANT, actor_id=ACTOR)


# --- nombre del owner (user metadata full_name) ------------------------------------------------------------


async def test_create_tenant_envia_el_nombre_limpio_al_cliente_y_no_lo_guarda_ni_lo_audita():
    conn = _conn_creacion()
    cliente = ClienteAuthFalso()
    await create_tenant(PoolFalso(conn), cliente, DATOS, EMAIL, owner_nombre="  Lucía   Gómez ", actor_id=ACTOR)
    assert cliente.nombres == [NOMBRE]
    assert _vinculos(conn)[0][1][2] == NOMBRE  # queda como nombre de la persona en ese negocio
    assert "Lucía" not in repr(conn.auditorias())


async def test_create_tenant_invite_falla_guarda_el_nombre_pendiente_pero_no_lo_audita():
    conn = _conn_creacion()
    await create_tenant(
        PoolFalso(conn),
        ClienteAuthFalso(falla=True),
        DATOS,
        EMAIL,
        owner_nombre="  Lucía   Gómez ",
        actor_id=ACTOR,
    )
    (guardado,) = _guardados(conn)
    assert "pending_invite_name" in guardado[0] and guardado[1][2] == NOMBRE
    assert "Lucía" not in repr(conn.auditorias())


async def test_reenviar_invitacion_usa_el_nombre_guardado_si_no_se_pasa_uno():
    cliente = ClienteAuthFalso()
    await reenviar_invitacion(
        PoolFalso(ConexionFalsa(respuestas=_owner(nombre=NOMBRE)), ConexionFalsa()), cliente, TENANT, actor_id=ACTOR
    )
    assert cliente.nombres == [NOMBRE]


async def test_reenviar_invitacion_nombre_nuevo_reemplaza_al_guardado_y_si_falla_queda_guardado():
    cliente = ClienteAuthFalso(falla=True)
    conn2 = ConexionFalsa()
    res = await reenviar_invitacion(
        PoolFalso(ConexionFalsa(respuestas=_owner(nombre="Otro Nombre")), conn2),
        cliente,
        TENANT,
        owner_nombre=NOMBRE,
        actor_id=ACTOR,
    )
    assert res.estado == "invite_pendiente"
    assert cliente.nombres == [NOMBRE]
    (guardado,) = _guardados(conn2)
    assert guardado[1][2] == NOMBRE
    assert "Lucía" not in repr(conn2.auditorias())


async def test_reenviar_invitacion_fallida_sin_nombre_nuevo_conserva_el_guardado():
    conn2 = ConexionFalsa()
    await reenviar_invitacion(
        PoolFalso(ConexionFalsa(respuestas=_owner(nombre=NOMBRE)), conn2),
        ClienteAuthFalso(falla=True),
        TENANT,
        actor_id=ACTOR,
    )
    (guardado,) = _guardados(conn2)
    assert guardado[1][2] == NOMBRE


NOMBRES_INVALIDOS = [None, "", "   ", 5, "x" * 121, "con" + chr(0) + "nulo"]


@pytest.mark.parametrize("nombre", NOMBRES_INVALIDOS, ids=repr)
async def test_create_tenant_nombre_invalido_no_toca_la_base_ni_invita_ni_repite_el_valor(nombre):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos) as e:
        await create_tenant(pool, cliente, DATOS, EMAIL, owner_nombre=nombre, actor_id=ACTOR)
    assert pool.usadas == [] and cliente.invitados == []
    if isinstance(nombre, str) and len(nombre.strip()) > 3:
        assert nombre.strip() not in str(e.value)


async def test_reenviar_invitacion_envia_el_nombre_si_se_pasa_y_si_no_invita_sin_nombre():
    cliente = ClienteAuthFalso()
    await reenviar_invitacion(
        PoolFalso(ConexionFalsa(respuestas=_owner()), ConexionFalsa()),
        cliente,
        TENANT,
        owner_nombre=NOMBRE,
        actor_id=ACTOR,
    )
    await reenviar_invitacion(
        PoolFalso(ConexionFalsa(respuestas=_owner()), ConexionFalsa()), cliente, TENANT, actor_id=ACTOR
    )
    assert cliente.nombres == [NOMBRE, None]


async def test_reenviar_invitacion_nombre_invalido_no_toca_la_base():
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos):
        await reenviar_invitacion(pool, cliente, TENANT, owner_nombre="   ", actor_id=ACTOR)
    assert pool.usadas == [] and cliente.invitados == []


@pytest.mark.parametrize("slug", ["precios", "admin", "reservas-api", "login", "bot"])
async def test_alta_rechaza_un_slug_reservado_sin_tocar_la_base_ni_invitar(slug):
    pool, cliente = PoolFalso(), ClienteAuthFalso()
    with pytest.raises(DatosTenantInvalidos, match="reservado"):
        await create_tenant(
            pool, cliente, {"name": "Negocio", "slug": slug}, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR
        )
    assert pool.usadas == [] and cliente.invitados == []


async def test_slug_anterior_vigente_de_otro_negocio_es_slug_en_uso_y_no_invita():
    class ChoqueDelTrigger(Exception):
        sqlstate = "23505"

    paso1 = ConexionFalsa(
        falla_en=("insert into public.tenants", ChoqueDelTrigger("slug en uso como enlace anterior de otro negocio"))
    )
    cliente = ClienteAuthFalso()
    with pytest.raises(SlugEnUso):
        await create_tenant(PoolFalso(paso1), cliente, DATOS, EMAIL, owner_nombre=NOMBRE, actor_id=ACTOR)
    assert paso1.sqls()[-1] == "ROLLBACK"
    assert cliente.invitados == []
