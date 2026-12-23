"""Reset del TOTP del owner con base y Auth Admin API simuladas: validaciones, auditoría y fallos de la dependencia."""

import uuid

import pytest
from platform_auth import ErrorFactoresMfa

from platform_admin import (
    FactoresNoDisponibles,
    MotivoInvalido,
    OwnerSinCuenta,
    TenantNoEncontrado,
    UsuarioNoEsOwner,
    resetear_totp_owner,
)
from platform_admin.reset_totp import MOTIVO_MAXIMO
from platform_admin.tests.falsos import ConexionFalsa, PoolFalso

TENANT = uuid.uuid4()
OWNER = uuid.uuid4()
CUENTA = uuid.uuid4()
ACTOR = uuid.uuid4()


class AuthFalso:
    def __init__(self, factores=(), falla_listar=False, falla_borrar=False, ya_borrados=()):
        self.factores = list(factores)
        self.falla_listar = falla_listar
        self.falla_borrar = falla_borrar
        self.ya_borrados = set(ya_borrados)
        self.borrados: list[tuple[uuid.UUID, str]] = []

    async def listar_factores_totp(self, auth_user_id):
        if self.falla_listar:
            raise ErrorFactoresMfa("simulado")
        return list(self.factores)

    async def eliminar_factor(self, auth_user_id, factor_id):
        if self.falla_borrar:
            raise ErrorFactoresMfa("simulado")
        if factor_id in self.ya_borrados:
            return False
        self.borrados.append((auth_user_id, factor_id))
        return True


def _conn(*, tenant=1, owner=None):
    owner = {"id": OWNER, "auth_user_id": CUENTA} if owner is None else owner
    return ConexionFalsa(respuestas={"from public.tenants": tenant, "from public.tenant_users": owner or None})


def _pool(*conns):
    return PoolFalso(*conns)


async def _reset(pool, auth, motivo="Llame al telefono del alta", **kw):
    return await resetear_totp_owner(pool, auth, TENANT, motivo, actor_id=ACTOR, **kw)


async def test_borra_los_factores_y_audita_antes_y_despues_sin_secretos():
    f1, f2 = str(uuid.uuid4()), str(uuid.uuid4())
    auth = AuthFalso([f1, f2])
    pool = _pool(_conn(), _conn())
    res = await _reset(pool, auth)
    assert res.factores_eliminados == 2 and res.usuario_id == OWNER and res.tenant_id == TENANT
    assert auth.borrados == [(CUENTA, f1), (CUENTA, f2)]
    acciones = [a[0] for c in pool.usadas for a in c.auditorias()]
    assert acciones == ["owner_totp_reset_requested", "owner_totp_reset"]
    textos = str([c.comandos for c in pool.usadas])
    assert f1 not in textos and f2 not in textos
    assert "Llame al telefono del alta" in textos  # el motivo sí queda


async def test_el_motivo_se_recorta_y_sin_factores_es_cero_pero_igual_se_audita():
    pool = _pool(_conn(), _conn())
    res = await _reset(pool, AuthFalso(), motivo="  motivo  ")
    assert res.factores_eliminados == 0
    assert '"motivo": "motivo"' in pool.usadas[0].auditorias()[0][3]


@pytest.mark.parametrize("motivo", [None, "", "   ", "\n\t", 5, ["x"], {"a": 1}, True, "x" * (MOTIVO_MAXIMO + 1)])
async def test_motivo_invalido_no_toca_nada(motivo):
    auth = AuthFalso([str(uuid.uuid4())])
    pool = _pool()  # cualquier acquire fallaría
    with pytest.raises(MotivoInvalido):
        await _reset(pool, auth, motivo=motivo)
    assert auth.borrados == [] and pool.usadas == []


async def test_motivo_en_el_borde_del_largo_se_acepta():
    pool = _pool(_conn(), _conn())
    res = await _reset(pool, AuthFalso(), motivo="x" * MOTIVO_MAXIMO)
    assert res.factores_eliminados == 0


async def test_tenant_inexistente():
    auth = AuthFalso([str(uuid.uuid4())])
    pool = _pool(_conn(tenant=None))
    with pytest.raises(TenantNoEncontrado):
        await _reset(pool, auth)
    assert auth.borrados == []


async def test_usuario_que_no_es_owner_o_de_otro_negocio():
    auth = AuthFalso([str(uuid.uuid4())])
    conn = ConexionFalsa(respuestas={"from public.tenants": 1})  # tenant_users no devuelve fila
    pool = _pool(conn)
    with pytest.raises(UsuarioNoEsOwner):
        await _reset(pool, auth, usuario_id=uuid.uuid4())
    assert auth.borrados == [] and conn.auditorias() == []
    sql, args = conn.con("from public.tenant_users")[0]
    assert "is_owner" in sql and args == (TENANT, conn.con("from public.tenant_users")[0][1][1])


async def test_negocio_sin_owner_es_usuario_no_es_owner():
    conn = ConexionFalsa(respuestas={"from public.tenants": 1})
    with pytest.raises(UsuarioNoEsOwner):
        await _reset(_pool(conn), AuthFalso())


async def test_owner_sin_cuenta_vinculada():
    auth = AuthFalso([str(uuid.uuid4())])
    pool = _pool(_conn(owner={"id": OWNER, "auth_user_id": None}))
    with pytest.raises(OwnerSinCuenta):
        await _reset(pool, auth)
    assert auth.borrados == []


async def test_falla_de_la_auth_api_al_listar_es_error_de_dominio_y_deja_la_auditoria_del_fallo():
    pool = _pool(_conn(), _conn())
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso(falla_listar=True))
    acciones = [a[0] for c in pool.usadas for a in c.auditorias()]
    assert acciones == ["owner_totp_reset_requested", "owner_totp_reset_failed"]


async def test_falla_al_borrar_es_error_de_dominio():
    pool = _pool(_conn(), _conn())
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso([str(uuid.uuid4())], falla_borrar=True))


async def test_si_tambien_falla_la_auditoria_del_fallo_igual_sale_el_error_de_dominio():
    pool = _pool(_conn())  # no hay segunda conexion: el acquire de la auditoria del fallo revienta
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso(falla_listar=True))


async def test_un_factor_que_otro_reset_ya_borro_no_cuenta_ni_falla():
    ya, nuevo = str(uuid.uuid4()), str(uuid.uuid4())
    pool = _pool(_conn(), _conn())
    res = await _reset(pool, AuthFalso([ya, nuevo], ya_borrados=[ya]))
    assert res.factores_eliminados == 1


async def test_el_actor_es_el_de_la_llamada():
    pool = _pool(_conn(), _conn())
    await _reset(pool, AuthFalso())
    assert any(
        str(ACTOR) in str(args) for sql, args in pool.usadas[0].comandos if "set_config" in sql or "actor" in sql
    )
