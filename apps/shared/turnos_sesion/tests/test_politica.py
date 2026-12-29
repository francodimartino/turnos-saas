"""Duración de la sesión del panel: inactividad y máximo absoluto, con el reloj controlado en cada borde."""

import asyncio
import base64
import json
import re
import secrets
import uuid
from http.cookies import SimpleCookie
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request, Response
from httpx import ASGITransport, AsyncClient
from platform_auth import IdentidadJWT
from turnos_proteccion_login import ConfigIp, LimitadorIntentos, VerificadorTurnstile
from turnos_supabase_proxy import AuthNoDisponible, SesionExpirada, TokensSesion

from turnos_sesion import CookiesSesion, DependenciasSesion, MiddlewareSesionCookie, ServiciosAuth, rutas_auth
from turnos_sesion.cookies import VIDA_INVITACION_PENDIENTE_SEG
from turnos_sesion.politica import GRANULARIDAD_USO_SEG, TOLERANCIA_RELOJ_SEG, MarcaSesion, PoliticaSesion

ORIGEN = "https://panel.ejemplo.com"
INACTIVIDAD = 30 * 60
MAXIMO = 8 * 3600
POLITICA = PoliticaSesion(inactividad_seg=INACTIVIDAD, maximo_seg=MAXIMO)
T0 = 1_800_000_000
CLAVE = secrets.token_urlsafe(32)
SESION = "sesion-a"
OTRA_SESION = "sesion-b"


def _acceso(sesion: str | None = SESION) -> str:
    """Un access token con el `session_id` que Supabase le pone (la firma no se verifica en el paquete)."""

    def parte(datos: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(datos).encode()).decode().rstrip("=")

    cuerpo = {"sub": str(uuid.uuid4())} | ({} if sesion is None else {"session_id": sesion})
    return f"{parte({'alg': 'none'})}.{parte(cuerpo)}.{secrets.token_urlsafe(8)}"


class Reloj:
    def __init__(self, ahora: float = T0):
        self.ahora = ahora

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, seg: float) -> None:
        self.ahora += seg


def _tokens() -> TokensSesion:
    return TokensSesion(access_token=_acceso(), refresh_token=secrets.token_urlsafe(16), expires_in=3600)


# --- La política y la marca -----------------------------------------------------------------------------------------


def test_los_bordes_de_la_politica():
    marca = MarcaSesion(inicio=T0, ultimo_uso=T0)
    assert POLITICA.motivo_de_vencimiento(marca, T0 + INACTIVIDAD - 1) is None
    assert POLITICA.motivo_de_vencimiento(marca, T0 + INACTIVIDAD) == "inactividad"
    usada = MarcaSesion(inicio=T0, ultimo_uso=T0 + MAXIMO - 1)
    assert POLITICA.motivo_de_vencimiento(usada, T0 + MAXIMO - 1) is None
    # El máximo manda aunque la sesión se haya usado hace un segundo.
    assert POLITICA.motivo_de_vencimiento(usada, T0 + MAXIMO) == "maximo"


def test_lo_que_falta_para_el_maximo_nunca_es_negativo():
    marca = MarcaSesion(T0, T0)
    assert POLITICA.restante_seg(marca, T0) == MAXIMO
    assert POLITICA.restante_seg(marca, T0 + MAXIMO) == 0
    assert POLITICA.restante_seg(marca, T0 + MAXIMO + 999) == 0


@pytest.mark.parametrize("inactividad, maximo", [(0, 10), (10, 0), (-1, 10), (11, 10)])
def test_una_politica_incoherente_no_se_puede_crear(inactividad, maximo):
    with pytest.raises(ValueError):
        PoliticaSesion(inactividad_seg=inactividad, maximo_seg=maximo)


def test_la_marca_se_serializa_y_se_lee_igual():
    marca = MarcaSesion(T0, T0 + 5)
    assert MarcaSesion.parsear(marca.serializar(), T0 + 5) == marca


@pytest.mark.parametrize(
    "valor",
    [
        None,
        "",
        "abc",
        "1",
        f"{T0}.",
        f".{T0}",
        f"{T0}.{T0}.{T0}",
        f"-{T0}.{T0}",
        f"{T0}.{T0 - 1}",
        f"{T0} .{T0}",
        "1e9.1e9",
    ],
)
def test_una_marca_ausente_o_mal_formada_o_incoherente_se_descarta(valor):
    assert MarcaSesion.parsear(valor, T0) is None


def test_una_marca_en_el_futuro_solo_se_tolera_dentro_de_la_tolerancia_del_reloj():
    assert MarcaSesion.parsear(f"{T0}.{T0 + TOLERANCIA_RELOJ_SEG}", T0) is not None
    assert MarcaSesion.parsear(f"{T0}.{T0 + TOLERANCIA_RELOJ_SEG + 1}", T0) is None


