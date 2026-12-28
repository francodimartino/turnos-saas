"""Altas del panel con `Idempotency-Key`: un doble clic o un reintento no crea dos veces lo mismo (sin base real).

Cubre packs, turnos manuales, servicios, profesionales, clientes e invitaciones: la misma clave con el mismo pedido
devuelve la misma respuesta sin repetir el alta; con otro pedido o con otra operación es 409; sin clave todo funciona
como antes. La atomicidad contra Postgres real está en `test_turnos_integracion.py` (packs, servicio, profesional,
cliente, turno manual y la carrera de dos pedidos) y `test_staff_integracion.py` (invitaciones).
"""

import asyncio
import hashlib
import hmac
import json
import uuid
from types import SimpleNamespace

import pytest
from platform_auth import ErrorInvitacion

from dashboard_backend import catalogo_profesionales as cp
from dashboard_backend import catalogo_servicios as cs
from dashboard_backend import idempotencia as idem
from dashboard_backend.app import crear_app
from dashboard_backend.esquemas_turnos import AltaTurno
from dashboard_backend.tests.soporte import ORIGEN, ConnFalsa, PoolFalso, app_de_prueba, config_prueba, http, token
from dashboard_backend.tests.soporte_clientes import ConnClientes, app_clientes
from dashboard_backend.tests.soporte_idempotencia import ClavesEnMemoria
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, ConnStaff, app_staff
from dashboard_backend.tests.soporte_turnos import INICIO, CalendarioSimulado, ConnTurnos, app_turnos, fila_turno

TENANT = uuid.uuid4()
STAFF = uuid.uuid4()
OTRO_STAFF = uuid.uuid4()
CLAVE = "3f2b8c1e-9d4a-4e7b-a1c2-5d6e7f8a9b0c"
OTRA_CLAVE = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
CABECERA = "Idempotency-Key"


class ConnTurnosIdem(ClavesEnMemoria, ConnTurnos):
    pass


class ConnClientesIdem(ClavesEnMemoria, ConnClientes):
    pass


class ConnStaffIdem(ClavesEnMemoria, ConnStaff):
    pass


class ConnCatalogoIdem(ClavesEnMemoria, ConnFalsa):
    """Servicios y profesionales: el INSERT devuelve la fila y cuenta cuántos hubo."""

    def __init__(self):
        super().__init__()
        self.altas: list[tuple] = []

    async def fetchrow(self, sql, *args):
        if sql in (cs.SQL_ALTA_SERVICIO, cp.SQL_ALTA_PROFESIONAL):
            self.ejecutado.append((sql, args))
            self.altas.append(args)
            base = {"id": uuid.uuid4(), "tenant_id": args[0], "name": args[1], "is_active": True, "created_at": INICIO}
            if sql == cs.SQL_ALTA_SERVICIO:
                return {**base, "duration_minutes": args[2], "price": args[3], "deposit_amount": args[4]}
            return {**base, "tenant_user_id": args[2]}
        return await super().fetchrow(sql, *args)


def _h(clave=CLAVE, usuario=STAFF, **extra):
    h = {"Cookie": "dash_acceso=" + token(user_id=usuario, tenant_id=TENANT), "Origin": ORIGEN}
    if clave is not None:
        h[CABECERA] = clave
    h.update(extra)
    return h


def _h_owner(clave=CLAVE):
    h = {
        "Cookie": "dash_acceso=" + token(user_id=STAFF, tenant_id=TENANT, is_owner=True, aal="aal2"),
        "Origin": ORIGEN,
    }
    if clave is not None:
        h[CABECERA] = clave
    return h


def _pack(**cambios):
    cuerpo = {"end_customer_id": str(uuid.uuid4()), "service_id": str(uuid.uuid4()), "total_sessions": 5}
    cuerpo.update(cambios)
    return cuerpo


def _app_packs():
    conn = ConnTurnosIdem()
    app, conn, _, _ = app_turnos(conn=conn)
    conn.cliente_pack = {"id": uuid.uuid4(), "deleted_at": None}
    return app, conn


# --- packs ---------------------------------------------------------------------------------------------------------


