"""Reset del TOTP del owner con base y Auth Admin API simuladas: validaciones, auditoría y fallos de la dependencia."""

import asyncio
import uuid

import pytest
from platform_auth import ErrorFactoresMfa

from platform_admin import (
    FactoresNoDisponibles,
    MotivoInvalido,
    OwnerSinCuenta,
    SesionesNoCerradas,
    SesionesNoCerradasTrasBorrar,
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


def _conn(*, tenant=1, owner=None, sesiones=0, otras=()):
    owner = {"id": OWNER, "auth_user_id": CUENTA} if owner is None else owner
    return ConexionFalsa(
        respuestas={
            "tu.auth_user_id = $1": list(otras),
            "from public.tenants": tenant,
            "from public.tenant_users": owner or None,
            "revoke_user_sessions": sesiones,
        }
    )


def _pool(*conns):
    return PoolFalso(*conns)


async def _reset(pool, auth, motivo="Llame al telefono del alta", **kw):
    return await resetear_totp_owner(pool, auth, TENANT, motivo, actor_id=ACTOR, **kw)


async def test_borra_los_factores_y_audita_antes_y_despues_sin_secretos():
    f1, f2 = str(uuid.uuid4()), str(uuid.uuid4())
    auth = AuthFalso([f1, f2])
    pool = _pool(_conn(), _conn(sesiones=1), _conn(), _conn())
    res = await _reset(pool, auth)
    assert res.factores_eliminados == 2 and res.usuario_id == OWNER and res.tenant_id == TENANT
    assert auth.borrados == [(CUENTA, f1), (CUENTA, f2)]
    acciones = [a[0] for c in pool.usadas for a in c.auditorias()]
    assert acciones == ["owner_totp_reset_requested", "owner_totp_reset"]
    textos = str([c.comandos for c in pool.usadas])
    assert f1 not in textos and f2 not in textos
    assert "Llame al telefono del alta" in textos  # el motivo sí queda


async def test_el_motivo_se_recorta_y_sin_factores_es_cero_pero_igual_se_audita():
    pool = _pool(_conn(), _conn(sesiones=1), _conn(), _conn())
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
    pool = _pool(_conn(), _conn(sesiones=1), _conn(), _conn())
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
    pool = _pool(_conn(), _conn(sesiones=1), _conn())
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso(falla_listar=True))
    acciones = [a[0] for c in pool.usadas for a in c.auditorias()]
    assert acciones == ["owner_totp_reset_requested", "owner_totp_reset_failed"]


async def test_falla_al_borrar_es_error_de_dominio():
    pool = _pool(_conn(), _conn(sesiones=1), _conn())
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso([str(uuid.uuid4())], falla_borrar=True))


async def test_si_tambien_falla_la_auditoria_del_fallo_igual_sale_el_error_de_dominio():
    pool = _pool(_conn(), _conn(sesiones=1))  # no hay tercera conexion: el acquire de la auditoria del fallo revienta
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso(falla_listar=True))


async def test_un_factor_que_otro_reset_ya_borro_no_cuenta_ni_falla():
    ya, nuevo = str(uuid.uuid4()), str(uuid.uuid4())
    pool = _pool(_conn(), _conn(sesiones=1), _conn(), _conn())
    res = await _reset(pool, AuthFalso([ya, nuevo], ya_borrados=[ya]))
    assert res.factores_eliminados == 1


async def test_el_actor_es_el_de_la_llamada():
    pool = _pool(_conn(), _conn(sesiones=1), _conn(), _conn())
    await _reset(pool, AuthFalso())
    assert any(
        str(ACTOR) in str(args) for sql, args in pool.usadas[0].comandos if "set_config" in sql or "actor" in sql
    )


def _auditoria(pool, accion):
    return [a for c in pool.usadas for a in c.auditorias() if a[0] == accion]


async def test_cierra_las_sesiones_del_owner_y_lo_deja_en_el_resultado_y_en_la_auditoria():
    pool = _pool(_conn(), _conn(sesiones=3), _conn(sesiones=2), _conn())
    res = await _reset(pool, AuthFalso([str(uuid.uuid4())]))
    assert res.sesiones_cerradas == 5  # 3 del primer cierre y 2 del segundo
    for conn in (pool.usadas[1], pool.usadas[2]):
        llamadas = conn.con("revoke_user_sessions")
        assert len(llamadas) == 1 and llamadas[0][1] == (CUENTA,)  # solo la cuenta del owner indicado
    meta = _auditoria(pool, "owner_totp_reset")[0][3]
    assert '"sesiones_cerradas": 5' in meta
    assert "token" not in meta


