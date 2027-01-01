"""`invitar_staff` con una base y un cliente de Auth Admin simulados (la base real se prueba en integración).

La base simulada aplica las escrituras solo al COMMIT y las descarta en el ROLLBACK, igual que Postgres.
"""

import re
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_tenancy.testing import TransaccionPorExecute

from platform_auth import (
    EmailInvalido,
    ErrorInvitacion,
    NoEsOwner,
    NombreInvalido,
    PermisoDesconocido,
    StaffYaEnEsteNegocio,
    invitar_staff,
    sesion_dashboard_en_vivo,
)
from platform_auth.identidad import IdentidadDashboard
from platform_auth.sesion import SesionDashboard

PERMISOS_BASE = ["view_bookings", "approve_bookings", "edit_prices", "manage_staff"]


def _fila_del_insert(sql, args):
    """Las columnas que escribe el alta, con el valor de cada una (el parámetro o el literal de la sentencia)."""
    columnas, valores = re.search(r"\((.*?)\)\s*values\s*\((.*)\)\s*on conflict", sql, re.DOTALL).groups()
    return {
        c.strip(): args[int(v.strip()[1:]) - 1] if v.strip().startswith("$") else v.strip()
        for c, v in zip(columnas.split(","), valores.split(","), strict=True)
    }


class _ConnViva:
    """Responde la lectura en vivo de la sesión a partir de la fila que dejó escrita el alta."""

    def __init__(self, fila):
        self.fila = fila

    async def fetchrow(self, sql, negocio, user_id):
        assert (negocio, user_id) == (self.fila["tenant_id"], self.fila["auth_user_id"])
        return {
            "status": "active",
            "is_owner": self.fila["is_owner"] == "true",
            "is_active": self.fila["is_active"] == "true",
            "aceptada": self.fila.get("aceptada_at") is not None,
        }


class _BaseFalsa:
    def __init__(self, *, es_owner=True):
        self.es_owner = es_owner
        self.tenant_users: dict[uuid.UUID, uuid.UUID] = {}  # auth_user_id -> tenant_user_id
        self.filas: dict[uuid.UUID, dict] = {}  # auth_user_id -> columnas que escribió el alta
        self.permisos: set[tuple[uuid.UUID, str]] = set()
        self.auditoria: list[tuple] = []
        self.fallar_insert_una_vez = False
        self.cuentas: dict[str, uuid.UUID] = {}  # email -> cuenta de Auth ya existente
        # estado de la fila de este negocio, por cuenta (lo que no está acá es: activa y aceptada)
        self.estados: dict[uuid.UUID, dict] = {}
        # cuentas cuya fila en este negocio muestra otro email, y filas de otra cuenta (o sin cuenta) con el pedido
        self.email_desconocido: set[uuid.UUID] = set()
        self.conocidas_ajenas: list[dict] = []
        self.sin_cuenta: list[tuple] = []  # las invitaciones sin cuenta que se insertaron
        self.sql: list[str] = []


