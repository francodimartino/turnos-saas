"""Quien invita no puede saber si el email ya tenía cuenta: la respuesta, el listado del equipo y lo que se puede hacer
con la persona son iguales en los dos casos hasta que ella confirma su email o acepta. Sin red ni base."""

import uuid
from datetime import datetime, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import pytest
from platform_auth import ErrorInvitacion

from dashboard_backend import staff
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, ConnStaff, CorreoSimulado, app_staff

TENANT, YO = uuid.uuid4(), uuid.uuid4()
EMAIL = "ana@ejemplo.invalid"
CASOS = ["nueva", "existente"]


@pytest.fixture(autouse=True)
def _sin_piso(monkeypatch):
    monkeypatch.setattr(staff, "DURACION_MINIMA_INVITACION_SEG", 0.0)


class _Equipo(ConnStaff):
    """El alta queda como una fila real del equipo: el listado sale de lo que escribió la invitación."""

    async def fetchrow(self, sql, *args):
        if "insert into public.tenant_users" in sql and "pending_invite_email" in sql:
            self.ejecutado.append((sql, args))
            fila_id = self.agregar(pendiente=True)
            self.staff[fila_id]["created_at"] = datetime(2026, 3, 1, tzinfo=timezone.utc)  # noqa: UP017
            self.identidades[fila_id] = {"email": args[2], "nombre": args[1]}
            return {"id": fila_id}
        if "insert into public.tenant_users" in sql and args[1] not in self.pertenencias:
            self.ejecutado.append((sql, args))
            fila_id = self.agregar(pendiente="null" in sql)
            self.staff[fila_id]["created_at"] = datetime(2026, 3, 1, tzinfo=timezone.utc)  # noqa: UP017
            self.identidades[fila_id] = {"email": EMAIL, "nombre": args[2]}
            self.pertenencias[args[1]] = {"id": fila_id, "is_active": True, "aceptada": "null" not in sql}
            return {"id": fila_id}
        return await super().fetchrow(sql, *args)


def _app(caso):
    cuenta = uuid.uuid4()
    conn = _Equipo()
    pool = PoolFalso()
    pool.conn = conn
    if caso == "existente":
        admin = AuthAdminSimulado(error=ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True))
        conn.cuentas[EMAIL] = cuenta
    else:
        admin = AuthAdminSimulado(auth_user_id=cuenta)
    correo = CorreoSimulado()
    app, _ = app_staff(pool=pool, cliente_admin=admin, cliente_email=correo)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    conn.nombre_negocio = "Peluquería Sol"
    return app, conn, cuenta


def _h():
    claims = {"is_owner": True, "aal": "aal2", "totp_hace": 0}
    return {"Cookie": "__Host-dash_acceso=" + token(user_id=YO, tenant_id=TENANT, **claims), "Origin": ORIGEN}


async def _invitar(app):
    cuerpo = {"email": EMAIL, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    return await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h())


async def _recorrido(caso):
    """Todo lo que ve el owner: invitar, listar, reinvitar, intentar darle el rol, darle de baja y volver a invitar."""
    app, conn, cuenta = _app(caso)
    vistas = {}
    alta = await _invitar(app)
    fila = alta.json()["tenant_user_id"]
    vistas["alta"] = alta
    vistas["lista"] = await http(app).get("/staff", headers=_h())
    vistas["reinvitar"] = await _invitar(app)
    vistas["owner"] = await http(app).put(f"/staff/{fila}/owner", json={"is_owner": True}, headers=_h())
    vistas["desactivar"] = await http(app).post(f"/staff/{fila}/desactivar", headers=_h())
    conn.pertenencias[cuenta]["is_active"] = False
    vistas["reinvitar_desactivada"] = await _invitar(app)
    vistas["lista_final"] = await http(app).get("/staff", headers=_h())
    return {k: (r.status_code, _sin_ids(r.json(), fila)) for k, r in vistas.items()}


def _sin_ids(cuerpo, fila):
    """El id de la pertenencia es aleatorio en los dos casos: se reemplaza por una marca."""
    if isinstance(cuerpo, dict):
        return {k: _sin_ids(v, fila) for k, v in cuerpo.items()}
    if isinstance(cuerpo, list):
        return [_sin_ids(v, fila) for v in cuerpo]
    return "<fila>" if cuerpo == fila else cuerpo


