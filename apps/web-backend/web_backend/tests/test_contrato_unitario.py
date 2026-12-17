"""El contrato OpenAPI del web-backend describe lo que el servicio hace de verdad.

Recorre todas las rutas de la app: cada una declara su modelo de respuesta (sin datos internos), los cuerpos que se
leen a mano igual aparecen en el contrato, y toda respuesta de error que el servicio da es una de las declaradas, con
la forma única `{"detail": {"codigo", "mensaje"}}`. El archivo versionado lo compara `tests/test_contrato_openapi.py`.
"""

import uuid
from typing import Any

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel, TypeAdapter

from web_backend import (
    esquemas_acceso,
    esquemas_reservas,
    rutas_acceso,
    rutas_cambios,
    rutas_datos,
    rutas_negocio,
    rutas_reservas,
)
from web_backend.entrada import MAX_BYTES_URL
from web_backend.tests.soporte import ORIGEN, app_de_prueba, http
from web_backend.tests.test_reservas_unitario import _encabezados

RESERVA = str(uuid.uuid4())
# Propiedades que ninguna respuesta puede traer: ids internos, secretos y datos de la infraestructura.
PROHIBIDAS_EN_RESPUESTAS = {
    "tenant_id",
    "tenant",
    "end_customer_id",
    "ficha_id",
    "customer_id",
    "session_id",
    "sesion_id",
    "token",
    "token_hash",
    "hash",
    "ip",
    "ip_hash",
    "email_hash",
    "clave",
    "secret",
    "password",
}
CUERPOS_LEIDOS_A_MANO: dict[tuple[str, str], type[BaseModel]] = {
    ("post", "/negocios/{slug}/reservas"): esquemas_reservas.ReservaIn,
    ("post", "/negocios/{slug}/reservas/{reserva_id}/mover"): esquemas_reservas.MovimientoIn,
}
CUERPOS_DECLARADOS: dict[tuple[str, str], type[BaseModel]] = {
    ("post", "/negocios/{slug}/codigos"): esquemas_acceso.PedirCodigoIn,
    ("post", "/negocios/{slug}/sesion"): esquemas_acceso.IniciarSesionIn,
    ("post", "/negocios/{slug}/sesion/reautenticar"): esquemas_acceso.ReautenticarIn,
}
FORMAS_DE_ERROR = {"ErrorOut", "ErrorParametrosOut", "ErrorFueraDePlazoOut", "ErrorRedirigidoOut"}


@pytest.fixture(scope="module")
def app():
    return app_de_prueba()[0]


@pytest.fixture(scope="module")
def contrato(app) -> dict:
    return app.openapi()


def _rutas(app) -> list[APIRoute]:
    """Todas las rutas: las de la app y las de cada router de módulo (según la versión de FastAPI, `app.routes` trae
    los routers incluidos sin desplegar)."""
    rutas = [r for r in app.routes if isinstance(r, APIRoute)]
    for router in (
        rutas_acceso.router,
        rutas_cambios.router,
        rutas_datos.router,
        rutas_negocio.router,
        rutas_reservas.router,
    ):
        rutas += [r for r in router.routes if isinstance(r, APIRoute)]
    return rutas


def _operaciones(contrato) -> list[tuple[str, str, dict]]:
    return [(m, ruta, op) for ruta, ops in contrato["paths"].items() for m, op in ops.items()]


def _referenciados(nodo: Any, esquemas: dict, vistos: set[str] | None = None) -> set[str]:
    """Los modelos a los que apunta un nodo del contrato, recursivamente."""
    vistos = set() if vistos is None else vistos
    if isinstance(nodo, dict):
        for clave, valor in nodo.items():
            if clave == "$ref":
                nombre = valor.rsplit("/", 1)[-1]
                if nombre not in vistos:
                    vistos.add(nombre)
                    _referenciados(esquemas[nombre], esquemas, vistos)
            else:
                _referenciados(valor, esquemas, vistos)
    elif isinstance(nodo, list):
        for valor in nodo:
            _referenciados(valor, esquemas, vistos)
    return vistos