async def test_dos_altas_de_pack_con_la_misma_clave_crean_un_solo_pack_y_responden_lo_mismo():
    app, conn = _app_packs()
    cuerpo = _pack()
    primera = await http(app).post("/packs", json=cuerpo, headers=_h())
    segunda = await http(app).post("/packs", json=cuerpo, headers=_h())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert len(conn.packs_insertados) == 1
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in primera.headers
    assert len([a for a in conn.auditoria if a[0] == "booking_pack_granted"]) == 1


async def test_sin_clave_dos_altas_de_pack_siguen_creando_dos():
    app, conn = _app_packs()
    cuerpo = _pack()
    await http(app).post("/packs", json=cuerpo, headers=_h(clave=None))
    await http(app).post("/packs", json=cuerpo, headers=_h(clave=None))
    assert len(conn.packs_insertados) == 2
    assert conn.inserciones_de_claves() == 0


async def test_la_misma_clave_con_otro_pedido_es_409_y_no_crea_nada():
    app, conn = _app_packs()
    await http(app).post("/packs", json=_pack(), headers=_h())
    r = await http(app).post("/packs", json=_pack(total_sessions=9), headers=_h())
    assert r.status_code == 409
    assert r.json()["detail"]["codigo"] == "clave_reutilizada"
    assert len(conn.packs_insertados) == 1