def test_usar_la_sesion_nunca_atrasa_el_ultimo_uso():
    marca = MarcaSesion(T0, T0 + 100)
    assert marca.usada(T0 + 50).ultimo_uso == T0 + 100
    assert marca.usada(T0 + 200).ultimo_uso == T0 + 200


# --- Las cookies ----------------------------------------------------------------------------------------------------


def _cookies(reloj: Reloj, prefijo: str = "adm", clave: str = CLAVE, **kw) -> CookiesSesion:
    return CookiesSesion(
        prefijo, secure=True, samesite="strict", refresh_max_age=kw.pop("refresh_max_age", 7 * 86400),
        politica=POLITICA, clave=clave, reloj=reloj, **kw,
    )  # fmt: skip


def _firmar_texto(texto: str, prefijo: str = "adm", clave: str = CLAVE, sesion: str = SESION) -> str:
    """La marca `inicio.ultimo` con su firma; lo que no tiene esa forma se deja tal cual (una cookie ilegible)."""
    if re.fullmatch(r"\d+\.\d+", texto) is None:
        return texto
    inicio, ultimo = (int(x) for x in texto.split("."))
    return _cookies(Reloj(), prefijo, clave)._firmada(MarcaSesion(inicio, ultimo), sesion)


def _por_nombre(respuesta: Response) -> dict[str, str]:
    return {x.split("=", 1)[0]: x for x in respuesta.headers.getlist("set-cookie")}


def test_ninguna_cookie_vive_mas_que_el_maximo_de_la_sesion():
    reloj = Reloj()
    cookies = _cookies(reloj)
    respuesta = Response()
    cookies.poner(respuesta, _tokens())
    por = _por_nombre(respuesta)
    assert f"Max-Age={MAXIMO}" in por["__Host-adm_refresco"]
    assert f"Max-Age={MAXIMO}" in por["__Host-adm_actividad"]
    assert "Max-Age=3600" in por["__Host-adm_acceso"]
    assert por["__Host-adm_actividad"].startswith(f"__Host-adm_actividad={T0}.{T0}.")


def test_al_renovar_cerca_del_maximo_las_cookies_solo_viven_lo_que_falta():
    reloj = Reloj()
    cookies = _cookies(reloj)
    reloj.avanzar(MAXIMO - 600)
    respuesta = Response()
    cookies.poner(respuesta, _tokens(), marca=MarcaSesion(T0, T0 + MAXIMO - 700))
    por = _por_nombre(respuesta)
    assert all("Max-Age=600" in por[n] for n in ("__Host-adm_acceso", "__Host-adm_refresco", "__Host-adm_actividad"))
    assert por["__Host-adm_actividad"].startswith(f"__Host-adm_actividad={T0}.{T0 + MAXIMO - 600}.")


def test_la_cookie_de_refresco_configurada_nunca_supera_el_maximo():
    cookies = _cookies(Reloj(), refresh_max_age=60)
    respuesta = Response()
    cookies.poner(respuesta, _tokens())
    assert "Max-Age=60" in _por_nombre(respuesta)["__Host-adm_refresco"]


def test_borrar_borra_tambien_la_cookie_de_actividad():
    respuesta = Response()
    _cookies(Reloj()).borrar(respuesta)
    assert set(_por_nombre(respuesta)) == {"__Host-adm_acceso", "__Host-adm_refresco", "__Host-adm_actividad"}


def test_sin_politica_no_hay_cookie_de_actividad_ni_vence_nada():
    cookies = CookiesSesion("adm", secure=True, samesite="strict", refresh_max_age=60)
    respuesta = Response()
    cookies.poner(respuesta, _tokens())
    assert "__Host-adm_actividad" not in _por_nombre(respuesta)
    assert cookies.evaluar("basura", SESION) == (None, None)
    assert cookies.politica is None


# --- El middleware --------------------------------------------------------------------------------------------------


def _app(reloj: Reloj, *, al_vencer=None, prefijo: str = "adm"):
    cookies = _cookies(reloj, prefijo)
    app = FastAPI()

    @app.get("/eco")
    async def eco(request: Request):
        return {"authorization": request.headers.get("authorization")}

    @app.post("/eco")
    async def eco_post(request: Request):
        return {"ok": True}

    @app.get("/auth/login")
    async def entrar_get(request: Request):
        return {"authorization": request.headers.get("authorization")}

    @app.get("/error")
    async def error():
        raise RuntimeError("falla de una dependencia")

    app.add_middleware(
        MiddlewareSesionCookie,
        origen_permitido=ORIGEN,
        cookie_acceso=cookies.acceso,
        cookies=cookies,
        al_vencer=al_vencer,
    )
    return app, cookies