def _modelos_de_respuesta(op: dict, esquemas: dict, *, errores: bool) -> set[str]:
    nodo = {e: r for e, r in op["responses"].items() if (int(e) >= 400) == errores}
    return _referenciados(nodo, esquemas)


# --- Respuestas declaradas ----------------------------------------------------------------------------------------


def test_las_rutas_recorridas_son_las_del_contrato(app, contrato):
    recorridas = {(m.lower(), r.path) for r in _rutas(app) for m in r.methods if m != "HEAD"}
    assert recorridas == {(m, ruta) for m, ruta, _ in _operaciones(contrato)}
    assert len(recorridas) == 15


def test_toda_ruta_declara_su_modelo_de_respuesta(app):
    rutas = _rutas(app)
    sin_modelo = [f"{sorted(r.methods)} {r.path}" for r in rutas if r.response_model is None and r.status_code != 204]
    assert sin_modelo == []


def test_las_respuestas_de_exito_declaran_su_esquema_en_el_contrato(contrato):
    for metodo, ruta, op in _operaciones(contrato):
        exito = {e: r for e, r in op["responses"].items() if e.startswith("2")}
        assert exito, f"{metodo} {ruta} no declara respuesta de éxito"
        for estado, respuesta in exito.items():
            if estado != "204":
                esquema = respuesta["content"]["application/json"]["schema"]
                assert esquema, f"{metodo} {ruta} {estado} sin esquema"


def test_ninguna_respuesta_lleva_datos_internos_y_todos_sus_campos_son_obligatorios(contrato):
    esquemas = contrato["components"]["schemas"]
    for metodo, ruta, op in _operaciones(contrato):
        for nombre in _modelos_de_respuesta(op, esquemas, errores=False):
            modelo = esquemas[nombre]
            propiedades = set(modelo.get("properties", {}))
            assert not propiedades & PROHIBIDAS_EN_RESPUESTAS, f"{metodo} {ruta}: {nombre}"
            assert set(modelo.get("required", [])) == propiedades, f"{nombre}: campos opcionales en la respuesta"


def test_el_contrato_no_trae_los_errores_de_validacion_de_fastapi(contrato):
    # La validación real responde 422 con la forma única: el esquema por defecto de FastAPI sería falso.
    esquemas = set(contrato["components"]["schemas"])
    assert not esquemas & {"HTTPValidationError", "ValidationError"}


# --- Cuerpos de entrada -------------------------------------------------------------------------------------------


def test_los_cuerpos_que_se_leen_a_mano_igual_estan_en_el_contrato(contrato):
    esquemas = contrato["components"]["schemas"]
    for (metodo, ruta), modelo in {**CUERPOS_LEIDOS_A_MANO, **CUERPOS_DECLARADOS}.items():
        cuerpo = contrato["paths"][ruta][metodo]["requestBody"]
        assert cuerpo["required"] is True
        assert cuerpo["content"]["application/json"]["schema"] == {"$ref": f"#/components/schemas/{modelo.__name__}"}
        declarado = esquemas[modelo.__name__]
        assert set(declarado["properties"]) == set(modelo.model_fields)
        assert declarado["additionalProperties"] is False


def test_solo_las_rutas_con_cuerpo_lo_declaran(contrato):
    con_cuerpo = {(m, r) for (m, r, op) in _operaciones(contrato) if "requestBody" in op}
    assert con_cuerpo == set(CUERPOS_LEIDOS_A_MANO) | set(CUERPOS_DECLARADOS)


def test_los_modelos_de_entrada_viven_en_los_esquemas(contrato):
    for modelo in {**CUERPOS_LEIDOS_A_MANO, **CUERPOS_DECLARADOS}.values():
        assert modelo.__module__.rsplit(".", 1)[-1].startswith("esquemas_")