async def test_la_misma_clave_en_otra_operacion_es_409():
    conn = ConnCatalogoIdem()
    pool = PoolFalso()
    pool.conn = conn
    app, _, _ = app_de_prueba(pool=pool)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    cuerpo_servicio = {"name": "Corte", "duration_minutes": 30, "price": 1000}
    assert (await http(app).post("/servicios", json=cuerpo_servicio, headers=_h())).status_code == 201
    r = await http(app).post("/profesionales", json={"name": "Ana"}, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "clave_reutilizada"
    assert len(conn.altas) == 1


@pytest.mark.parametrize("clave", ["", "no-es-un-uuid", "x" * 200, "3f2b8c1e-9d4a-4e7b-a1c2-5d6e7f8a9b0c; drop", " "])
async def test_una_clave_que_no_es_un_uuid_es_422_y_no_toca_nada(clave):
    app, conn = _app_packs()
    r = await http(app).post("/packs", json=_pack(), headers=_h(clave=clave))
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "clave_idempotencia_invalida"
    assert not conn.packs_insertados
    assert conn.inserciones_de_claves() == 0


async def test_la_clave_se_normaliza_a_minusculas():
    app, conn = _app_packs()
    cuerpo = _pack()
    await http(app).post("/packs", json=cuerpo, headers=_h(clave=CLAVE.upper()))
    r = await http(app).post("/packs", json=cuerpo, headers=_h(clave=CLAVE))
    assert r.status_code == 201 and len(conn.packs_insertados) == 1


async def test_un_alta_que_falla_no_deja_la_clave_tomada_y_se_puede_reintentar():
    app, conn = _app_packs()
    conn.cliente_pack = None
    cuerpo = _pack()
    r = await http(app).post("/packs", json=cuerpo, headers=_h())
    assert r.status_code == 404
    assert conn.claves == {}
    conn.cliente_pack = {"id": uuid.uuid4(), "deleted_at": None}
    r = await http(app).post("/packs", json=cuerpo, headers=_h())
    assert r.status_code == 201 and len(conn.packs_insertados) == 1


async def test_una_validacion_que_falla_con_clave_es_422_sin_tomar_la_clave():
    app, conn = _app_packs()
    r = await http(app).post("/packs", json=_pack(total_sessions=0), headers=_h())
    assert r.status_code == 422
    assert conn.inserciones_de_claves() == 0


async def test_la_clave_es_de_cada_usuario_del_negocio():
    app, conn = _app_packs()
    cuerpo = _pack()
    await http(app).post("/packs", json=cuerpo, headers=_h(usuario=STAFF))
    r = await http(app).post("/packs", json=cuerpo, headers=_h(usuario=OTRO_STAFF))
    assert r.status_code == 201
    assert len(conn.packs_insertados) == 2
    assert len(conn.claves) == 2


async def test_sin_permiso_no_se_toma_la_clave():
    app, conn = _app_packs()
    conn.estado_staff["tiene"] = False
    r = await http(app).post("/packs", json=_pack(), headers=_h())
    assert r.status_code == 403
    assert conn.inserciones_de_claves() == 0 and not conn.packs_insertados


async def test_con_la_base_caida_al_reclamar_la_clave_es_503_y_nunca_500():
    app, conn = _app_packs()
    conn.falla_al_reclamar = ConnectionError("detalle interno de la base: no debe filtrarse")
    r = await http(app).post("/packs", json=_pack(), headers=_h())
    assert r.status_code == 503
    assert "detalle interno" not in r.text
    assert not conn.packs_insertados


async def test_una_clave_sin_respuesta_guardada_en_la_misma_transaccion_es_409_reintentable():
    app, conn = _app_packs()
    cuerpo = _pack()
    primera = await http(app).post("/packs", json=cuerpo, headers=_h())
    (clave_guardada,) = conn.claves
    conn.claves[clave_guardada]["respuesta"] = None  # estado imposible por la transacción, pero no puede ser 500
    r = await http(app).post("/packs", json=cuerpo, headers=_h())
    assert primera.status_code == 201
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert r.json()["detail"]["reintentable"] is True
    assert len(conn.packs_insertados) == 1


async def test_la_clave_desaparecida_entre_el_reclamo_y_la_lectura_se_reintenta_una_vez_y_si_no_es_409():
    app, conn = _app_packs()

    original = conn.fetchrow

    async def reclamo_ocupado_y_lectura_vacia(sql, *args):
        if sql == idem.SQL_RECLAMAR:
            conn.ejecutado.append((sql, args))
            return None
        if sql == idem.SQL_LEER:
            return None
        return await original(sql, *args)

    conn.fetchrow = reclamo_ocupado_y_lectura_vacia
    r = await http(app).post("/packs", json=_pack(), headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert not conn.packs_insertados


async def test_la_respuesta_guardada_no_lleva_el_tenant_ni_datos_ajenos_al_pedido():
    app, conn = _app_packs()
    await http(app).post("/packs", json=_pack(), headers=_h())
    (fila,) = conn.claves.values()
    assert "tenant_id" not in fila["respuesta"]
    assert len(fila["huella"]) == 64 and fila["operacion"] == "pack"


async def test_se_podan_las_claves_vencidas_del_negocio_al_reclamar():
    app, conn = _app_packs()
    await http(app).post("/packs", json=_pack(), headers=_h())
    podas = [a for s, a in conn.ejecutado if s == idem.SQL_PODAR]
    assert podas == [(TENANT,)]


# --- turnos manuales -----------------------------------------------------------------------------------------------


def _alta_turno(conn):
    conn.datos_alta = {
        "duration_minutes": 30,
        "service_name": "Corte",
        "service_active": True,
        "professional_active": True,
        "ofrece": True,
        "customer_name": "Cliente de prueba",
        "customer_phone": "+5491155500101",
        "customer_deleted_at": None,
    }


def _cuerpo_turno(**cambios):
    cuerpo = {
        "end_customer_id": str(uuid.uuid4()),
        "service_id": str(uuid.uuid4()),
        "professional_id": str(uuid.uuid4()),
        "start_at": INICIO.isoformat(),
    }
    cuerpo.update(cambios)
    return cuerpo


async def test_dos_altas_manuales_de_turno_con_la_misma_clave_crean_un_solo_turno():
    conn = ConnTurnosIdem()
    app, conn, calendario, bot = app_turnos(conn=conn)
    _alta_turno(conn)
    cuerpo = _cuerpo_turno()
    primera = await http(app).post("/turnos", json=cuerpo, headers=_h())
    llamadas_de_calendario = len(calendario.llamadas)
    segunda = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert len(conn.turnos_insertados) == 1
    assert segunda.json() == primera.json()  # la respuesta completa, con el Calendar y el aviso de la primera vez
    assert primera.json()["calendario"]["estado"] != "no_aplica"
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert len(calendario.llamadas) == llamadas_de_calendario  # la repetición no vuelve a tocar Calendar ni avisar
    assert len([a for a in conn.auditoria if a[0] == "booking_created"]) == 1


async def test_un_alta_de_turno_con_horario_ocupado_no_deja_la_clave():
    conn = ConnTurnosIdem()
    app, conn, _, _ = app_turnos(conn=conn)
    _alta_turno(conn)
    conn.datos_alta = None  # referencia inválida: el alta falla
    r = await http(app).post("/turnos", json=_cuerpo_turno(), headers=_h())
    assert r.status_code >= 400 and r.status_code < 500
    assert conn.claves == {}


async def test_el_alta_de_turno_con_otro_pedido_y_la_misma_clave_es_409():
    conn = ConnTurnosIdem()
    app, conn, _, _ = app_turnos(conn=conn)
    _alta_turno(conn)
    await http(app).post("/turnos", json=_cuerpo_turno(), headers=_h())
    r = await http(app).post("/turnos", json=_cuerpo_turno(), headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "clave_reutilizada"
    assert len(conn.turnos_insertados) == 1


# --- servicios y profesionales -------------------------------------------------------------------------------------


def _app_catalogo():
    conn = ConnCatalogoIdem()
    pool = PoolFalso()
    pool.conn = conn
    app, _, _ = app_de_prueba(pool=pool)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    return app, conn


async def test_dos_altas_de_servicio_con_la_misma_clave_crean_un_solo_servicio():
    app, conn = _app_catalogo()
    cuerpo = {"name": "Corte", "duration_minutes": 30, "price": 1000}
    primera = await http(app).post("/servicios", json=cuerpo, headers=_h())
    segunda = await http(app).post("/servicios", json=cuerpo, headers=_h())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert len(conn.altas) == 1
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"


async def test_dos_altas_de_profesional_con_la_misma_clave_crean_un_solo_profesional():
    app, conn = _app_catalogo()
    primera = await http(app).post("/profesionales", json={"name": "Ana"}, headers=_h())
    segunda = await http(app).post("/profesionales", json={"name": "Ana"}, headers=_h())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert len(conn.altas) == 1
    assert segunda.json() == primera.json()


async def test_claves_distintas_crean_dos_servicios_iguales():
    app, conn = _app_catalogo()
    cuerpo = {"name": "Corte", "duration_minutes": 30, "price": 1000}
    await http(app).post("/servicios", json=cuerpo, headers=_h(clave=CLAVE))
    await http(app).post("/servicios", json=cuerpo, headers=_h(clave=OTRA_CLAVE))
    assert len(conn.altas) == 2


# --- clientes ------------------------------------------------------------------------------------------------------


async def test_dos_altas_de_cliente_con_la_misma_clave_crean_un_solo_cliente():
    conn = ConnClientesIdem()
    app, _, _ = app_clientes(pool=_pool_con(conn))
    cuerpo = {"phone": "+5491155500101", "name": "Cliente de prueba"}
    primera = await http(app).post("/clientes", json=cuerpo, headers=_h())
    segunda = await http(app).post("/clientes", json=cuerpo, headers=_h())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert len(conn.clientes) == 1


def _pool_con(conn):
    pool = PoolFalso()
    pool.conn = conn
    return pool


# --- invitaciones --------------------------------------------------------------------------------------------------


CUERPO_INVITACION = {"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}


def _app_invitaciones(admin=None):
    conn = ConnStaffIdem()
    pool = PoolFalso()
    pool.conn = conn
    admin = admin or AuthAdminSimulado()
    app, _ = app_staff(pool=pool, cliente_admin=admin)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    return app, conn, admin


async def test_dos_invitaciones_con_la_misma_clave_mandan_un_solo_email():
    app, conn, admin = _app_invitaciones()
    primera = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    segunda = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert admin.emails == ["nuevo@ejemplo.invalid"]
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"


async def test_sin_clave_dos_invitaciones_siguen_llamando_a_la_api_de_auth_dos_veces():
    app, conn, admin = _app_invitaciones()
    await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner(clave=None))
    await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner(clave=None))
    assert len(admin.emails) == 2


async def test_una_invitacion_que_falla_libera_la_clave_y_el_reintento_vuelve_a_intentar():
    admin = AuthAdminSimulado(error=ErrorInvitacion("detalle interno", reintentable=True))
    app, conn, _ = _app_invitaciones(admin)
    r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert r.status_code == 503
    assert conn.claves == {}
    admin.error = None
    r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert r.status_code == 201
    assert len(admin.emails) == 2
    assert len(conn.claves) == 1


async def test_una_invitacion_en_curso_con_la_misma_clave_es_409_reintentable_y_no_manda_otro_email():
    app, conn, admin = _app_invitaciones()
    huella = idem.huella_del_pedido(CLAVE, "invitacion", CUERPO_INVITACION)
    conn.sembrar_clave(TENANT, STAFF, CLAVE, operacion="invitacion", huella=huella, edad=5)
    r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert r.json()["detail"]["reintentable"] is True
    assert admin.emails == []


async def test_una_invitacion_abandonada_hace_mas_de_dos_minutos_se_retoma():
    app, conn, admin = _app_invitaciones()
    huella = idem.huella_del_pedido(CLAVE, "invitacion", CUERPO_INVITACION)
    conn.sembrar_clave(
        TENANT, STAFF, CLAVE, operacion="invitacion", huella=huella, edad=idem.ESPERA_EN_CURSO_SEGUNDOS + 1
    )
    r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert r.status_code == 201
    assert len(admin.emails) == 1


async def test_la_invitacion_con_otro_email_y_la_misma_clave_es_409():
    app, conn, admin = _app_invitaciones()
    await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    otro = {**CUERPO_INVITACION, "email": "otra@ejemplo.invalid"}
    r = await http(app).post("/staff/invitaciones", json=otro, headers=_h_owner())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "clave_reutilizada"
    assert len(admin.emails) == 1


async def test_una_invitacion_con_clave_invalida_es_422_antes_de_llamar_a_auth():
    app, conn, admin = _app_invitaciones()
    r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner(clave="no-uuid"))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "clave_idempotencia_invalida"
    assert admin.emails == []


async def test_la_huella_no_contiene_el_pedido_en_claro():
    huella = idem.huella_del_pedido(CLAVE, "invitacion", CUERPO_INVITACION)
    assert len(huella) == 64 and "ejemplo" not in huella
    assert huella != idem.huella_del_pedido(OTRA_CLAVE, "invitacion", CUERPO_INVITACION)
    assert huella != idem.huella_del_pedido(CLAVE, "invitacion", {**CUERPO_INVITACION, "nombre": "Otra"})
    # el orden de las claves del JSON no cambia la huella
    assert huella == idem.huella_del_pedido(CLAVE, "invitacion", dict(reversed(list(CUERPO_INVITACION.items()))))


# --- CORS ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ruta", ["/packs", "/turnos", "/servicios", "/profesionales", "/clientes", "/staff/invitaciones"]
)
async def test_el_preflight_de_cada_alta_permite_la_cabecera_idempotency_key(ruta):
    app, _, _ = app_de_prueba()
    r = await http(app).options(
        ruta,
        headers={
            "Origin": ORIGEN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key",
        },
    )
    assert r.status_code == 200, r.text
    permitidas = [h.strip().lower() for h in r.headers["access-control-allow-headers"].split(",")]
    assert "idempotency-key" in permitidas
    assert "content-type" in permitidas