class _Conn(TransaccionPorExecute):
    def __init__(self, base: _BaseFalsa):
        self.base = base
        self._pendiente: list = []

    async def execute(self, sql, *args):
        self.base.sql.append(sql)
        if sql == "COMMIT":
            for aplicar in self._pendiente:
                aplicar()
        if sql in ("COMMIT", "ROLLBACK"):
            self._pendiente = []
        if "insert into public.tenant_user_permissions" in sql:
            tu_id, claves = args[0], args[1]
            self._pendiente.append(lambda: self.base.permisos.update((tu_id, c) for c in claves))

    async def fetch(self, sql, *args):
        self.base.sql.append(sql)
        if "from public.permissions" in sql:
            return [{"key": k} for k in PERMISOS_BASE]
        if "get_tenant_staff_identity" in sql:
            cuenta = args[2]
            propias = []
            if cuenta in self.base.tenant_users and cuenta not in self.base.email_desconocido:
                estado = {"is_active": True, "aceptada": True, **self.base.estados.get(cuenta, {})}
                propias = [{"id": self.base.tenant_users[cuenta], "auth_user_id": cuenta, "is_owner": False, **estado}]
            return propias + self.base.conocidas_ajenas
        raise AssertionError(f"fetch inesperado: {sql}")

    async def fetchrow(self, sql, *args):
        self.base.sql.append(sql)
        if "insert into public.tenant_users" in sql and "pending_invite_email" in sql:
            nuevo = uuid.uuid4()
            self._pendiente.append(lambda: self.base.sin_cuenta.append((nuevo, *args[1:])))
            return {"id": nuevo}
        if "insert into public.tenant_users" in sql:
            if self.base.fallar_insert_una_vez:
                self.base.fallar_insert_una_vez = False
                raise RuntimeError("caída de la base")
            auth_id = args[1]
            if auth_id in self.base.tenant_users:
                return None  # on conflict (tenant_id, auth_user_id) do nothing: reintento en el mismo negocio
            nuevo = uuid.uuid4()
            fila = _fila_del_insert(sql, args)
            self._pendiente.append(lambda: self.base.filas.__setitem__(auth_id, fila))
            self._pendiente.append(lambda: self.base.tenant_users.__setitem__(auth_id, nuevo))
            return {"id": nuevo}
        if "from public.tenant_users" in sql and "aceptada_at is not null as aceptada" in sql:
            auth_id = args[1]
            existente = self.base.tenant_users.get(auth_id)
            if existente is None:
                return None
            return {"id": existente, "is_active": True, "aceptada": True, **self.base.estados.get(auth_id, {})}
        if "from public.tenant_users" in sql and "auth_user_id = $2" in sql and "is_owner" in sql:
            return {"is_owner": self.base.es_owner, "is_active": True, "tiene": False}
        raise AssertionError(f"fetchrow inesperado: {sql}")

    async def fetchval(self, sql, *args):
        self.base.sql.append(sql)
        if "buscar_cuenta_por_email" in sql:
            return self.base.cuentas.get(args[0])
        if "write_audit_log" in sql:
            self.base.auditoria.append(args)
            return uuid.uuid4()
        raise AssertionError(f"fetchval inesperado: {sql}")


class _Pool:
    def __init__(self, base):
        self.base = base

    @asynccontextmanager
    async def acquire(self):
        yield _Conn(self.base)


class _ClienteFalso:
    def __init__(self, *, fallos=0, reintentable=True):
        self.fallos = fallos
        self.reintentable = reintentable
        self.llamadas: list[str] = []
        self.nombres: list[str | None] = []
        self.ids: dict[str, uuid.UUID] = {}
        self.confirmadas: set[str] = set()  # emails con la cuenta ya confirmada: la API no vuelve a invitar

    async def invitar_por_email(self, email: str, nombre: str | None = None) -> uuid.UUID:
        self.llamadas.append(email)
        self.nombres.append(nombre)
        if self.fallos:
            self.fallos -= 1
            raise ErrorInvitacion("la API falló", reintentable=self.reintentable)
        if email in self.confirmadas:
            raise ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
        return self.ids.setdefault(email, uuid.uuid4())


def _sesion():
    return SesionDashboard(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), is_owner=True, aal="aal2", identidad=None)


async def _invitar(
    base, cliente, email="Nueva@Ejemplo.invalid", permisos=("view_bookings", "approve_bookings"), nombre="Ana Pérez"
):
    return await invitar_staff(
        email, list(permisos), nombre=nombre, sesion=_sesion(), pool=_Pool(base), cliente=cliente
    )


async def test_owner_invita_crea_el_tenant_user_con_sus_permisos_y_llama_a_la_api():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    r = await _invitar(base, cliente)
    assert r.creado is True
    assert base.tenant_users == {r.auth_user_id: r.tenant_user_id}
    assert base.permisos == {(r.tenant_user_id, "view_bookings"), (r.tenant_user_id, "approve_bookings")}
    assert cliente.llamadas == ["nueva@ejemplo.invalid"]  # normalizado


