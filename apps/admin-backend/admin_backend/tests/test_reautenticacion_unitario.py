"""Reautenticación con TOTP en las acciones críticas: ventana, aal, token raro y concurrencia (sin base real)."""

import asyncio
import secrets
import time
import uuid

import platform_admin as pa
import pytest
from platform_auth import IdentidadJWT
from turnos_sesion.reautenticacion import (
    TOLERANCIA_RELOJ_SEG,
    ReautenticacionRequerida,
    exigir_totp_reciente,
)

from admin_backend.config import Config, ConfigInvalida
from admin_backend.tests.soporte import app_de_prueba, bearer, config_prueba, http

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
VENTANA = 120
CODIGO = "reautenticacion_requerida"


def _identidad(totp_en):
    return IdentidadJWT(
        user_id=uuid.uuid4(), tenant_id=None, is_owner=False, is_platform_admin=True, aal="aal2", totp_en=totp_en
    )


# --- La regla, sin HTTP ------------------------------------------------------------------------------------------


def test_justo_en_el_limite_de_la_ventana_todavia_vale():
    exigir_totp_reciente(_identidad(1000.0), ahora=1000.0 + VENTANA, ventana_seg=VENTANA)


def test_un_instante_despues_del_vencimiento_ya_no_vale():
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(1000.0), ahora=1000.0 + VENTANA + 0.001, ventana_seg=VENTANA)


def test_recien_verificado_y_un_instante_antes_del_vencimiento_valen():
    exigir_totp_reciente(_identidad(1000.0), ahora=1000.0, ventana_seg=VENTANA)
    exigir_totp_reciente(_identidad(1000.0), ahora=1000.0 + VENTANA - 0.001, ventana_seg=VENTANA)


def test_sin_marca_totp_se_pide_la_reautenticacion():
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(None), ahora=1000.0, ventana_seg=VENTANA)


def test_una_marca_en_el_futuro_se_tolera_poco_y_despues_no_vale():
    exigir_totp_reciente(_identidad(1000.0 + TOLERANCIA_RELOJ_SEG), ahora=1000.0, ventana_seg=VENTANA)
    with pytest.raises(ReautenticacionRequerida):
        exigir_totp_reciente(_identidad(1000.0 + TOLERANCIA_RELOJ_SEG + 1), ahora=1000.0, ventana_seg=VENTANA)


# --- Las rutas críticas por HTTP ---------------------------------------------------------------------------------

RUTAS = {
    "dar_de_baja": ("POST", f"/tenants/{TENANT}/dar-de-baja", None, "dar_de_baja"),
    "reactivar": ("POST", f"/tenants/{TENANT}/reactivar", None, "reactivar"),
    "cambiar_owner": ("POST", f"/tenants/{TENANT}/reenviar-invitacion", {}, "reenviar_invitacion"),
    "reset_totp": (
        "POST",
        f"/tenants/{TENANT}/owner/reset-totp",
        {"motivo": "pedido del owner"},
        "resetear_totp_owner",
    ),
    "descartar_limpieza": (
        "POST",
        f"/tenants/{TENANT}/limpiezas-calendar/descartar",
        {"event_id": "evento-1", "motivo": "ya no existe en Calendar"},
        "descartar_limpieza_calendar",
    ),
}


@pytest.fixture
def llamadas(monkeypatch):
    """Cada función de dominio crítica queda reemplazada por un doble que anota que se ejecutó."""
    vistas: list[str] = []

    def doble(nombre):
        async def _f(*args, **kwargs):
            vistas.append(nombre)
            if nombre == "reenviar_invitacion":
                return pa.ResultadoInvitacion(tenant_id=TENANT, estado="pendiente")
            if nombre == "resetear_totp_owner":
                return pa.ResultadoResetTotp(tenant_id=TENANT, usuario_id=uuid.uuid4(), factores_eliminados=1)
            return None

        return _f

    for _, _, _, funcion in RUTAS.values():
        monkeypatch.setattr(pa, funcion, doble(funcion))
    return vistas


async def _llamar(app, nombre, **token):
    metodo, ruta, cuerpo, _ = RUTAS[nombre]
    async with http(app) as c:
        return await c.request(metodo, ruta, json=cuerpo, headers=bearer(**token))


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_con_un_totp_reciente_la_accion_se_ejecuta(llamadas, nombre):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, nombre, totp_hace=5)
    assert r.status_code in (200, 204), r.text
    assert llamadas == [RUTAS[nombre][3]]


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_sin_marca_o_vencido_responde_403_con_codigo_propio_y_no_ejecuta(llamadas, nombre):
    app, _, _ = app_de_prueba()
    for token in ({"totp_hace": None}, {"totp_hace": 24 * 3600}):
        r = await _llamar(app, nombre, **token)
        assert r.status_code == 403, (token, r.text)
        assert r.json()["detail"]["codigo"] == CODIGO
    assert llamadas == []


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_sin_aal2_responde_el_403_de_mfa_y_no_el_de_reautenticacion(llamadas, nombre):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, nombre, aal="aal1", totp_hace=0)
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] != CODIGO
    assert llamadas == []


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_un_token_que_no_es_de_admin_no_llega_a_la_reautenticacion(llamadas, nombre):
    app, _, _ = app_de_prueba()
    assert (await _llamar(app, nombre, is_platform_admin=False)).status_code == 403
    metodo, ruta, cuerpo, _ = RUTAS[nombre]
    async with http(app) as c:
        assert (await c.request(metodo, ruta, json=cuerpo)).status_code in (401, 403)
    assert llamadas == []