def test_los_tiempos_del_sql_son_los_de_las_constantes():
    assert f"interval '{idem.VENTANA_HORAS} hours'" in idem.SQL_PODAR
    assert f"secs => {idem.ESPERA_EN_CURSO_SEGUNDOS}" in idem.SQL_RETOMAR


class CalendarioDetenido(CalendarioSimulado):
    """Calendar que no contesta hasta que el test lo libera: el turno ya está creado y la respuesta completa, no."""

    def __init__(self, conn):
        super().__init__(conn)
        self.llego = asyncio.Event()
        self.liberar = asyncio.Event()

    async def sincronizar_evento(self, profesional_id, evento):
        self.llego.set()
        await self.liberar.wait()
        return await super().sincronizar_evento(profesional_id, evento)


async def test_la_respuesta_completa_del_turno_reemplaza_a_la_provisional():
    conn = ConnTurnosIdem()
    calendario = CalendarioDetenido(conn)
    app, conn, calendario, _ = app_turnos(conn=conn, calendario=calendario)
    _alta_turno(conn)
    cuerpo = _cuerpo_turno()
    primera = asyncio.create_task(http(app).post("/turnos", json=cuerpo, headers=_h()))
    await asyncio.wait_for(calendario.llego.wait(), 10)
    # el turno ya está creado y lo guardado es provisional (202): todavía no es una respuesta que se pueda repetir
    guardada = conn.claves[(TENANT, STAFF, CLAVE)]
    assert len(conn.turnos_insertados) == 1
    assert guardada["estado_http"] == idem.ESTADO_PROVISIONAL
    assert json.loads(guardada["respuesta"])["calendario"]["estado"] == "no_aplica"
    calendario.liberar.set()
    primera = await primera
    assert primera.status_code == 201, primera.text
    assert primera.json()["calendario"]["estado"] != "no_aplica"
    # al terminar, lo guardado es la respuesta completa, y es lo que devuelve la repetición
    guardada = conn.claves[(TENANT, STAFF, CLAVE)]
    assert guardada["estado_http"] == 201
    assert json.loads(guardada["respuesta"]) == primera.json()
    repetida = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert repetida.json() == primera.json()