async def test_la_invitacion_deja_la_pertenencia_aceptada_y_esa_cuenta_entra_al_panel():
    base = _BaseFalsa()
    r = await _invitar(base, _ClienteFalso())
    fila = base.filas[r.auth_user_id]
    assert fila.get("aceptada_at") is not None
    identidad = IdentidadDashboard(
        user_id=r.auth_user_id,
        is_owner=False,
        is_platform_admin=False,
        aal="aal1",
        tiene_negocio=True,
        negocio_pedido=fila["tenant_id"],
    )
    sesion = await sesion_dashboard_en_vivo(_ConnViva(fila), identidad)
    assert sesion.tenant_id == fila["tenant_id"] and sesion.is_owner is False


async def test_si_la_api_falla_no_queda_ningun_tenant_user_y_el_error_es_reintentable():
    base, cliente = _BaseFalsa(), _ClienteFalso(fallos=1)
    with pytest.raises(ErrorInvitacion) as e:
        await _invitar(base, cliente)
    assert e.value.reintentable is True
    assert base.tenant_users == {}
    assert base.permisos == set()
    assert base.auditoria == []


async def test_reintentar_tras_el_fallo_no_duplica():
    base, cliente = _BaseFalsa(), _ClienteFalso(fallos=1)
    with pytest.raises(ErrorInvitacion):
        await _invitar(base, cliente)
    r = await _invitar(base, cliente)
    assert len(base.tenant_users) == 1
    assert r.creado is True


async def test_reintentar_una_invitacion_ya_completada_no_duplica_ni_cambia_permisos():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    primera = await _invitar(base, cliente)
    segunda = await _invitar(base, cliente, permisos=("edit_prices",))
    assert segunda.creado is False
    assert segunda.tenant_user_id == primera.tenant_user_id
    assert len(base.tenant_users) == 1
    assert {k for (_, k) in base.permisos} == {"view_bookings", "approve_bookings"}


async def test_si_la_base_falla_despues_de_invitar_el_reintento_reusa_la_cuenta_sin_duplicar():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    base.fallar_insert_una_vez = True
    with pytest.raises(RuntimeError):
        await _invitar(base, cliente)
    assert base.tenant_users == {}
    r = await _invitar(base, cliente)
    assert len(base.tenant_users) == 1
    assert r.creado is True
    assert len(cliente.ids) == 1  # misma cuenta de Auth en ambos intentos


async def test_quien_no_es_owner_en_vivo_no_invita_y_la_api_no_se_llama():
    base, cliente = _BaseFalsa(es_owner=False), _ClienteFalso()
    with pytest.raises(NoEsOwner):
        await _invitar(base, cliente)
    assert cliente.llamadas == []
    assert base.tenant_users == {}


async def test_permiso_inexistente_se_rechaza_antes_de_llamar_a_la_api():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    with pytest.raises(PermisoDesconocido):
        await _invitar(base, cliente, permisos=("view_bookings", "borrar_todo"))
    assert cliente.llamadas == []


@pytest.mark.parametrize("email", ["", "sin-arroba", "a@b@c.invalid", "con espacio@x.invalid", "x@", "@x.invalid"])
async def test_email_invalido_se_rechaza_antes_de_llamar_a_la_api(email):
    base, cliente = _BaseFalsa(), _ClienteFalso()
    with pytest.raises(EmailInvalido):
        await _invitar(base, cliente, email=email)
    assert cliente.llamadas == []


async def test_error_permanente_de_la_api_no_es_reintentable_y_no_deja_filas():
    base, cliente = _BaseFalsa(), _ClienteFalso(fallos=1, reintentable=False)
    with pytest.raises(ErrorInvitacion) as e:
        await _invitar(base, cliente)
    assert e.value.reintentable is False
    assert base.tenant_users == {}


async def test_el_audit_no_lleva_el_email():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    await _invitar(base, cliente)
    assert len(base.auditoria) == 1
    assert "ejemplo.invalid" not in repr(base.auditoria[0])
    assert base.auditoria[0][0] == "staff_invited"


async def test_sin_permisos_asignados_es_valido():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    r = await _invitar(base, cliente, permisos=())
    assert r.creado is True
    assert base.permisos == set()


