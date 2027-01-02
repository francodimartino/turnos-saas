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
    """El alta queda como una fila real del equipo: el listado sale de lo que escribió la invitación y el estado de cada
    fila es el del listado: desactivar y reactivar se ven en la invitación siguiente."""

    def _estado_de(self, fila_id):
        f = self.staff[fila_id]
        return {"id": fila_id, "is_active": f["is_active"], "aceptada": not f["invitacion_pendiente"]}

    def _conocidas(self, email, cuenta):
        cuentas = {p["id"]: c for c, p in self.pertenencias.items()}
        filas = [
            {**self._estado_de(i), "auth_user_id": cuentas.get(i), "is_owner": self.staff[i]["is_owner"]}
            for i, d in self.identidades.items()
            if d["email"].lower() == email
        ]
        return sorted(filas, key=lambda f: (f["auth_user_id"] != cuenta, not f["is_active"]))

    async def fetchrow(self, sql, *args):
        if sql == staff.SQL_INVITADA:
            fila = await super().fetchrow(sql, *args)
            cuentas = {p["id"]: c for c, p in self.pertenencias.items()}
            return None if fila is None else {**fila, "auth_user_id": cuentas.get(args[1])}
        if "aceptada_at is not null as aceptada from public.tenant_users" in " ".join(sql.split()):
            previa = self.pertenencias.get(args[1])
            return None if previa is None else self._estado_de(previa["id"])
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


async def _invitar(app, permisos=("view_bookings",)):
    cuerpo = {"email": EMAIL, "nombre": "Ana Pérez", "permission_keys": list(permisos)}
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


# --- el recorrido entero: nada de lo que hace el owner dice de quién es un email -------------------------------------

# Cómo está en el equipo, con otro email, la persona dueña de `EMAIL`: (activa, aceptada). "sin relación" no está.
PREVIAS = {"pendiente": (True, False), "activo": (True, True), "desactivado": (False, True)}
# de quien aceptó y sigue activo el listado muestra el email actual: es el caso de abajo, aparte
SIN_ACEPTAR = ["pendiente", "desactivado"]


def _email_que_muestra(previa):
    """Como `get_tenant_staff_identity`: el actual de quien aceptó y sigue activo; si no, el que ya se conocía."""
    return EMAIL if PREVIAS[previa] == (True, True) else "vieja@ejemplo.invalid"


SIN_RELACION_CON_PERMISO_INEXISTENTE = ["no_existe"]


async def _recorrido_completo(caso, previa=None):
    """Invitar, listar, reinvitar, retirar, volver a invitar, listar, reactivar, listar y volver a invitar."""
    app, conn, cuenta = _app(caso)
    if previa is not None:
        activa, aceptada = PREVIAS[previa]
        fila_previa = conn.agregar(pendiente=not aceptada, is_active=activa)
        conn.identidades[fila_previa] = {"email": _email_que_muestra(previa), "nombre": "Ana"}
        conn.pertenencias[cuenta] = {"id": fila_previa, "is_active": activa, "aceptada": aceptada}
    ya = set(conn.staff)
    alta = await _invitar(app)
    fila = alta.json()["tenant_user_id"]

    async def _listado():
        r = await http(app).get("/staff", headers=_h())
        return r.status_code, [_sin_ids(p, fila) for p in r.json()["staff"] if uuid.UUID(p["id"]) not in ya]

    def _visto(r):
        return r.status_code, _sin_ids(r.json(), fila)

    async def _cambiar(accion):
        return _visto(await http(app).post(f"/staff/{fila}/{accion}", headers=_h()))

    return {
        "invitar": _visto(alta),
        "listar": await _listado(),
        "reinvitar": _visto(await _invitar(app)),
        "retirar": await _cambiar("desactivar"),
        "invitar_retirada": _visto(await _invitar(app)),
        "con_un_permiso_inexistente": _visto(await _invitar(app, SIN_RELACION_CON_PERMISO_INEXISTENTE)),
        "listar_retirada": await _listado(),
        "reactivar": await _cambiar("reactivar"),
        "listar_reactivada": await _listado(),
        "invitar_reactivada": _visto(await _invitar(app)),
        "listar_al_final": await _listado(),
    }


@pytest.mark.parametrize("sin_relacion", CASOS)
@pytest.mark.parametrize("previa", SIN_ACEPTAR)
async def test_estar_en_el_equipo_con_otro_email_no_cambia_nada_de_lo_que_ve_el_owner(previa, sin_relacion):
    ajena = await _recorrido_completo(sin_relacion)
    relacionada = await _recorrido_completo("existente", previa)

    for paso in ajena:
        assert relacionada[paso] == ajena[paso], paso


async def test_una_invitacion_retirada_responde_siempre_igual_y_no_suma_filas():
    vistas = await _recorrido_completo("existente", "pendiente")

    assert vistas["invitar_retirada"][0] == 409
    assert vistas["invitar_retirada"][1]["detail"]["codigo"] == "staff_ya_en_este_negocio"
    assert vistas["con_un_permiso_inexistente"] == vistas["invitar_retirada"]
    assert len(vistas["listar_retirada"][1]) == 1
    assert vistas["reactivar"][0] == 200
    assert vistas["invitar_reactivada"] == (200, {"tenant_user_id": "<fila>", "creado": False})


# --- un email que en el equipo figura en la fila de otra cuenta -----------------------------------------------------