def _http(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _galletas(acceso: str, marca: MarcaSesion | None) -> dict[str, str]:
    jar = {"__Host-adm_acceso": acceso}
    if marca is not None:
        jar["__Host-adm_actividad"] = _firmar_texto(marca.serializar())
    return jar


async def _pedir(app, galletas, ruta="/eco", **kw):
    async with _http(app) as c:
        c.cookies.clear()
        return await c.get(ruta, headers={"Cookie": "; ".join(f"{k}={v}" for k, v in galletas.items())}, **kw)


async def test_una_sesion_vigente_pasa_con_el_acceso_como_bearer():
    reloj = Reloj()
    app, _ = _app(reloj)
    acceso = _acceso()
    r = await _pedir(app, _galletas(acceso, MarcaSesion(T0, T0)))
    assert r.status_code == 200 and r.json() == {"authorization": f"Bearer {acceso}"}


@pytest.mark.parametrize(
    "antes, motivo",
    [(INACTIVIDAD, "inactividad"), (INACTIVIDAD + 1, "inactividad")],
)
async def test_sin_uso_en_el_borde_o_mas_la_sesion_vence(antes, motivo):
    reloj = Reloj(T0 + antes)
    invalidadas: list[str] = []

    async def al_vencer(acceso: str) -> None:
        invalidadas.append(acceso)

    app, _ = _app(reloj, al_vencer=al_vencer)
    acceso = _acceso()
    r = await _pedir(app, _galletas(acceso, MarcaSesion(T0, T0)))
    assert r.status_code == 401
    assert r.json()["detail"]["codigo"] == "no_autenticado"
    assert invalidadas == [acceso]
    borradas = r.headers.get_list("set-cookie")
    assert {x.split("=", 1)[0] for x in borradas} == {
        "__Host-adm_acceso",
        "__Host-adm_refresco",
        "__Host-adm_actividad",
    }
    assert all("Max-Age=0" in x for x in borradas)


async def test_un_segundo_antes_del_borde_de_inactividad_la_sesion_vale():
    reloj = Reloj(T0 + INACTIVIDAD - 1)
    app, _ = _app(reloj)
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0)))
    assert r.status_code == 200


async def test_el_maximo_vence_la_sesion_aunque_se_use_todo_el_tiempo():
    reloj = Reloj(T0 + MAXIMO)
    app, _ = _app(reloj)
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0 + MAXIMO - 5)))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    reloj.ahora = T0 + MAXIMO - 1
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0 + MAXIMO - 5)))
    assert r.status_code == 200


@pytest.mark.parametrize("valor", ["basura", f"{T0}.{T0 - 1}", f"{T0}.{T0 + 100000}", f"{T0}.{T0}.{T0}"])
async def test_una_marca_invalida_se_trata_como_sesion_vencida_sin_500(valor):
    app, _ = _app(Reloj())
    r = await _pedir(app, {"__Host-adm_acceso": _acceso(), "__Host-adm_actividad": _firmar_texto(valor)})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_una_sesion_sin_cookie_de_actividad_no_vale_y_no_se_le_pone_una_nueva():
    app, _ = _app(Reloj(T0 + 5))
    r = await _pedir(app, _galletas(_acceso(), None))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert not any(
        x.startswith("__Host-adm_actividad=") and "Max-Age=0" not in x for x in r.headers.get_list("set-cookie")
    )


async def test_si_invalidar_en_el_proveedor_falla_igual_responde_401_y_no_500():
    reloj = Reloj(T0 + INACTIVIDAD)

    async def al_vencer(acceso: str) -> None:
        raise AuthNoDisponible()

    app, _ = _app(reloj, al_vencer=al_vencer)
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0)))
    assert r.status_code == 401


async def test_un_authorization_explicito_no_pasa_por_la_politica():
    app, _ = _app(Reloj(T0 + MAXIMO * 2))
    async with _http(app) as c:
        r = await c.get("/eco", headers={"Authorization": "Bearer explicito"})
    assert r.status_code == 200 and r.json() == {"authorization": "Bearer explicito"}


async def test_sin_cookie_de_acceso_el_middleware_no_decide_nada():
    app, _ = _app(Reloj(T0 + MAXIMO * 2))
    async with _http(app) as c:
        r = await c.get("/eco")
    assert r.status_code == 200 and r.json() == {"authorization": None}


async def test_entrar_renovar_y_salir_se_resuelven_aunque_la_sesion_haya_vencido():
    app, _ = _app(Reloj(T0 + MAXIMO * 2))
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0)), ruta="/auth/login")
    assert r.status_code == 200