async def test_todo_lo_que_ve_el_owner_es_igual_campo_por_campo():
    nueva, existente = [await _recorrido(c) for c in CASOS]
    assert nueva.keys() == existente.keys()
    for paso in nueva:
        assert nueva[paso] == existente[paso], paso


@pytest.mark.parametrize("caso", CASOS)
async def test_los_dos_figuran_como_invitacion_pendiente(caso):
    vistas = await _recorrido(caso)
    assert vistas["alta"] == (201, {"tenant_user_id": "<fila>", "creado": True})
    [persona] = vistas["lista"][1]["staff"]
    assert persona["invitacion_pendiente"] is True and persona["is_active"] is True
    assert vistas["reinvitar"] == (200, {"tenant_user_id": "<fila>", "creado": False})
    assert vistas["owner"][0] == 409 and vistas["owner"][1]["detail"]["codigo"] == "invitacion_pendiente"
    assert vistas["reinvitar_desactivada"][0] == 409


# --- alguien que ya está o estuvo en el equipo, con un email que este negocio no conoce ----------------------------


@pytest.mark.parametrize("antes", ["pendiente", "desactivada"])
async def test_su_email_nuevo_se_ve_igual_que_el_de_una_persona_sin_relacion(antes):
    async def _vista(relacionada):
        app, conn, cuenta = _app("existente")
        if relacionada:
            previa = conn.agregar(pendiente=True, is_active=antes == "pendiente")
            conn.identidades[previa] = {"email": "vieja@ejemplo.invalid", "nombre": "Ana"}
            conn.pertenencias[cuenta] = {"id": previa, "is_active": antes == "pendiente", "aceptada": False}
        ya = set(conn.staff)
        alta = await _invitar(app)
        fila = alta.json()["tenant_user_id"]
        lista = (await http(app).get("/staff", headers=_h())).json()["staff"]
        nuevas = [_sin_ids(p, fila) for p in lista if uuid.UUID(p["id"]) not in ya]
        segunda = await _invitar(app)
        return [
            (alta.status_code, _sin_ids(alta.json(), fila)),
            nuevas,
            (segunda.status_code, _sin_ids(segunda.json(), fila)),
        ]

    assert await _vista(True) == await _vista(False)


# --- un email que en el equipo figura en la fila de otra cuenta -----------------------------------------------------


def _con_fila_de_otra_cuenta(hoy, *, aceptada):
    """El equipo muestra `EMAIL` en la fila de una cuenta que ya no lo usa; hoy lo usa otra cuenta, o ninguna."""
    app, conn, _ = _app(hoy)
    # Para la búsqueda por email, la fila de otra cuenta se ve como cualquier fila que no es la suya.
    vieja = conn.agregar(pendiente=not aceptada)
    conn.identidades[vieja] = {"email": EMAIL, "nombre": "Ana"}
    return app, conn, vieja


async def _desactivar(app, fila):
    assert (await http(app).post(f"/staff/{fila}/desactivar", headers=_h())).status_code == 200


@pytest.mark.parametrize("hoy", CASOS)
async def test_retirar_la_invitacion_permite_invitar_ese_email_a_quien_lo_usa_hoy(hoy):
    app, _, vieja = _con_fila_de_otra_cuenta(hoy, aceptada=False)
    mientras = await _invitar(app)
    assert (mientras.status_code, mientras.json()["creado"]) == (200, False)

    await _desactivar(app, vieja)
    alta = await _invitar(app)

    assert (alta.status_code, alta.json()["creado"]) == (201, True)
    assert alta.json()["tenant_user_id"] != str(vieja)


@pytest.mark.parametrize("hoy", CASOS)
async def test_limite_conocido_quien_fue_parte_del_equipo_sigue_ocupando_su_email(hoy):
    app, _, vieja = _con_fila_de_otra_cuenta(hoy, aceptada=True)
    await _desactivar(app, vieja)

    r = await _invitar(app)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "staff_ya_en_este_negocio")