@pytest.mark.parametrize(
    ("ruta", "cuerpo"),
    [
        ("/negocios/sol/reservas", b"esto no es json"),
        (f"/negocios/sol/reservas/{RESERVA}/mover", b'{"inicio": 5, "otro": 1}'),
    ],
)
async def test_declarar_el_cuerpo_no_adelanta_su_validacion_a_la_sesion(app, ruta, cuerpo):
    # Sin sesión, 401 aunque el cuerpo esté mal: el contrato lo declara pero la ruta lo valida después de la sesión.
    r = await http(app).post(ruta, content=cuerpo, headers={**_encabezados(), "Content-Type": "application/json"})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"


# --- Errores ------------------------------------------------------------------------------------------------------


def test_los_errores_declarados_tienen_la_forma_unica_con_extras_solo_donde_ocurren(contrato):
    esquemas = contrato["components"]["schemas"]
    for nombre in FORMAS_DE_ERROR:
        detalle = esquemas[nombre]["properties"]["detail"]
        assert esquemas[nombre]["required"] == ["detail"]
        detalle = esquemas[detalle["$ref"].rsplit("/", 1)[-1]]
        assert {"codigo", "mensaje"} <= set(detalle["required"])
    assert set(esquemas["DetalleErrorOut"]["properties"]) == {"codigo", "mensaje"}
    for metodo, ruta, op in _operaciones(contrato):
        usados = _modelos_de_respuesta(op, esquemas, errores=True) - {"DetalleErrorOut"}
        assert {n for n in usados if n.startswith("Error")} <= FORMAS_DE_ERROR, f"{metodo} {ruta}"


def test_toda_ruta_declara_sus_errores_comunes(contrato):
    for metodo, ruta, op in _operaciones(contrato):
        if ruta == "/health":
            continue
        declarados = {int(e) for e in op["responses"]}
        comunes = {404, 413, 414, 422, 500, 503}
        if metodo in {"post", "delete"}:
            comunes.add(403)
        assert comunes <= declarados, f"{metodo} {ruta}: faltan {sorted(comunes - declarados)}"


def test_las_respuestas_con_cookie_y_espera_declaran_sus_encabezados(contrato):
    ops = {(m, r): op for m, r, op in _operaciones(contrato)}
    assert "Set-Cookie" in ops[("post", "/negocios/{slug}/sesion")]["responses"]["200"]["headers"]
    assert "Set-Cookie" in ops[("post", "/negocios/{slug}/sesion/cerrar")]["responses"]["200"]["headers"]
    assert "Set-Cookie" in ops[("delete", "/negocios/{slug}/mis-datos")]["responses"]["204"]["headers"]
    assert "Set-Cookie" in ops[("get", "/negocios/{slug}/sesion")]["responses"]["401"]["headers"]
    assert "Retry-After" in ops[("post", "/negocios/{slug}/codigos")]["responses"]["429"]["headers"]
    assert "Location" in ops[("get", "/negocios/{slug}")]["responses"]["301"]["headers"]


def test_el_servicio_responde_ademas_301_204_y_los_errores_de_cambio_con_su_forma(contrato):
    ops = {(m, r): op for m, r, op in _operaciones(contrato)}
    for clave in (("get", "/negocios/{slug}"), ("get", "/negocios/{slug}/huecos")):
        assert "301" in ops[clave]["responses"]
    assert "204" in ops[("delete", "/negocios/{slug}/mis-datos")]["responses"]
    for accion in ("cancelar", "mover"):
        asignado = ops[("post", f"/negocios/{{slug}}/reservas/{{reserva_id}}/{accion}")]["responses"]
        nombres = _referenciados(asignado["409"], contrato["components"]["schemas"])
        assert "ErrorFueraDePlazoOut" in nombres and "ErrorOut" in nombres


def _ruta_concreta(ruta: str, slug: str = "sol") -> str:
    return ruta.replace("{slug}", slug).replace("{reserva_id}", RESERVA)