async def test_usar_la_sesion_renueva_el_ultimo_uso_solo_pasado_el_minuto():
    reloj = Reloj(T0 + GRANULARIDAD_USO_SEG - 1)
    app, _ = _app(reloj)
    galletas = _galletas(_acceso(), MarcaSesion(T0, T0))
    r = await _pedir(app, galletas)
    assert "set-cookie" not in r.headers
    reloj.avanzar(1)
    r = await _pedir(app, galletas)
    assert r.headers["set-cookie"].startswith(f"__Host-adm_actividad={T0}.{T0 + GRANULARIDAD_USO_SEG}.")
    assert f"Max-Age={MAXIMO - GRANULARIDAD_USO_SEG}" in r.headers["set-cookie"]


async def test_renovar_el_uso_extiende_la_inactividad_pero_no_el_maximo():
    reloj = Reloj(T0 + INACTIVIDAD - 10)
    app, _ = _app(reloj)
    acceso = _acceso()
    r = await _pedir(app, _galletas(acceso, MarcaSesion(T0, T0)))
    nueva = _cookies(reloj).marca_de(r.headers["set-cookie"].split(";")[0].split("=", 1)[1], SESION)
    assert nueva == MarcaSesion(T0, T0 + INACTIVIDAD - 10)
    reloj.avanzar(INACTIVIDAD - 1)
    assert (await _pedir(app, _galletas(acceso, nueva))).status_code == 200
    reloj.avanzar(1)
    assert (await _pedir(app, _galletas(acceso, nueva))).status_code == 401


async def test_una_falla_del_servicio_no_toca_la_cookie_de_actividad_ni_se_traga():
    reloj = Reloj(T0 + GRANULARIDAD_USO_SEG)
    app, _ = _app(reloj)
    with pytest.raises(RuntimeError):
        await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0)), ruta="/error")


async def test_pedidos_simultaneos_con_la_misma_sesion_vencida_dan_todos_401_y_vigente_todos_200():
    reloj = Reloj(T0 + 10)
    app, _ = _app(reloj)
    galletas = _galletas(_acceso(), MarcaSesion(T0, T0))
    ok = await asyncio.gather(*[_pedir(app, galletas) for _ in range(10)])
    assert {r.status_code for r in ok} == {200}
    reloj.ahora = T0 + INACTIVIDAD
    vencidas = await asyncio.gather(*[_pedir(app, galletas) for _ in range(10)])
    assert {r.status_code for r in vencidas} == {401}


async def test_un_metodo_que_escribe_sin_origen_sigue_dando_403_antes_que_la_politica():
    app, _ = _app(Reloj(T0 + MAXIMO))
    async with _http(app) as c:
        r = await c.post("/eco", headers={"Cookie": "__Host-adm_acceso=x"})
    assert r.status_code == 403


# --- /auth/refrescar, /auth/login y /auth/mfa/verificar -------------------------------------------------------------


class _Cliente:
    def __init__(self):
        self.cerradas: list[str] = []
        self.refrescos: list[str] = []
        self.verificados: list[str] = []
        self.refresco_falla = False
        self.error_de_refresco: Exception = SesionExpirada()
        self.tokens = _tokens()

    async def login_password(self, email, password):
        return self.tokens

    async def refrescar(self, refresh):
        self.refrescos.append(refresh)
        if self.refresco_falla:
            raise self.error_de_refresco
        return self.tokens

    async def cerrar_sesion(self, acceso):
        self.cerradas.append(acceso)
        return True

    async def verificar_totp(self, acceso, factor_id, codigo):
        self.verificados.append(acceso)
        return self.tokens


class _Verificador:
    def verificar(self, token):
        return IdentidadJWT(user_id=uuid.uuid4(), tenant_id=None, is_owner=False, is_platform_admin=True, aal="aal2")

    def revocar(self, identidad):
        pass


async def _sin_sesion(request: Request):
    return SimpleNamespace(user_id=uuid.uuid4(), tenant_id=None, aal="aal1")


def _app_auth(reloj: Reloj):
    cliente, auditoria = _Cliente(), []

    async def auditar(accion, quien, metadata=None):
        auditoria.append(accion)

    async def cuerpo_sesion(request):
        return {}

    app = FastAPI()
    app.include_router(rutas_auth.router)
    app.state.dependencias = DependenciasSesion(_sin_sesion, _sin_sesion, actor_type="x")
    cookies = _cookies(reloj)
    app.state.auth = ServiciosAuth(
        cliente=cliente,  # type: ignore[arg-type]
        verificador=_Verificador(),  # type: ignore[arg-type]
        cookies=cookies,
        turnstile=VerificadorTurnstile(None),
        config_ip=ConfigIp(),
        por_ip=LimitadorIntentos(100, 60),
        por_email=LimitadorIntentos(100, 60),
        por_ip_refresco=LimitadorIntentos(100, 60),
        nombre_totp="Turnos",
        codigo_sin_acceso="sin_acceso_x",
        mensaje_sin_acceso="sin acceso",
        tiene_acceso=lambda i: True,
        exige_mfa=lambda i: False,
        auditar=auditar,
        cuerpo_sesion=cuerpo_sesion,
    )
    return app, cliente, auditoria