async def test_un_segundo_pedido_con_el_turno_creado_y_la_respuesta_sin_guardar_no_recibe_la_provisional():
    conn = ConnTurnosIdem()
    calendario = CalendarioDetenido(conn)
    app, conn, calendario, _ = app_turnos(conn=conn, calendario=calendario)
    _alta_turno(conn)
    cuerpo = _cuerpo_turno()
    primera = asyncio.create_task(http(app).post("/turnos", json=cuerpo, headers=_h()))
    await asyncio.wait_for(calendario.llego.wait(), 10)
    segunda = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert segunda.status_code == 409, segunda.text
    assert segunda.json()["detail"]["codigo"] == "pedido_en_curso"
    assert segunda.json()["detail"]["reintentable"] is True
    assert "Idempotent-Replayed" not in segunda.headers
    assert len(conn.turnos_insertados) == 1  # nunca un segundo turno
    calendario.liberar.set()
    primera = await primera
    tercera = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert (primera.status_code, tercera.status_code) == (201, 201)
    assert tercera.json() == primera.json()
    assert len(conn.turnos_insertados) == 1
    assert len([a for a in conn.auditoria if a[0] == "booking_created"]) == 1


def _turno_con_provisional_abandonada(evento):
    """Una app con un alta de turno cuyo proceso murió tras el COMMIT: provisional guardada hace más de la espera."""
    conn = ConnTurnosIdem()
    app, conn, calendario, _ = app_turnos(conn=conn)
    _alta_turno(conn)
    cuerpo = _cuerpo_turno()
    turno_id = uuid.uuid4()
    conn.detalle = fila_turno(
        TENANT,
        id=turno_id,
        status="confirmed",
        google_calendar_event_id=evento,
        end_customer_id=uuid.UUID(cuerpo["end_customer_id"]),
    )
    pedido = AltaTurno(**cuerpo).model_dump(mode="json", exclude_unset=True)
    conn.sembrar_clave(
        TENANT,
        STAFF,
        CLAVE,
        operacion="turno",
        huella=idem.huella_del_pedido(CLAVE, idem.OPERACION_TURNO, pedido),
        estado_http=idem.ESTADO_PROVISIONAL,
        respuesta={"id": str(turno_id), "calendario": {"estado": "no_aplica"}, "aviso": "no_aplica"},
        edad=1,
    )
    return app, conn, calendario, cuerpo, turno_id


