"""Duración de la sesión del dashboard (12 horas sin uso, 7 días en total), con el reloj controlado."""

import secrets
import uuid
from pathlib import Path

import pytest
from turnos_sesion import MarcaSesion

from dashboard_backend.config import POLITICA_SESION
from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http, sesion_json, token

INACTIVIDAD = 12 * 3600
MAXIMO = 7 * 24 * 3600
T0 = 1_800_000_000
RAIZ = Path(__file__).resolve().parents[4]


class Reloj:
    def __init__(self, ahora: float = T0):
        self.ahora = ahora

    def __call__(self) -> float:
        return self.ahora


def _galletas(marca: str | None, refresco: str | None = None, acceso: str | None = None) -> dict[str, str]:
    jar = {}
    if acceso:
        jar["dash_acceso"] = acceso
    if refresco:
        jar["dash_refresco"] = refresco
    if marca is not None:
        jar["dash_actividad"] = marca
    return jar


def _cabecera(galletas: dict[str, str]) -> dict[str, str]:
    return {"Cookie": "; ".join(f"{k}={v}" for k, v in galletas.items()), "Origin": ORIGEN}


def test_la_politica_es_la_del_producto():
    assert POLITICA_SESION.inactividad_seg == INACTIVIDAD
    assert POLITICA_SESION.maximo_seg == MAXIMO


def test_la_cookie_de_refresco_nunca_supera_el_maximo_ni_por_defecto():
    assert config_prueba().cookie_refresh_max_age == MAXIMO
    cookies = config_prueba().cookies_sesion
    assert cookies.politica == POLITICA_SESION


def test_arquitectura_y_deploy_describen_las_mismas_duraciones():
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "**12 horas sin uso**" in arquitectura
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "| Dashboard | 12 horas sin uso | 7 días desde el ingreso |" in deploy


async def test_el_login_deja_la_marca_y_las_cookies_no_superan_el_maximo():
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1", tenant_id=uuid.uuid4())))
    async with http(app) as c:
        r = await c.post(
            "/auth/login", json={"email": "a@b.co", "password": secrets.token_urlsafe(8)}, headers={"Origin": ORIGEN}
        )
    assert r.status_code == 200
    por = {x.split("=", 1)[0]: x for x in r.headers.get_list("set-cookie")}
    assert por["dash_actividad"].startswith(f"dash_actividad={T0}.{T0};")
    assert f"Max-Age={MAXIMO}" in por["dash_refresco"]
    assert "Max-Age=3600" in por["dash_acceso"]


@pytest.mark.parametrize("segundos, vence", [(INACTIVIDAD - 1, False), (INACTIVIDAD, True), (INACTIVIDAD + 1, True)])
async def test_refrescar_en_el_borde_de_inactividad(segundos, vence):
    reloj = Reloj(T0 + segundos)
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app) as c:
        r = await c.post(
            "/auth/refrescar", headers=_cabecera(_galletas(f"{T0}.{T0}", refresco=secrets.token_urlsafe(8)))
        )
    if vence:
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
        assert any(llamada.url.path == "/auth/v1/logout" for llamada in sb.llamadas)
    else:
        assert r.status_code == 200


@pytest.mark.parametrize("segundos, vence", [(MAXIMO - 1, False), (MAXIMO, True)])
async def test_refrescar_en_el_borde_del_maximo_aunque_se_haya_usado_ahora(segundos, vence):
    reloj = Reloj(T0 + segundos)
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    marca = MarcaSesion(T0, T0 + segundos).serializar()
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(_galletas(marca, refresco=secrets.token_urlsafe(8))))
    assert (r.status_code == 401) is vence
    if vence:
        assert r.json()["detail"]["codigo"] == "no_autenticado"


async def test_una_ruta_protegida_con_la_sesion_vencida_da_401_de_dominio_y_no_500():
    reloj = Reloj(T0 + MAXIMO)
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app) as c:
        r = await c.get(
            "/local/avisos",
            headers=_cabecera(_galletas(f"{T0}.{T0 + MAXIMO - 1}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))),
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert len(sb.llamadas) == 1 and sb.llamadas[0].url.path == "/auth/v1/logout"


async def test_si_supabase_no_responde_al_invalidar_igual_da_401_y_no_500():
    reloj = Reloj(T0 + INACTIVIDAD)
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=reloj))
    sb.fallar_red("POST", "/auth/v1/logout")
    async with http(app) as c:
        r = await c.get(
            "/local/avisos",
            headers=_cabecera(_galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))),
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_una_sesion_anterior_al_despliegue_sigue_y_empieza_su_reloj_con_el_primer_uso():
    app, sb, _ = app_de_prueba(config=config_prueba(reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(_galletas(None, refresco=secrets.token_urlsafe(8))))
    assert r.status_code == 200
    actividad = next(x for x in r.headers.get_list("set-cookie") if x.startswith("dash_actividad="))
    assert actividad.startswith(f"dash_actividad={T0}.{T0};")
