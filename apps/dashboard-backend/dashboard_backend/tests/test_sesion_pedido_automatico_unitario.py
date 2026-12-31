"""Un pedido que el panel hace solo (sin que nadie toque nada) no cuenta como uso de la sesión."""

import secrets
import uuid

import pytest

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http, sesion_json, token
from dashboard_backend.tests.test_sesion_duracion_unitario import (
    CLAVE,
    INACTIVIDAD,
    T0,
    Reloj,
    _cabecera,
    _galletas,
)

AUTOMATICO = {"X-Pedido-Automatico": "1"}
ACTIVIDAD = "__Host-dash_actividad="


def _app(reloj: Reloj):
    app, sb, pool = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    return app, sb


def _actividad_nueva(respuesta) -> str | None:
    """El valor de la cookie de actividad que escribe la respuesta, si escribe una."""
    for cookie in respuesta.headers.get_list("set-cookie"):
        if cookie.startswith(ACTIVIDAD) and "Max-Age=0" not in cookie:
            return cookie.removeprefix(ACTIVIDAD).split(";")[0]
    return None


async def _pedir(reloj: Reloj, pasos: list[int], extra: dict[str, str]) -> list[int]:
    """Pide `/auth/sesion` en cada instante con la cookie de actividad que el navegador tendría guardada."""
    app, _ = _app(reloj)
    galletas = _galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))
    estados = []
    async with http(app) as c:
        for segundos in pasos:
            reloj.ahora = T0 + segundos
            r = await c.get("/auth/sesion", headers={**_cabecera(galletas), **extra})
            estados.append(r.status_code)
            nueva = _actividad_nueva(r)
            if nueva:
                galletas["__Host-dash_actividad"] = nueva
    return estados


PASOS = [3600, 6 * 3600, INACTIVIDAD - 60, INACTIVIDAD]


async def test_con_solo_pedidos_automaticos_la_sesion_vence_a_las_12_horas():
    assert await _pedir(Reloj(), PASOS, AUTOMATICO) == [200, 200, 200, 401]


async def test_un_pedido_de_la_persona_renueva_el_uso():
    assert await _pedir(Reloj(), PASOS, {}) == [200, 200, 200, 200]


@pytest.mark.parametrize("valor", ["0", "", "no"])
async def test_la_marca_vale_con_cualquier_valor(valor):
    assert await _pedir(Reloj(), PASOS, {"X-Pedido-Automatico": valor}) == [200, 200, 200, 401]


async def test_la_marca_no_revive_una_sesion_vencida():
    assert await _pedir(Reloj(), [INACTIVIDAD + 1], AUTOMATICO) == [401]


async def test_refrescar_por_un_pedido_automatico_no_renueva_el_uso():
    reloj = Reloj(T0 + INACTIVIDAD - 100)
    app, _ = _app(reloj)
    galletas = _galletas(f"{T0}.{T0}", refresco=secrets.token_urlsafe(8))
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers={**_cabecera(galletas), **AUTOMATICO})
        assert r.status_code == 200
        assert _actividad_nueva(r) is None
        # Con el token recién renovado, las 12 horas sin uso se siguen cumpliendo a la misma hora.
        reloj.ahora = T0 + INACTIVIDAD
        con_acceso = _galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))
        despues = await c.get("/auth/sesion", headers=_cabecera(con_acceso))
    assert despues.status_code == 401


async def test_refrescar_por_un_pedido_de_la_persona_si_renueva_el_uso():
    app, _ = _app(Reloj(T0 + INACTIVIDAD - 100))
    galletas = _galletas(f"{T0}.{T0}", refresco=secrets.token_urlsafe(8))
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(galletas))
    assert (_actividad_nueva(r) or "").startswith(f"{T0}.{T0 + INACTIVIDAD - 100}.")


async def test_el_preflight_admite_la_marca_de_pedido_automatico():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.options(
            "/hoy",
            headers={
                "Origin": ORIGEN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-negocio-id,x-pedido-automatico",
            },
        )
    assert r.status_code == 200
    assert "x-pedido-automatico" in r.headers["access-control-allow-headers"].lower()