async def test_una_provisional_reciente_nunca_se_devuelve_ni_crea_otro_turno():
    app, conn, _, cuerpo, _ = _turno_con_provisional_abandonada("evt-1")
    r = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert "Idempotent-Replayed" not in r.headers
    assert conn.claves[(TENANT, STAFF, CLAVE)]["estado_http"] == idem.ESTADO_PROVISIONAL
    assert len(conn.turnos_insertados) == 0


async def test_una_provisional_abandonada_se_reconstruye_con_el_estado_real_de_calendar_y_se_guarda_completa():
    app, conn, calendario, cuerpo, turno_id = _turno_con_provisional_abandonada("evt-1")
    conn.claves[(TENANT, STAFF, CLAVE)]["segundos"] = idem.ESPERA_EN_CURSO_SEGUNDOS + 1
    r = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert r.status_code == 201, r.text
    assert r.headers["Idempotent-Replayed"] == "true"
    assert r.json()["id"] == str(turno_id)
    assert r.json()["google_calendar_event_id"] == "evt-1"
    assert r.json()["calendario"] == {"estado": "creado"}  # el evento consta en la base: Calendar sí se sincronizó
    assert r.json()["aviso"] == "no_aplica"  # el alta manual nunca avisa
    assert len(conn.turnos_insertados) == 0 and not calendario.llamadas
    guardada = conn.claves[(TENANT, STAFF, CLAVE)]
    assert guardada["estado_http"] == 201 and json.loads(guardada["respuesta"]) == r.json()
    otra = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert otra.json() == r.json()