async def _refrescar(app, marca: str | None, refresco: str):
    galletas = {"__Host-adm_refresco": refresco}
    if marca is not None:
        galletas["__Host-adm_actividad"] = _firmar_texto(marca)
    async with _http(app) as c:
        return await c.post("/auth/refrescar", headers={"Cookie": "; ".join(f"{k}={v}" for k, v in galletas.items())})


async def test_el_login_empieza_la_sesion_con_su_marca():
    reloj = Reloj()
    app, _, _ = _app_auth(reloj)
    async with _http(app) as c:
        r = await c.post("/auth/login", json={"email": "a@b.com", "password": secrets.token_urlsafe(8)})
    assert r.status_code == 200
    actividad = next(x for x in r.headers.get_list("set-cookie") if x.startswith("__Host-adm_actividad="))
    assert actividad.startswith(f"__Host-adm_actividad={T0}.{T0}.")


async def test_refrescar_a_tiempo_conserva_el_inicio_y_actualiza_el_ultimo_uso():
    reloj = Reloj(T0 + INACTIVIDAD - 1)
    app, cliente, auditoria = _app_auth(reloj)
    refresco = secrets.token_urlsafe(12)
    r = await _refrescar(app, f"{T0}.{T0}", refresco)
    assert r.status_code == 200 and cliente.refrescos == [refresco] and cliente.cerradas == []
    actividad = next(x for x in r.headers.get_list("set-cookie") if x.startswith("__Host-adm_actividad="))
    assert actividad.startswith(f"__Host-adm_actividad={T0}.{T0 + INACTIVIDAD - 1}.")
    assert auditoria == ["auth_session_refreshed"]


@pytest.mark.parametrize(
    "ahora, marca",
    [
        (T0 + INACTIVIDAD, f"{T0}.{T0}"),
        (T0 + MAXIMO, f"{T0}.{T0 + MAXIMO - 1}"),
        (T0, "basura"),
    ],
)
async def test_refrescar_con_la_sesion_vencida_da_401_no_autenticado_y_la_cierra(ahora, marca):
    app, cliente, auditoria = _app_auth(Reloj(ahora))
    r = await _refrescar(app, marca, secrets.token_urlsafe(12))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert len(cliente.cerradas) == 1
    assert {x.split("=", 1)[0] for x in r.headers.get_list("set-cookie")} == {
        "__Host-adm_acceso",
        "__Host-adm_refresco",
        "__Host-adm_actividad",
    }
    assert auditoria == []


async def test_si_el_proveedor_ya_no_acepta_el_refresco_vencido_igual_da_401_sin_500():
    app, cliente, _ = _app_auth(Reloj(T0 + MAXIMO))
    cliente.refresco_falla = True
    r = await _refrescar(app, f"{T0}.{T0}", secrets.token_urlsafe(12))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert cliente.cerradas == []


async def test_refrescos_simultaneos_de_una_sesion_vencida_dan_todos_401():
    app, _, _ = _app_auth(Reloj(T0 + INACTIVIDAD))
    respuestas = await asyncio.gather(*[_refrescar(app, f"{T0}.{T0}", secrets.token_urlsafe(12)) for _ in range(8)])
    assert {r.status_code for r in respuestas} == {401}


async def test_refrescar_sin_cookie_de_actividad_da_401_invalida_la_sesion_y_no_la_renueva():
    app, cliente, _ = _app_auth(Reloj(T0 + 7))
    r = await _refrescar(app, None, secrets.token_urlsafe(12))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert not any(
        x.startswith("__Host-adm_actividad=") and "Max-Age=0" not in x for x in r.headers.get_list("set-cookie")
    )
    assert cliente.cerradas != []


async def test_un_pedido_rechazado_no_cuenta_como_uso():
    reloj = Reloj(T0 + GRANULARIDAD_USO_SEG)
    app, _ = _app(reloj)
    r = await _pedir(app, _galletas(_acceso(), MarcaSesion(T0, T0)), ruta="/no-existe")
    assert r.status_code == 404 and "set-cookie" not in r.headers


# --- La firma de la cookie de actividad -----------------------------------------------------------------------------


def _con_cookie(prefijo: str, cookie_actividad: str, reloj: Reloj, clave: str = CLAVE):
    cookies = _cookies(reloj, prefijo, clave)
    app = FastAPI()

    @app.get("/eco")
    async def eco(request: Request):
        return {"ok": True}

    app.add_middleware(MiddlewareSesionCookie, origen_permitido=ORIGEN, cookie_acceso=cookies.acceso, cookies=cookies)
    return app, {cookies.acceso: _acceso(), cookies.actividad: cookie_actividad}