async def test_el_nombre_viaja_a_la_api_limpio():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    await _invitar(base, cliente, nombre="  Ana   Pérez \n")
    assert cliente.nombres == ["Ana Pérez"]


NOMBRES_INVALIDOS = [None, "", "   ", 5, "x" * 121, "con\x00nulo", "a\u202eb"]


@pytest.mark.parametrize("nombre", NOMBRES_INVALIDOS, ids=repr)
async def test_nombre_invalido_se_rechaza_antes_de_llamar_a_la_api_y_sin_repetir_el_valor(nombre):
    base, cliente = _BaseFalsa(), _ClienteFalso()
    with pytest.raises(NombreInvalido) as e:
        await _invitar(base, cliente, nombre=nombre)
    assert cliente.llamadas == []
    assert base.tenant_users == {}
    if isinstance(nombre, str) and len(nombre.strip()) > 3:
        assert nombre.strip() not in str(e.value)


async def test_el_audit_no_lleva_el_nombre():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    await _invitar(base, cliente, nombre="Zulema Rarísima")
    assert "Zulema" not in repr(base.auditoria)


def _con_cuenta_confirmada(email="ana@ejemplo.invalid"):
    """Una cuenta que ya existe y ya confirmó (la API no le manda otra invitación)."""
    base, cliente = _BaseFalsa(), _ClienteFalso()
    base.cuentas[email] = uuid.uuid4()
    cliente.confirmadas.add(email)
    return base, cliente


async def test_una_cuenta_nueva_queda_pendiente_hasta_confirmar_con_su_nombre_en_el_negocio():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    r = await _invitar(base, cliente, nombre="  Ana   Pérez ")
    fila = base.filas[r.auth_user_id]
    assert fila["display_name"] == "Ana Pérez" and fila["aceptada_at"] == "null"
    # la invitación ya salió por Supabase: no hay que mandarle además el aviso propio
    assert r.avisar_por_email is False and cliente.nombres == ["Ana Pérez"]


async def test_una_cuenta_existente_y_confirmada_queda_pendiente_de_aceptar():
    base, cliente = _con_cuenta_confirmada()
    r = await _invitar(base, cliente, email=" Ana@Ejemplo.invalid ", nombre="Ana en este local")
    assert (r.creado, r.avisar_por_email) == (True, True)
    assert r.auth_user_id == base.cuentas["ana@ejemplo.invalid"]
    fila = base.filas[r.auth_user_id]
    assert fila["aceptada_at"] == "null" and fila["display_name"] == "Ana en este local"
    assert base.permisos == {(r.tenant_user_id, "view_bookings"), (r.tenant_user_id, "approve_bookings")}
    assert [a[0] for a in base.auditoria] == ["staff_invited"]


async def test_una_cuenta_existente_sin_confirmar_reusa_la_invitacion_y_queda_pendiente():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    cuenta = base.cuentas["ana@ejemplo.invalid"] = cliente.ids["ana@ejemplo.invalid"] = uuid.uuid4()
    r = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    assert r.auth_user_id == cuenta and r.avisar_por_email is False
    assert base.filas[cuenta]["aceptada_at"] == "null" and cliente.llamadas == ["ana@ejemplo.invalid"]


async def test_reinvitar_una_pertenencia_pendiente_es_creado_false_y_no_cambia_permisos():
    base, cliente = _con_cuenta_confirmada()
    primera = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    base.estados[primera.auth_user_id] = {"aceptada": False}
    segunda = await _invitar(base, cliente, email="ana@ejemplo.invalid", permisos=("edit_prices",))
    assert (segunda.creado, segunda.avisar_por_email) == (False, True)
    assert segunda.tenant_user_id == primera.tenant_user_id
    assert {k for (_, k) in base.permisos} == {"view_bookings", "approve_bookings"}