async def test_una_provisional_abandonada_sin_dato_de_calendar_en_la_base_sigue_siendo_pedido_en_curso():
    app, conn, _, cuerpo, _ = _turno_con_provisional_abandonada(None)
    conn.claves[(TENANT, STAFF, CLAVE)]["segundos"] = idem.ESPERA_EN_CURSO_SEGUNDOS + 1
    r = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert "Idempotent-Replayed" not in r.headers
    assert conn.claves[(TENANT, STAFF, CLAVE)]["estado_http"] == idem.ESTADO_PROVISIONAL
    assert len(conn.turnos_insertados) == 0


async def test_una_provisional_abandonada_de_un_turno_borrado_sigue_siendo_pedido_en_curso():
    app, conn, _, cuerpo, _ = _turno_con_provisional_abandonada("evt-1")
    conn.detalle = None
    conn.claves[(TENANT, STAFF, CLAVE)]["segundos"] = idem.ESPERA_EN_CURSO_SEGUNDOS + 1
    r = await http(app).post("/turnos", json=cuerpo, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"


# --- la huella ------------------------------------------------------------------------------------------------------


def test_la_huella_es_un_hmac_con_el_secreto_del_servidor_y_no_un_hash_que_se_pueda_probar():
    pedido = {"name": "Ana", "phone": "+5491155500101"}
    sin_sal = hashlib.sha256(
        "\x00".join((CLAVE, "cliente", json.dumps(pedido, sort_keys=True, separators=(",", ":")))).encode()
    ).hexdigest()
    try:
        idem.configurar_secreto("a" * 32)
        con_a = idem.huella_del_pedido(CLAVE, "cliente", pedido)
        idem.configurar_secreto("b" * 32)
        con_b = idem.huella_del_pedido(CLAVE, "cliente", pedido)
        idem.configurar_secreto("a" * 32)
        assert idem.huella_del_pedido(CLAVE, "cliente", pedido) == con_a  # determinista con el mismo secreto
        assert con_a != con_b  # otro secreto, otra huella
        assert sin_sal not in (con_a, con_b)  # quien conozca la clave y el pedido no la reproduce sin el secreto
        assert len(con_a) == 64 and int(con_a, 16) >= 0
        esperado = hmac.new(
            b"a" * 32,
            f"{CLAVE}\x00cliente\x00{json.dumps(pedido, sort_keys=True, separators=(',', ':'))}".encode(),
            hashlib.sha256,
        )
        assert con_a == esperado.hexdigest()
    finally:
        idem.configurar_secreto("clave-de-prueba-" + "0" * 16)


def test_la_app_fija_el_secreto_de_las_huellas_con_la_clave_hmac_de_su_configuracion(monkeypatch):
    fijados = []
    monkeypatch.setattr("dashboard_backend.app.configurar_secreto_idempotencia", fijados.append)
    config = config_prueba()
    crear_app(config, verificador=None, pool=PoolFalso(), cliente_auth=None, configurar_observabilidad=False)
    assert fijados == [config.clave_hmac]


# --- la persona anonimizada o unida no queda en las respuestas guardadas ----------------------------------------------


def _sembrar_respuesta(conn, clave, operacion, respuesta, tenant=TENANT):
    conn.sembrar_clave(tenant, STAFF, clave, operacion=operacion, huella="0" * 64, respuesta=respuesta, estado_http=201)


@pytest.mark.parametrize("campo", ["id", "end_customer_id"])
async def test_anonimizar_una_ficha_borra_las_claves_cuya_respuesta_la_menciona(campo):
    conn = ConnClientesIdem()
    app, _, _ = app_clientes(pool=_pool_con(conn))
    persona, otra = uuid.uuid4(), uuid.uuid4()
    conn.clientes[persona] = conn._fila(id=persona, tenant_id=TENANT, phone="+5491155500102", name="Ana")
    c1, c2, c3 = (str(uuid.uuid4()) for _ in range(3))
    _sembrar_respuesta(conn, c1, "cliente", {campo: str(persona), "name": "Ana", "phone": "+5491155500101"})
    _sembrar_respuesta(conn, c2, "cliente", {campo: str(otra), "name": "Beto"})
    _sembrar_respuesta(conn, c3, "cliente", {campo: str(persona)}, tenant=uuid.uuid4())  # otro negocio: no se toca
    r = await http(app).post(f"/clientes/{persona}/anonimizar", headers=_h_owner(clave=None))
    assert r.status_code == 200, r.text
    assert (TENANT, STAFF, c1) not in conn.claves
    assert (TENANT, STAFF, c2) in conn.claves
    assert any(k[2] == c3 for k in conn.claves)
    assert any(s == idem.SQL_PODAR for s, _ in conn.ejecutado)  # y de paso poda las vencidas del negocio


async def test_unir_fichas_borra_las_claves_que_mencionan_a_cualquiera_de_las_dos():
    conn = ConnClientesIdem()
    app, _, _ = app_clientes(pool=_pool_con(conn))
    principal, absorbida, otra = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn.clientes[principal] = conn._fila(id=principal, tenant_id=TENANT, phone="+5491155500102", name="Ana")
    conn.clientes[absorbida] = conn._fila(id=absorbida, tenant_id=TENANT, phone="+5491155500103", name="Ana B")
    claves = [str(uuid.uuid4()) for _ in range(3)]
    _sembrar_respuesta(conn, claves[0], "turno", {"end_customer_id": str(principal), "customer_name": "Ana"})
    _sembrar_respuesta(conn, claves[1], "pack", {"end_customer_id": str(absorbida)})
    _sembrar_respuesta(conn, claves[2], "pack", {"end_customer_id": str(otra)})
    r = await http(app).post(
        f"/clientes/{principal}/unir", json={"absorber_id": str(absorbida)}, headers=_h_owner(clave=None)
    )
    assert r.status_code == 200, r.text
    assert [k[2] for k in conn.claves] == [claves[2]]


async def test_la_clave_se_guarda_con_el_usuario_de_auth_de_la_sesion():
    # La sesión trae el id de Auth, no el de la fila de staff: la clave se guarda con ese.
    app, conn = _app_packs()
    await http(app).post("/packs", json=_pack(), headers=_h(usuario=STAFF))
    assert list(conn.claves) == [(TENANT, STAFF, CLAVE)]
    app, conn, _ = _app_invitaciones()
    await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_h_owner())
    assert list(conn.claves) == [(TENANT, STAFF, CLAVE)]