def _cookie_valida(prefijo: str = "adm", clave: str = CLAVE, marca: MarcaSesion | None = None) -> str:
    return _cookies(Reloj(), prefijo, clave)._firmada(marca or MarcaSesion(T0, T0), SESION)


async def _eco(prefijo, cookie, reloj=None, clave=CLAVE):
    app, galletas = _con_cookie(prefijo, cookie, reloj or Reloj(), clave)
    return await _pedir(app, galletas, ruta="/eco") if prefijo == "adm" else await _pedir_prefijo(app, galletas)


async def _pedir_prefijo(app, galletas):
    async with _http(app) as c:
        return await c.get("/eco", headers={"Cookie": "; ".join(f"{k}={v}" for k, v in galletas.items())})


async def test_una_cookie_con_firma_valida_pasa():
    assert (await _eco("adm", _cookie_valida())).status_code == 200


async def test_una_marca_con_la_firma_adulterada_corta_la_sesion():
    cookie = _cookie_valida()
    adulterada = cookie[:-1] + ("0" if cookie[-1] != "0" else "1")
    r = await _eco("adm", adulterada)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_estirar_la_marca_sin_poder_firmarla_corta_la_sesion():
    firma = _cookie_valida().rsplit(".", 1)[1]
    r = await _eco("adm", f"{T0 + MAXIMO}.{T0 + MAXIMO}.{firma}", Reloj(T0 + MAXIMO))
    assert r.status_code == 401


@pytest.mark.parametrize("cookie", [f"{T0}.{T0}", f"{T0}.{T0}.", f"{T0}.{T0}.zz", f".{T0}.{T0}", "x.y.z.w"])
async def test_una_marca_sin_firma_o_con_firma_ilegible_corta_la_sesion(cookie):
    r = await _eco("adm", cookie)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_la_cookie_de_otro_backend_no_vale_aunque_compartan_la_clave():
    del_dashboard = _cookie_valida("dash")
    r = await _eco("adm", del_dashboard)
    assert r.status_code == 401


async def test_una_clave_rotada_corta_las_sesiones_firmadas_con_la_anterior():
    anterior = _cookie_valida(clave=secrets.token_urlsafe(32))
    r = await _eco("adm", anterior)
    assert r.status_code == 401


def test_la_clave_firmante_no_es_la_configurada_tal_cual():
    cookies = _cookies(Reloj())
    marca = MarcaSesion(T0, T0)
    import hashlib
    import hmac

    directa = hmac.new(
        CLAVE.encode(), f"__Host-adm_actividad.{marca.serializar()}".encode(), hashlib.sha256
    ).hexdigest()
    assert cookies._firma(marca, SESION) != directa


def test_una_politica_sin_clave_no_se_puede_armar():
    with pytest.raises(ValueError):
        CookiesSesion("adm", secure=True, samesite="strict", refresh_max_age=60, politica=POLITICA)