@pytest.mark.parametrize(
    "estado", [{"aceptada": True}, {"aceptada": True, "is_active": False}, {"aceptada": False, "is_active": False}]
)
async def test_quien_ya_esta_en_este_negocio_es_409(estado):
    base, cliente = _con_cuenta_confirmada()
    primera = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    base.estados[primera.auth_user_id] = estado
    with pytest.raises(StaffYaEnEsteNegocio) as e:
        await _invitar(base, cliente, email="ana@ejemplo.invalid")
    assert (e.value.status_code, e.value.codigo) == (409, "staff_ya_en_este_negocio")
    assert "otro" not in e.value.mensaje.lower()
    assert len(base.auditoria) == 1


async def test_reinvitar_a_quien_no_confirmo_es_creado_false_y_vuelve_a_mandar_la_invitacion_de_supabase():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    primera = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    base.cuentas["ana@ejemplo.invalid"] = primera.auth_user_id
    base.estados[primera.auth_user_id] = {"aceptada": False}
    segunda = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    assert (segunda.creado, segunda.avisar_por_email) == (False, False)
    assert len(cliente.llamadas) == 2


@pytest.mark.parametrize("confirmada", [True, False])
async def test_reinvitar_a_una_persona_desactivada_es_409_sin_llamar_a_la_api(confirmada):
    """Igual haya confirmado o no su email: si no, la respuesta diría si la cuenta ya existía."""
    base, cliente = _BaseFalsa(), _ClienteFalso()
    primera = await _invitar(base, cliente, email="ana@ejemplo.invalid")
    base.cuentas["ana@ejemplo.invalid"] = primera.auth_user_id
    base.estados[primera.auth_user_id] = {"aceptada": False, "is_active": False}
    if confirmada:
        cliente.confirmadas.add("ana@ejemplo.invalid")
    with pytest.raises(StaffYaEnEsteNegocio):
        await _invitar(base, cliente, email="ana@ejemplo.invalid")
    assert len(cliente.llamadas) == 1


async def test_el_alta_toma_el_lock_de_la_cuenta_antes_de_escribir():
    """El mismo lock que toma la purga de un negocio: sin él podría borrar la cuenta mientras se la vincula."""
    base, cliente = _con_cuenta_confirmada()
    await _invitar(base, cliente, email="ana@ejemplo.invalid")
    lock = next(i for i, s in enumerate(base.sql) if "cuenta_staff:" in s)
    insert = next(i for i, s in enumerate(base.sql) if "insert into public.tenant_users" in s)
    assert lock < insert


async def test_si_la_api_dice_que_existe_pero_no_se_encuentra_la_cuenta_el_error_sube_sin_escribir():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    cliente.confirmadas.add("ana@ejemplo.invalid")
    with pytest.raises(ErrorInvitacion) as e:
        await _invitar(base, cliente, email="ana@ejemplo.invalid")
    assert e.value.cuenta_existente is True and base.tenant_users == {}


async def test_si_el_alta_choca_y_la_fila_ya_no_esta_el_error_es_reintentable():
    """Carrera: el alta no insertó (conflicto) y la fila existente desapareció."""

    class _ConnCarrera(_Conn):
        async def fetchrow(self, sql, *args):
            if "insert into public.tenant_users" in sql or "aceptada_at is not null as aceptada" in sql:
                self.base.sql.append(sql)
                return None
            return await super().fetchrow(sql, *args)

    class _PoolCarrera(_Pool):
        @asynccontextmanager
        async def acquire(self):
            yield _ConnCarrera(self.base)

    with pytest.raises(ErrorInvitacion) as e:
        await invitar_staff(
            "x@ejemplo.invalid",
            [],
            nombre="Ana Pérez",
            sesion=_sesion(),
            pool=_PoolCarrera(_BaseFalsa()),
            cliente=_ClienteFalso(),
        )
    assert e.value.reintentable is True


# --- un email que el negocio no conoce, de una cuenta que ya tiene una fila en él ----------------------------------


def _ya_en_el_negocio_con_otro_email(**estado):
    base, cliente = _BaseFalsa(), _ClienteFalso()
    cuenta = uuid.uuid4()
    base.cuentas["nuevo@ejemplo.invalid"] = cuenta
    base.tenant_users[cuenta] = uuid.uuid4()
    base.estados[cuenta] = estado
    base.email_desconocido.add(cuenta)
    cliente.confirmadas.add("nuevo@ejemplo.invalid")
    return base, cliente, cuenta