async def test_un_pedido_retomado_no_deja_que_el_original_pise_ni_borre_la_clave_del_nuevo():
    conn = ConnTurnosIdem()
    sesion = SimpleNamespace(tenant_id=TENANT, user_id=STAFF)
    huella = idem.huella_del_pedido(CLAVE, "invitacion", {})
    original = await idem.reclamar(conn, sesion, CLAVE, "invitacion", huella, retomar=True)
    assert isinstance(original, uuid.UUID)
    conn.claves[(TENANT, STAFF, CLAVE)]["segundos"] = idem.ESPERA_EN_CURSO_SEGUNDOS + 1
    nuevo = await idem.reclamar(conn, sesion, CLAVE, "invitacion", huella, retomar=True)
    assert isinstance(nuevo, uuid.UUID) and nuevo != original
    # el original termina tarde: ni guarda su respuesta ni suelta la clave del nuevo
    await idem.guardar(conn, sesion, CLAVE, original, 201, {"de": "original"})
    await conn.execute(idem.SQL_LIBERAR, TENANT, STAFF, CLAVE, original)
    fila = conn.claves[(TENANT, STAFF, CLAVE)]
    assert fila["respuesta"] is None and fila["toma"] == nuevo
    await idem.guardar(conn, sesion, CLAVE, nuevo, 201, {"de": "nuevo"})
    assert json.loads(conn.claves[(TENANT, STAFF, CLAVE)]["respuesta"]) == {"de": "nuevo"}