@pytest.mark.parametrize("aceptada", [False, True])
@pytest.mark.parametrize("hoy", CASOS)
async def test_limite_conocido_una_fila_desactivada_sigue_ocupando_su_email(hoy, aceptada):
    app, conn, _ = _app(hoy)
    # Para la búsqueda por email, la fila de otra cuenta se ve como cualquier fila que no es la suya.
    vieja = conn.agregar(pendiente=not aceptada)
    conn.identidades[vieja] = {"email": EMAIL, "nombre": "Ana"}
    assert (await http(app).post(f"/staff/{vieja}/desactivar", headers=_h())).status_code == 200

    r = await _invitar(app)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "staff_ya_en_este_negocio")
    assert len(conn.staff) == 1


# --- y tampoco lo que llega a los buzones ---------------------------------------------------------------------------


async def _correos(previa=None):
    """Cada acción del owner sobre la invitación, con todo lo que deja: respuesta, listado, Auth Admin, emails, cupo
    consumido y auditoría."""
    app, conn, cuenta = _app("existente")
    admin, correo = app.state.cliente_admin, app.state.cliente_email
    admin.emails_de_cuentas[cuenta] = EMAIL
    if previa is not None:
        activa, aceptada = PREVIAS[previa]
        fila_previa = conn.agregar(pendiente=not aceptada, is_active=activa)
        conn.identidades[fila_previa] = {"email": _email_que_muestra(previa), "nombre": "Ana"}
        conn.pertenencias[cuenta] = {"id": fila_previa, "is_active": activa, "aceptada": aceptada}
    consumidos = []
    consumir = app.state.limites_invitacion.consumir
    app.state.limites_invitacion.consumir = lambda sesion: consumidos.append(1) or consumir(sesion)
    ya, fila, pasos = set(conn.staff), None, []

    for accion in ("invitar", "reinvitar", "permisos", "owner", "desactivar", "invitar", "reactivar", "reinvitar"):
        if accion in ("invitar", "reinvitar"):
            r = await _invitar(app)
            fila = fila or r.json()["tenant_user_id"]
        elif accion == "permisos":
            cuerpo = {"permission_keys": ["view_bookings"]}
            r = await http(app).put(f"/staff/{fila}/permisos", json=cuerpo, headers=_h())
        elif accion == "owner":
            r = await http(app).put(f"/staff/{fila}/owner", json={"is_owner": True}, headers=_h())
        else:
            r = await http(app).post(f"/staff/{fila}/{accion}", headers=_h())
        listado = (await http(app).get("/staff", headers=_h())).json()["staff"]
        pasos.append(
            (
                accion,
                r.status_code,
                _sin_ids(r.json(), fila),
                [_sin_ids(p, fila) for p in listado if uuid.UUID(p["id"]) not in ya],
                list(admin.emails),
                [(c["destino"], c["asunto"], c["texto"].replace(fila, "<fila>")) for c in correo.enviados],
                len(consumidos),
                [a[3] for a in conn.auditoria],
            )
        )
    return pasos


@pytest.mark.parametrize("previa", SIN_ACEPTAR)
async def test_una_invitacion_sin_cuenta_avisa_igual_que_una_comun(previa):
    comun, sin_cuenta = await _correos(), await _correos(previa)
    for esperado, visto in zip(comun, sin_cuenta, strict=True):
        assert visto == esperado, esperado[0]
    # reactivar vuelve a mandar el aviso, con el enlace a esa invitación
    por_paso = {p[0]: p for p in comun}
    assert len(por_paso["reactivar"][5]) == len(por_paso["desactivar"][5]) + 1
    assert "/invitaciones/<fila>" in por_paso["reactivar"][5][-1][2]


async def test_invitar_a_quien_ya_acepto_con_otro_email_no_dice_mas_que_el_listado():
    app, conn, cuenta = _app("existente")
    activa, aceptada = PREVIAS["activo"]
    fila = conn.agregar(pendiente=not aceptada, is_active=activa)
    conn.identidades[fila] = {"email": _email_que_muestra("activo"), "nombre": "Ana"}
    conn.pertenencias[cuenta] = {"id": fila, "is_active": activa, "aceptada": aceptada}

    [persona] = (await http(app).get("/staff", headers=_h())).json()["staff"]
    r = await _invitar(app)

    assert persona["email"] == EMAIL and persona["invitacion_pendiente"] is False
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "staff_ya_en_este_negocio")
    assert app.state.cliente_email.enviados == [] and len(conn.staff) == 1


async def test_el_recorrido_de_correos_de_quien_esta_activo_con_otro_email_va_solo_a_su_fila():
    """El listado ya muestra su email actual: mientras está activo no sale nada, y los avisos de reactivar y reinvitar
    llevan a la invitación de su propia fila, sin sumar otra."""
    app, conn, cuenta = _app("existente")
    correo = app.state.cliente_email
    app.state.cliente_admin.emails_de_cuentas[cuenta] = EMAIL
    activa, aceptada = PREVIAS["activo"]
    fila = conn.agregar(pendiente=not aceptada, is_active=activa)
    conn.identidades[fila] = {"email": _email_que_muestra("activo"), "nombre": "Ana"}
    conn.pertenencias[cuenta] = {"id": fila, "is_active": activa, "aceptada": aceptada}
    pasos = []

    for accion in ("invitar", "desactivar", "invitar", "reactivar", "invitar"):
        if accion == "invitar":
            r = await _invitar(app)
        else:
            r = await http(app).post(f"/staff/{fila}/{accion}", headers=_h())
        pasos.append((accion, r.status_code, len(correo.enviados)))

    assert pasos == [
        ("invitar", 409, 0),
        ("desactivar", 200, 0),
        ("invitar", 409, 0),
        ("reactivar", 200, 1),
        ("invitar", 200, 2),
    ]
    for aviso in correo.enviados:
        assert aviso["destino"] == EMAIL and f"/invitaciones/{fila}" in aviso["texto"]
    assert len(conn.staff) == 1