async def test_sin_sesiones_abiertas_es_cero_y_no_falla():
    pool = _pool(_conn(), _conn(sesiones=0), _conn(sesiones=0), _conn())
    res = await _reset(pool, AuthFalso())
    assert res.sesiones_cerradas == 0 and res.factores_eliminados == 0


async def test_las_sesiones_se_cierran_antes_de_borrar_los_factores():
    orden: list[str] = []

    class AuthOrden(AuthFalso):
        async def listar_factores_totp(self, auth_user_id):
            orden.append("factores")
            return await super().listar_factores_totp(auth_user_id)

    conn = _conn(sesiones=1)
    original = conn.fetchval

    async def fetchval(sql, *args):
        if "revoke_user_sessions" in sql:
            orden.append("sesiones")
        return await original(sql, *args)

    conn.fetchval = fetchval
    await _reset(_pool(_conn(), conn, _conn(), _conn()), AuthOrden())
    assert orden == ["sesiones", "factores"]


async def test_si_falla_el_cierre_de_sesiones_no_se_borra_ningun_factor_y_queda_el_rastro_sin_datos_personales():
    auth = AuthFalso([str(uuid.uuid4())])
    rota = ConexionFalsa(falla_en=("revoke_user_sessions", RuntimeError("detalle interno con jose@correo.invalid")))
    pool = _pool(_conn(), rota, _conn())
    with pytest.raises(SesionesNoCerradas) as info:
        await _reset(pool, auth)
    assert not isinstance(info.value, SesionesNoCerradasTrasBorrar)
    assert auth.borrados == []
    assert [a[0] for c in pool.usadas for a in c.auditorias()] == [
        "owner_totp_reset_requested",
        "owner_totp_reset_failed",
    ]
    assert "jose@correo.invalid" not in str(info.value) and "jose@correo.invalid" not in str(pool.usadas[2].comandos)
    assert '"paso": "sesiones"' in _auditoria(pool, "owner_totp_reset_failed")[0][3]


@pytest.mark.parametrize("devuelto", [None, -1, "2", 1.5, True])
async def test_una_respuesta_inesperada_de_la_base_no_se_toma_por_exito(devuelto):
    auth = AuthFalso([str(uuid.uuid4())])
    pool = _pool(_conn(), _conn(sesiones=devuelto), _conn())
    with pytest.raises(SesionesNoCerradas):
        await _reset(pool, auth)
    assert auth.borrados == []


async def test_si_falla_el_borrado_de_factores_las_sesiones_ya_estan_cerradas_y_el_reintento_completa():
    f = str(uuid.uuid4())
    pool = _pool(_conn(), _conn(sesiones=2), _conn())
    with pytest.raises(FactoresNoDisponibles):
        await _reset(pool, AuthFalso([f], falla_borrar=True))
    meta = _auditoria(pool, "owner_totp_reset_failed")[0][3]
    assert '"paso": "factores"' in meta and '"sesiones_cerradas": 2' in meta
    # Reintento: ya no hay sesiones y el factor se borra.
    auth = AuthFalso([f])
    res = await _reset(_pool(_conn(), _conn(sesiones=0), _conn(sesiones=0), _conn()), auth)
    assert res.factores_eliminados == 1 and res.sesiones_cerradas == 0


async def test_dos_resets_simultaneos_del_mismo_owner_terminan_bien_y_borran_los_factores_una_sola_vez():
    f1, f2 = str(uuid.uuid4()), str(uuid.uuid4())
    auth = AuthFalso([f1, f2])
    pool = _pool(*[_conn(sesiones=1) for _ in range(8)])
    primero, segundo = await asyncio.gather(_reset(pool, auth), _reset(pool, auth))
    assert primero.usuario_id == segundo.usuario_id == OWNER
    acciones = [a[0] for c in pool.usadas for a in c.auditorias()]
    assert acciones.count("owner_totp_reset") == 2 and "owner_totp_reset_failed" not in acciones


class AuthExplota(AuthFalso):
    """Auth Admin API que falla con una excepción cualquiera (red, timeout, respuesta rara)."""

    def __init__(self, error, donde):
        super().__init__([str(uuid.uuid4())])
        self.error = error
        self.donde = donde

    async def listar_factores_totp(self, auth_user_id):
        if self.donde == "listar":
            raise self.error
        return await super().listar_factores_totp(auth_user_id)

    async def eliminar_factor(self, auth_user_id, factor_id):
        if self.donde == "borrar":
            raise self.error
        return await super().eliminar_factor(auth_user_id, factor_id)