def _estados_declarados(route: APIRoute, contrato: dict) -> dict[int, Any]:
    op = contrato["paths"][route.path][next(iter(m.lower() for m in route.methods if m != "HEAD"))]
    return {int(e): r for e, r in op["responses"].items()}


def _validar_forma(cuerpo: Any, estado: int, ruta: APIRoute) -> None:
    """El cuerpo es uno de los modelos que la ruta declara para ese estado."""
    declarado = ruta.responses[estado]["model"]
    TypeAdapter(declarado).validate_python(cuerpo)


def _provocaciones(route: APIRoute) -> list[dict]:
    """Pedidos que hacen fallar a la ruta de formas distintas. Cada uno trae método, URL, encabezados y cuerpo."""
    metodo = next(m for m in route.methods if m != "HEAD")
    escribe = metodo in {"POST", "DELETE"}
    ok = {"Content-Type": "application/json"}
    base: dict[str, Any] = {"method": metodo, "headers": {**_encabezados(), **ok}}
    pedidos = [
        {**base, "url": _ruta_concreta(route.path, "no-existe"), "content": b"{}"},  # negocio que no existe
        {**base, "url": _ruta_concreta(route.path), "content": b"{}"},  # sin sesión, o cuerpo vacío
        {**base, "url": _ruta_concreta(route.path, "x" * 300), "content": b"{}"},  # slug fuera de tope
        {**base, "url": _ruta_concreta(route.path) + "?" + "a" * (MAX_BYTES_URL + 1)},  # URL larga
        {**base, "url": _ruta_concreta(route.path), "content": b"no es json"},  # cuerpo ilegible
    ]
    if escribe:
        pedidos.append(
            {
                **base,
                "headers": {**base["headers"], "Origin": "https://otro.ejemplo"},
                "url": _ruta_concreta(route.path),
            }
        )
    if not route.path.startswith("/negocios/{slug}/reservas") or metodo == "GET":
        pedidos.append({**base, "url": _ruta_concreta(route.path), "params": {"servicio_id": "no", "desde": "x"}})
    if metodo in {"GET", "DELETE"}:
        pedidos.append(
            {**base, "headers": {**base["headers"], "Transfer-Encoding": "chunked"}, "url": _ruta_concreta(route.path)}
        )
    return pedidos


async def test_cada_error_que_da_cada_ruta_esta_declarado_y_tiene_la_forma_unica(app, contrato):
    visto = 0
    for route in _rutas(app):
        if route.path == "/health":
            continue
        declarados = _estados_declarados(route, contrato)
        for pedido in _provocaciones(route):
            r = await http(app).request(**pedido)
            if r.status_code < 400 and r.status_code != 301:
                continue
            visto += 1
            assert r.status_code in declarados, f"{route.path} {pedido['method']}: {r.status_code} sin declarar"
            cuerpo = r.json()
            assert set(cuerpo) == {"detail"}, f"{route.path}: {cuerpo}"
            assert {"codigo", "mensaje"} <= set(cuerpo["detail"])
            _validar_forma(cuerpo, r.status_code, route)
    assert visto > 40
    assert ORIGEN not in str(contrato)


async def test_la_redireccion_y_el_fuera_de_plazo_reales_cumplen_el_modelo_declarado(app):
    from datetime import timedelta

    from web_backend.respuestas_error import ErrorFueraDePlazoOut, ErrorRedirigidoOut
    from web_backend.tests.soporte import AHORA
    from web_backend.tests.test_cambios_unitario import _cancelar, _con_turno

    redirigido = await http(app).get("/negocios/sol-viejo", headers=_encabezados())
    assert redirigido.status_code == 301
    assert ErrorRedirigidoOut.model_validate(redirigido.json()).detail.slug_vigente == "sol"
    assert redirigido.headers["location"] == "/negocios/sol"

    app_cambios, _, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=23))
    fuera = await _cancelar(app_cambios, cookie, turno)
    assert fuera.status_code == 409
    assert ErrorFueraDePlazoOut.model_validate(fuera.json()).detail.horas_plazo == 24