@pytest.mark.parametrize(
    "amr",
    [
        "totp",
        {"method": "totp"},
        7,
        [None],
        [{"method": "totp", "timestamp": "ahora"}],
        [{"method": "totp", "timestamp": True}],
    ],
)
async def test_un_amr_con_forma_rara_pide_reautenticacion_y_no_da_500(llamadas, amr):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, "dar_de_baja", amr=amr)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO
    assert llamadas == []


async def test_otro_metodo_de_amr_no_cuenta_como_totp(llamadas):
    app, _, _ = app_de_prueba()
    amr = [{"method": "password", "timestamp": int(time.time())}]
    r = await _llamar(app, "dar_de_baja", amr=amr)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO


async def test_otro_negocio_responde_404_de_dominio_con_un_totp_reciente(monkeypatch):
    async def reactivar(*args, **kwargs):
        raise pa.TenantNoEncontrado("El tenant no existe")

    monkeypatch.setattr(pa, "reactivar", reactivar)
    app, _, _ = app_de_prueba()
    r = await _llamar(app, "reactivar", totp_hace=1)
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "tenant_no_encontrado"


async def test_con_otro_negocio_y_sin_totp_reciente_gana_la_reautenticacion(monkeypatch):
    async def reactivar(*args, **kwargs):
        raise AssertionError("no debía ejecutarse")

    monkeypatch.setattr(pa, "reactivar", reactivar)
    app, _, _ = app_de_prueba()
    r = await _llamar(app, "reactivar", totp_hace=None)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO


async def test_la_ventana_se_toma_de_la_configuracion_y_el_borde_es_inclusivo(llamadas):
    ahora = int(time.time())
    reloj = {"t": float(ahora)}
    app, _, _ = app_de_prueba(config=config_prueba(reautenticacion_totp_seg=VENTANA, reloj_sesion=lambda: reloj["t"]))
    amr = [{"method": "totp", "timestamp": ahora}]
    reloj["t"] = ahora + VENTANA - 1
    assert (await _llamar(app, "dar_de_baja", amr=amr)).status_code == 204
    reloj["t"] = ahora + VENTANA
    assert (await _llamar(app, "dar_de_baja", amr=amr)).status_code == 204
    reloj["t"] = ahora + VENTANA + 1
    r = await _llamar(app, "dar_de_baja", amr=amr)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO
    assert llamadas == ["dar_de_baja", "dar_de_baja"]


async def test_renovar_el_totp_vuelve_a_habilitar_la_accion(llamadas):
    ahora = int(time.time())
    app, _, _ = app_de_prueba(
        config=config_prueba(reautenticacion_totp_seg=VENTANA, reloj_sesion=lambda: float(ahora + 10 * VENTANA))
    )
    viejo = [{"method": "totp", "timestamp": ahora}]
    nuevo = [{"method": "totp", "timestamp": ahora + 10 * VENTANA - 3}]
    assert (await _llamar(app, "reactivar", amr=viejo)).status_code == 403
    assert (await _llamar(app, "reactivar", amr=nuevo)).status_code == 204


async def test_pedidos_simultaneos_con_y_sin_totp_reciente_no_se_mezclan(llamadas):
    app, _, _ = app_de_prueba()
    pedidos = [_llamar(app, "dar_de_baja", totp_hace=None if i % 2 else 1) for i in range(20)]
    respuestas = await asyncio.gather(*pedidos)
    estados = [r.status_code for r in respuestas]
    assert estados == [204 if i % 2 == 0 else 403 for i in range(20)]
    assert len(llamadas) == 10


async def test_las_acciones_no_criticas_no_piden_totp_reciente(monkeypatch):
    async def suspender(*args, **kwargs):
        return None

    monkeypatch.setattr(pa, "suspender", suspender)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(f"/tenants/{TENANT}/suspender", headers=bearer(totp_hace=None))
    assert r.status_code == 204


# --- Configuración -----------------------------------------------------------------------------------------------

BASE_ENTORNO = {
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "ADMIN_DATABASE_URL": "postgresql://x@localhost/db?sslmode=require",
    "ADMIN_READONLY_DATABASE_URL": "postgresql://ro@localhost/db?sslmode=require",
    "SUPABASE_URL": "https://p.supabase.test",
    "SUPABASE_ANON_KEY": "anon",
    "ADMIN_ORIGIN": "https://admin.ejemplo.test",
}


def test_la_ventana_por_defecto_son_cinco_minutos():
    assert Config.desde_entorno(BASE_ENTORNO).reautenticacion_totp_seg == 300


@pytest.mark.parametrize(("valor", "esperado"), [("30", 30), ("1800", 1800), (" 600 ", 600)])
def test_la_ventana_configurable_acepta_los_bordes(valor, esperado):
    entorno = {**BASE_ENTORNO, "REAUTENTICACION_TOTP_SEG": valor}
    assert Config.desde_entorno(entorno).reautenticacion_totp_seg == esperado


@pytest.mark.parametrize("valor", ["29", "1801", "0", "-5", "abc", "1.5"])
def test_una_ventana_fuera_de_rango_o_ilegible_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE_ENTORNO, "REAUTENTICACION_TOTP_SEG": valor})