@pytest.mark.parametrize("donde", ["listar", "borrar"])
@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("detalle con jose@correo.invalid"),
        ConnectionError("red caida"),
        KeyError("campo"),
        ValueError("respuesta inesperada"),
        RuntimeError("cualquier cosa"),
    ],
)
async def test_cualquier_excepcion_de_la_auth_api_es_error_de_dominio_y_nunca_filtra_detalle(error, donde):
    pool = _pool(_conn(), _conn(sesiones=1), _conn())
    with pytest.raises(FactoresNoDisponibles) as info:
        await _reset(pool, AuthExplota(error, donde))
    assert "jose@correo.invalid" not in str(info.value)
    assert [a[0] for c in pool.usadas for a in c.auditorias()] == [
        "owner_totp_reset_requested",
        "owner_totp_reset_failed",
    ]
    assert '"paso": "factores"' in _auditoria(pool, "owner_totp_reset_failed")[0][3]


async def test_las_sesiones_se_vuelven_a_cerrar_despues_de_borrar_los_factores():
    orden: list[str] = []

    class AuthOrden(AuthFalso):
        async def eliminar_factor(self, auth_user_id, factor_id):
            orden.append("borrado")
            return await super().eliminar_factor(auth_user_id, factor_id)

    def con_registro(conn):
        original = conn.fetchval

        async def fetchval(sql, *args):
            if "revoke_user_sessions" in sql:
                orden.append("sesiones")
            return await original(sql, *args)

        conn.fetchval = fetchval
        return conn

    pool = _pool(_conn(), con_registro(_conn(sesiones=1)), con_registro(_conn(sesiones=1)), _conn())
    await _reset(pool, AuthOrden([str(uuid.uuid4())]))
    assert orden == ["sesiones", "borrado", "sesiones"]


async def test_si_falla_el_segundo_cierre_es_error_de_dominio_con_rastro_y_el_reintento_lo_completa():
    f = str(uuid.uuid4())
    rota = ConexionFalsa(falla_en=("revoke_user_sessions", RuntimeError("detalle interno")))
    pool = _pool(_conn(), _conn(sesiones=1), rota, _conn())
    auth = AuthFalso([f])
    with pytest.raises(SesionesNoCerradasTrasBorrar):
        await _reset(pool, auth)
    assert auth.borrados == [(CUENTA, f)]
    meta = _auditoria(pool, "owner_totp_reset_failed")[0][3]
    assert '"paso": "sesiones_final"' in meta and '"factores_eliminados": 1' in meta
    assert _auditoria(pool, "owner_totp_reset") == []
    # Reintento: no quedan factores; vuelve a cerrar y termina bien.
    res = await _reset(_pool(_conn(), _conn(sesiones=0), _conn(sesiones=1), _conn()), AuthFalso())
    assert res.factores_eliminados == 0 and res.sesiones_cerradas == 1


async def test_una_respuesta_inesperada_del_segundo_cierre_no_se_toma_por_exito():
    pool = _pool(_conn(), _conn(sesiones=1), _conn(sesiones=None), _conn())
    with pytest.raises(SesionesNoCerradasTrasBorrar):
        await _reset(pool, AuthFalso([str(uuid.uuid4())]))
    assert _auditoria(pool, "owner_totp_reset") == []


# --- Fallos después de borrar: la excepción dice a quién avisar ------------------------------------------------------


class AuthParcial(AuthFalso):
    """Borra el primer factor y falla con el segundo."""

    async def eliminar_factor(self, auth_user_id, factor_id):
        if self.borrados:
            raise ErrorFactoresMfa("simulado")
        return await super().eliminar_factor(auth_user_id, factor_id)


async def test_si_el_borrado_falla_a_medias_la_excepcion_trae_la_cuenta_y_cuantos_se_borraron():
    f1, f2 = str(uuid.uuid4()), str(uuid.uuid4())
    auth = AuthParcial([f1, f2])
    with pytest.raises(FactoresNoDisponibles) as e:
        await _reset(_pool(_conn(), _conn(sesiones=1), _conn()), auth)
    assert auth.borrados == [(CUENTA, f1)]
    assert e.value.auth_user_id == CUENTA and e.value.factores_borrados == 1


async def test_si_falla_el_borrado_sin_haber_borrado_nada_no_hay_nadie_a_quien_avisar():
    with pytest.raises(FactoresNoDisponibles) as e:
        await _reset(_pool(_conn(), _conn(sesiones=1), _conn()), AuthFalso([str(uuid.uuid4())], falla_borrar=True))
    assert e.value.factores_borrados == 0


async def test_si_falla_el_segundo_cierre_la_excepcion_trae_la_cuenta_y_los_factores_borrados():
    rota = ConexionFalsa(falla_en=("revoke_user_sessions", RuntimeError("detalle interno")))
    with pytest.raises(SesionesNoCerradasTrasBorrar) as e:
        await _reset(_pool(_conn(), _conn(sesiones=1), rota, _conn()), AuthFalso([str(uuid.uuid4())]))
    assert e.value.auth_user_id == CUENTA and e.value.factores_borrados == 1