@pytest.mark.parametrize("estado", [{"is_active": False}, {"aceptada": False}, {"aceptada": True}])
async def test_un_email_desconocido_de_alguien_del_equipo_se_invita_como_uno_nuevo(estado):
    base, cliente, cuenta = _ya_en_el_negocio_con_otro_email(**estado)
    previa = base.tenant_users[cuenta]
    r = await _invitar(base, cliente, email="nuevo@ejemplo.invalid")
    assert r.creado is True and r.tenant_user_id != previa
    assert base.sin_cuenta == [(r.tenant_user_id, "Ana Pérez", "nuevo@ejemplo.invalid")]
    assert cliente.llamadas == ["nuevo@ejemplo.invalid"]  # el mismo camino que un email sin relación
    assert base.permisos == {(r.tenant_user_id, "view_bookings"), (r.tenant_user_id, "approve_bookings")}
    assert len(base.auditoria) == 1
    # el aviso lleva a la invitación recién creada, que la cuenta de ese email puede aceptar
    assert r.avisar_por_email is True


@pytest.mark.parametrize(("activa", "aceptada"), [(False, True), (True, True)])
async def test_un_email_que_el_negocio_ya_conoce_responde_por_su_fila_aunque_la_cuenta_haya_cambiado(activa, aceptada):
    base, cliente = _BaseFalsa(), _ClienteFalso()
    base.conocidas_ajenas = [
        {"id": uuid.uuid4(), "auth_user_id": uuid.uuid4(), "is_owner": False, "is_active": activa, "aceptada": aceptada}
    ]
    with pytest.raises(StaffYaEnEsteNegocio):
        await _invitar(base, cliente, email="viejo@ejemplo.invalid")
    assert cliente.llamadas == [] and base.tenant_users == {}


async def test_limite_conocido_una_pendiente_de_otra_cuenta_responde_sin_avisarle_a_quien_usa_hoy_el_email():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    fila = {"id": uuid.uuid4(), "auth_user_id": uuid.uuid4(), "is_owner": False, "is_active": True, "aceptada": False}
    base.conocidas_ajenas = [fila]
    r = await _invitar(base, cliente, email="viejo@ejemplo.invalid")
    assert (r.tenant_user_id, r.creado, r.avisar_por_email) == (fila["id"], False, False)
    assert cliente.llamadas == [] and base.tenant_users == {} and base.sin_cuenta == []


@pytest.mark.parametrize("confirmada", [False, True])
async def test_reinvitar_una_pendiente_sin_cuenta_avisa_como_una_comun_y_no_suma_filas(confirmada):
    base, cliente = _BaseFalsa(), _ClienteFalso()
    fila = {"id": uuid.uuid4(), "auth_user_id": None, "is_owner": False, "is_active": True, "aceptada": False}
    base.conocidas_ajenas = [fila]
    if confirmada:
        cliente.confirmadas.add("viejo@ejemplo.invalid")
        base.cuentas["viejo@ejemplo.invalid"] = uuid.uuid4()
    r = await _invitar(base, cliente, email="viejo@ejemplo.invalid")
    # sin confirmar manda la API; confirmada, el aviso va por email
    assert (r.tenant_user_id, r.creado, r.avisar_por_email) == (fila["id"], False, confirmada)
    assert cliente.llamadas == ["viejo@ejemplo.invalid"]
    assert base.tenant_users == {} and base.sin_cuenta == []


async def test_el_alta_de_owner_sin_cuenta_del_admin_no_impide_invitar_ese_email():
    base, cliente = _BaseFalsa(), _ClienteFalso()
    base.conocidas_ajenas = [
        {"id": uuid.uuid4(), "auth_user_id": None, "is_owner": True, "is_active": True, "aceptada": True}
    ]
    r = await _invitar(base, cliente)
    assert r.creado is True and cliente.llamadas == ["nueva@ejemplo.invalid"]