async def test_refrescar_con_la_firma_adulterada_da_401_y_cierra_la_sesion():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    valida = _cookie_valida()
    adulterada = valida[:-1] + ("1" if valida[-1] == "0" else "0")
    async with _http(app) as c:
        r = await c.post(
            "/auth/refrescar",
            headers={"Cookie": f"__Host-adm_refresco={secrets.token_urlsafe(8)}; __Host-adm_actividad={adulterada}"},
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert len(cliente.cerradas) == 1


async def test_refrescar_con_la_cookie_de_otro_backend_da_401():
    app, _, _ = _app_auth(Reloj(T0 + 5))
    async with _http(app) as c:
        r = await c.post(
            "/auth/refrescar",
            headers={
                "Cookie": (
                    f"__Host-adm_refresco={secrets.token_urlsafe(8)}; __Host-adm_actividad={_cookie_valida('dash')}"
                )
            },
        )
    assert r.status_code == 401


# --- La sesión guardada de una invitación pendiente ------------------------------------------------------------------


def _valor_invitacion(respuesta: Response) -> str:
    jarra: SimpleCookie = SimpleCookie()
    jarra.load(_por_nombre(respuesta)["__Host-adm_invitacion"])
    return jarra["__Host-adm_invitacion"].value


@pytest.mark.parametrize(("pasan_seg", "vale"), [(0, True), (VIDA_INVITACION_PENDIENTE_SEG - 1, True),
                                                  (VIDA_INVITACION_PENDIENTE_SEG, True),
                                                  (VIDA_INVITACION_PENDIENTE_SEG + 1, False)])  # fmt: skip
def test_la_sesion_de_una_invitacion_pendiente_vale_hasta_los_900_segundos_y_despues_no(pasan_seg, vale):
    reloj = Reloj()
    cookies = _cookies(reloj)
    tokens = _tokens()
    respuesta = Response()
    assert cookies.poner_invitacion_pendiente(respuesta, tokens, "enlace-1") is True
    assert f"Max-Age={VIDA_INVITACION_PENDIENTE_SEG}" in _por_nombre(respuesta)["__Host-adm_invitacion"]
    reloj.avanzar(pasan_seg)
    guardada = cookies.invitacion_pendiente(_valor_invitacion(respuesta), "enlace-1")
    if vale:
        assert guardada is not None and guardada.access_token == tokens.access_token
    else:
        assert guardada is None  # vencida: no se usa, el enlace ya está gastado


# --- La marca va ligada a la sesión ---------------------------------------------------------------------------------


async def test_refrescar_la_sesion_a_con_la_cookie_valida_de_la_sesion_b_da_401_y_no_renueva():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    cliente.tokens = TokensSesion(access_token=_acceso(SESION), refresh_token="refresco-a", expires_in=3600)
    cookie_de_b = _firmar_texto(f"{T0}.{T0}", sesion=OTRA_SESION)
    async with _http(app) as c:
        r = await c.post(
            "/auth/refrescar",
            headers={"Cookie": f"__Host-adm_refresco=refresco-a; __Host-adm_actividad={cookie_de_b}"},
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert cliente.cerradas == [cliente.tokens.access_token]
    assert not any(
        x.startswith("__Host-adm_actividad=") and "Max-Age=0" not in x for x in r.headers.get_list("set-cookie")
    )
    assert not any(
        x.startswith("__Host-adm_acceso=") and "Max-Age=0" not in x for x in r.headers.get_list("set-cookie")
    )


async def test_refrescar_con_un_token_sin_session_id_da_401_y_no_renueva():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    cliente.tokens = TokensSesion(access_token=_acceso(None), refresh_token="refresco-a", expires_in=3600)
    r = await _refrescar(app, f"{T0}.{T0}", "refresco-a")
    assert r.status_code == 401
    assert not any(
        x.startswith("__Host-adm_acceso=") and "Max-Age=0" not in x for x in r.headers.get_list("set-cookie")
    )


async def test_el_middleware_rechaza_la_cookie_de_actividad_de_otra_sesion():
    app, _ = _app(Reloj(T0 + 5))
    galletas = {
        "__Host-adm_acceso": _acceso(SESION),
        "__Host-adm_actividad": _firmar_texto(f"{T0}.{T0}", sesion=OTRA_SESION),
    }
    r = await _pedir(app, galletas)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_el_middleware_rechaza_un_access_token_sin_session_id():
    app, _ = _app(Reloj(T0 + 5))
    r = await _pedir(app, {"__Host-adm_acceso": _acceso(None), "__Host-adm_actividad": _firmar_texto(f"{T0}.{T0}")})
    assert r.status_code == 401


async def test_la_cookie_renovada_por_el_middleware_sigue_ligada_a_la_misma_sesion():
    reloj = Reloj(T0 + GRANULARIDAD_USO_SEG)
    app, cookies = _app(reloj)
    r = await _pedir(app, _galletas(_acceso(SESION), MarcaSesion(T0, T0)))
    valor = r.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    assert cookies.marca_de(valor, SESION) is not None
    assert cookies.marca_de(valor, OTRA_SESION) is None


async def _verificar_mfa(app, acceso: str, cookie: str | None):
    headers = {"Authorization": f"Bearer {acceso}", "Origin": ORIGEN}
    if cookie is not None:
        headers["Cookie"] = f"__Host-adm_actividad={cookie}"
    async with _http(app) as c:
        return await c.post(
            "/auth/mfa/verificar", json={"factor_id": str(uuid.uuid4()), "codigo": "123456"}, headers=headers
        )


async def test_verificar_mfa_con_authorization_y_la_marca_ausente_da_401_sin_cookies_nuevas():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    r = await _verificar_mfa(app, _acceso(SESION), None)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert "set-cookie" not in r.headers and cliente.verificados == []


@pytest.mark.parametrize("segundos", [INACTIVIDAD, MAXIMO])
async def test_verificar_mfa_con_la_marca_vencida_da_401_sin_cookies_nuevas(segundos):
    app, cliente, _ = _app_auth(Reloj(T0 + segundos))
    r = await _verificar_mfa(app, _acceso(SESION), _firmar_texto(f"{T0}.{T0}"))
    assert r.status_code == 401
    assert "set-cookie" not in r.headers and cliente.verificados == []


async def test_verificar_mfa_con_la_marca_de_otra_sesion_da_401_sin_cookies_nuevas():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    r = await _verificar_mfa(app, _acceso(SESION), _firmar_texto(f"{T0}.{T0}", sesion=OTRA_SESION))
    assert r.status_code == 401
    assert "set-cookie" not in r.headers and cliente.verificados == []


async def test_verificar_mfa_con_la_marca_de_su_sesion_conserva_cuando_empezo():
    app, cliente, _ = _app_auth(Reloj(T0 + 600))
    r = await _verificar_mfa(app, _acceso(SESION), _firmar_texto(f"{T0}.{T0 + 100}"))
    assert r.status_code == 200 and cliente.verificados != []
    actividad = next(x for x in r.headers.get_list("set-cookie") if x.startswith("__Host-adm_actividad="))
    assert actividad.startswith(f"__Host-adm_actividad={T0}.{T0 + 600}.")


# --- Un access token ilegible nunca termina en 500 ------------------------------------------------------------------


def _b64(crudo: bytes) -> str:
    return base64.urlsafe_b64encode(crudo).decode().rstrip("=")


_PAYLOADS_ILEGIBLES = {
    "muy_anidado": _b64(b"[" * 5000),
    "muy_anidado_y_enorme": _b64(b"[" * 200_000),
    "no_es_base64": "!!!%%%###",
    "no_es_json": _b64(b"esto no es json"),
    "no_es_utf8": _b64(b"\xff\xfe\xfa"),
    "json_no_es_objeto": _b64(b'["session_id", "x"]'),
    "json_sin_session_id": _b64(b'{"sub": "x"}'),
    "session_id_no_es_texto": _b64(b'{"session_id": 5}'),
    "session_id_vacio": _b64(b'{"session_id": ""}'),
    "session_id_enorme": _b64(json.dumps({"session_id": "x" * 5000}).encode()),
    "vacio": "",
}


@pytest.mark.parametrize("prefijo", ["dash", "adm"])
@pytest.mark.parametrize("caso", list(_PAYLOADS_ILEGIBLES))
async def test_un_access_token_ilegible_en_la_cookie_da_401_no_autenticado_y_nunca_500(prefijo, caso):
    app, cookies = _app(Reloj(T0 + 5), prefijo=prefijo)
    galletas = {
        cookies.acceso: f"a.{_PAYLOADS_ILEGIBLES[caso]}.c",
        cookies.actividad: _firmar_texto(f"{T0}.{T0}", prefijo=prefijo),
    }
    r = await _pedir(app, galletas)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


@pytest.mark.parametrize("token", ["", "a", "a.b", "a.b.c.d", "...", "a..c"])
def test_sesion_de_acceso_con_la_forma_equivocada_es_sin_sesion(token):
    from turnos_sesion.cookies import sesion_de_acceso

    assert sesion_de_acceso(token) is None


def test_sesion_de_acceso_con_un_payload_muy_anidado_no_lanza():
    from turnos_sesion.cookies import sesion_de_acceso

    assert sesion_de_acceso(f"a.{_b64(b'[' * 100_000)}.c") is None


# --- /auth/refrescar sin cookie de actividad ------------------------------------------------------------------------


def _sin_cookies_nuevas(r) -> bool:
    """Ninguna cookie emitida con valor: solo borrados (`Max-Age=0`)."""
    return all("Max-Age=0" in x for x in r.headers.get_list("set-cookie"))


@pytest.mark.parametrize("error", [SesionExpirada(), AuthNoDisponible()])
async def test_refrescar_sin_cookie_de_actividad_con_el_proveedor_fallando_da_401_y_borra_las_tres_cookies(error):
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    cliente.refresco_falla = True
    cliente.error_de_refresco = error
    r = await _refrescar(app, None, secrets.token_urlsafe(12))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    borradas = {x.split("=", 1)[0] for x in r.headers.get_list("set-cookie")}
    assert borradas == {"__Host-adm_acceso", "__Host-adm_refresco", "__Host-adm_actividad"}
    assert _sin_cookies_nuevas(r)
    assert cliente.cerradas == []


async def test_refrescos_simultaneos_sin_cookie_de_actividad_dan_todos_401_y_ninguna_cookie_nueva():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    respuestas = await asyncio.gather(*[_refrescar(app, None, secrets.token_urlsafe(12)) for _ in range(8)])
    assert {r.status_code for r in respuestas} == {401}
    assert all(_sin_cookies_nuevas(r) for r in respuestas)
    assert all(r.json()["detail"]["codigo"] == "no_autenticado" for r in respuestas)
    assert len(cliente.cerradas) == 8


async def test_refrescos_simultaneos_sin_cookie_de_actividad_con_el_proveedor_fallando_dan_todos_401():
    app, cliente, _ = _app_auth(Reloj(T0 + 5))
    cliente.refresco_falla = True
    cliente.error_de_refresco = AuthNoDisponible()
    respuestas = await asyncio.gather(*[_refrescar(app, None, secrets.token_urlsafe(12)) for _ in range(8)])
    assert {r.status_code for r in respuestas} == {401}
    assert all(_sin_cookies_nuevas(r) for r in respuestas)