async def test_si_falla_el_registro_final_la_excepcion_trae_la_cuenta_y_los_factores_borrados():
    f = str(uuid.uuid4())
    sin_registro = ConexionFalsa(falla_en=("write_audit_log", RuntimeError("detalle interno")))
    auth = AuthFalso([f])
    with pytest.raises(RuntimeError) as e:
        await _reset(_pool(_conn(), _conn(sesiones=1), _conn(sesiones=0), sin_registro), auth)
    assert auth.borrados == [(CUENTA, f)]
    assert e.value.auth_user_id == CUENTA and e.value.factores_borrados == 1  # type: ignore[attr-defined]


async def test_si_falla_el_registro_final_sin_factores_borrados_no_hay_a_quien_avisar():
    sin_registro = ConexionFalsa(falla_en=("write_audit_log", RuntimeError("detalle interno")))
    with pytest.raises(RuntimeError) as e:
        await _reset(_pool(_conn(), _conn(sesiones=1), _conn(sesiones=0), sin_registro), AuthFalso())
    assert not hasattr(e.value, "factores_borrados")


# --- Cuenta compartida entre negocios -------------------------------------------------------------------------------

OTRO_NEGOCIO = uuid.uuid4()
OTRA_FILA = uuid.uuid4()
OTRAS = ({"id": OTRA_FILA, "tenant_id": OTRO_NEGOCIO},)


def _filas(pool):
    """(acción, entidad, metadata, negocio) de cada fila de auditoría escrita."""
    return [(a[0], a[2], a[3], a[-1]) for c in pool.usadas for a in c.auditorias()]


def _en_otro(pool):
    return [f for f in _filas(pool) if f[0] == "account_totp_reset"]


async def test_una_cuenta_compartida_deja_una_fila_en_el_otro_negocio_sin_nombrar_al_primero():
    pool = _pool(_conn(otras=OTRAS), _conn(sesiones=1), _conn(), _conn())
    res = await _reset(pool, AuthFalso([str(uuid.uuid4())]), motivo="llamada a Estética Sol")
    assert res.otros_negocios == 1
    ((_, entidad, meta, negocio),) = _en_otro(pool)
    assert (entidad, negocio) == (OTRA_FILA, OTRO_NEGOCIO)
    assert "Sol" not in meta and str(TENANT) not in meta and str(OWNER) not in meta
    assert "sesiones" not in meta and '"factores_eliminados": 1' in meta


async def test_sin_otros_negocios_la_cuenta_informa_cero():
    res = await _reset(_pool(_conn(), _conn(sesiones=1), _conn(), _conn()), AuthFalso())
    assert res.otros_negocios == 0


async def test_solo_cuentan_las_pertenencias_aceptadas_de_negocios_no_purgados():
    primera = _conn()
    await _reset(_pool(primera, _conn(), _conn(), _conn()), AuthFalso())
    ((sql, args),) = primera.con("tu.auth_user_id = $1")
    assert "aceptada_at is not null" in sql and "'purged'" in sql and args == (CUENTA, TENANT)


async def test_si_no_se_cerro_ni_se_borro_nada_el_otro_negocio_no_se_entera():
    rota = ConexionFalsa(falla_en=("revoke_user_sessions", RuntimeError("x")))
    pool = _pool(_conn(otras=OTRAS), rota, _conn())
    with pytest.raises(SesionesNoCerradas):
        await _reset(pool, AuthFalso([str(uuid.uuid4())]))
    assert _en_otro(pool) == []


@pytest.mark.parametrize("falla", ["factores", "sesiones_final"])
async def test_un_reset_a_medias_tambien_queda_en_el_otro_negocio(falla):
    f1, f2 = str(uuid.uuid4()), str(uuid.uuid4())
    if falla == "factores":
        pool = _pool(_conn(otras=OTRAS), _conn(sesiones=1), _conn(), _conn())
        auth, error = AuthParcial([f1, f2]), FactoresNoDisponibles
    else:
        rota = ConexionFalsa(falla_en=("revoke_user_sessions", RuntimeError("x")))
        pool = _pool(_conn(otras=OTRAS), _conn(sesiones=1), rota, _conn(), _conn())
        auth, error = AuthFalso([f1]), SesionesNoCerradasTrasBorrar
    with pytest.raises(error):
        await _reset(pool, auth)
    ((_, _, meta, negocio),) = _en_otro(pool)
    assert negocio == OTRO_NEGOCIO and "motivo" not in meta
