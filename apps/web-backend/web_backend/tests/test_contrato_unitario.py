"""El contrato OpenAPI del web-backend describe lo que el servicio hace de verdad.

Recorre todas las rutas de la app: cada una declara su modelo de respuesta (sin datos internos), los cuerpos que se
leen a mano igual aparecen en el contrato, y toda respuesta de error que el servicio da es una de las declaradas, con
la forma única `{"detail": {"codigo", "mensaje"}}`. El archivo versionado lo compara `tests/test_contrato_openapi.py`.
"""

import uuid
from typing import Any

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from web_backend import (
    esquemas_acceso,
    esquemas_enlace,
    esquemas_espera,
    esquemas_reportes,
    esquemas_reservas,
    rutas_acceso,
    rutas_cambios,
    rutas_datos,
    rutas_enlace,
    rutas_espera,
    rutas_negocio,
    rutas_reportes,
    rutas_reservas,
)
from web_backend.tests.soporte import app_de_prueba, http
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
    ("post", "/negocios/{slug}/lista-espera"): esquemas_espera.PedidoEsperaIn,
    ("post", "/negocios/{slug}/aviso-hueco/confirmar"): esquemas_espera.TomarHuecoIn,
    ("patch", "/negocios/{slug}/mis-datos"): esquemas_acceso.EditarDatosIn,
    ("post", "/negocios/{slug}/mis-datos/email/codigos"): esquemas_acceso.PedirCambioEmailIn,
    ("post", "/negocios/{slug}/mis-datos/email"): esquemas_acceso.ConfirmarCambioEmailIn,
}
CUERPOS_DECLARADOS: dict[tuple[str, str], type[BaseModel]] = {
    ("post", "/negocios/{slug}/codigos"): esquemas_acceso.PedirCodigoIn,
    ("post", "/negocios/{slug}/sesion"): esquemas_acceso.IniciarSesionIn,
    ("post", "/negocios/{slug}/sesion/reautenticar"): esquemas_acceso.ReautenticarIn,
    ("post", "/negocios/{slug}/reportes"): esquemas_reportes.DenunciaIn,
    ("post", "/negocios/{slug}/aviso-hueco"): esquemas_espera.AvisoHuecoIn,
    ("post", "/negocios/{slug}/enlace-turno"): esquemas_enlace.EnlaceTurnoIn,
    ("post", "/negocios/{slug}/enlace-turno/confirmar"): esquemas_enlace.EnlaceTurnoIn,
    ("post", "/negocios/{slug}/enlace-turno/cancelar"): esquemas_enlace.EnlaceTurnoIn,
    ("post", "/negocios/{slug}/enlace-turno/horarios"): esquemas_enlace.HorariosDelEnlaceIn,
    ("post", "/negocios/{slug}/enlace-turno/mover"): esquemas_enlace.MoverDelEnlaceIn,
}
# Rutas que responden igual exista o no el negocio: nunca dan 404 por el slug.
RUTAS_SIN_404 = {"/negocios/{slug}/reportes"}
FORMAS_DE_ERROR = {
    "ErrorOut",
    "ErrorParametrosOut",
    "ErrorFueraDePlazoOut",
    "ErrorRedirigidoOut",
    "ErrorHorarioOcupadoOut",
    "ErrorFueraDePlazoEnlaceOut",
}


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
        rutas_enlace.router,
        rutas_espera.router,
        rutas_negocio.router,
        rutas_reportes.router,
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
    assert len(recorridas) == 29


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


def test_el_horario_ocupado_declara_sus_alternativas_solo_al_reservar_y_al_mover(contrato):
    esquemas = contrato["components"]["schemas"]
    con_alternativas = {
        (metodo, ruta)
        for metodo, ruta, op in _operaciones(contrato)
        if "ErrorHorarioOcupadoOut" in _modelos_de_respuesta(op, esquemas, errores=True)
    }
    assert con_alternativas == {
        ("post", "/negocios/{slug}/reservas"),
        ("post", "/negocios/{slug}/reservas/{reserva_id}/mover"),
        ("post", "/negocios/{slug}/aviso-hueco/confirmar"),
        ("post", "/negocios/{slug}/enlace-turno/mover"),
    }


def test_toda_ruta_declara_sus_errores_comunes(contrato):
    for metodo, ruta, op in _operaciones(contrato):
        if ruta == "/health":
            continue
        declarados = {int(e) for e in op["responses"]}
        comunes = {404, 413, 414, 422, 500, 503}
        if ruta in RUTAS_SIN_404:
            comunes.discard(404)
        if metodo in {"post", "patch", "delete"}:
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


def test_reservar_declara_la_cabecera_de_idempotencia_y_sus_respuestas(contrato):
    ops = {(m, r): op for m, r, op in _operaciones(contrato)}
    op = ops[("post", "/negocios/{slug}/reservas")]
    cabecera = [p for p in op["parameters"] if p["in"] == "header" and p["name"] == "Idempotency-Key"]
    assert len(cabecera) == 1 and cabecera[0]["required"] is False
    assert cabecera[0]["schema"]["format"] == "uuid"
    assert "Idempotent-Replayed" in op["responses"]["201"]["headers"]
    assert {"409", "422"} <= set(op["responses"])
    # Los demás endpoints no la declaran: solo la reserva es idempotente.
    otros = [o for (m, r), o in ops.items() if (m, r) != ("post", "/negocios/{slug}/reservas")]
    assert not any(p["name"] == "Idempotency-Key" for o in otros for p in o.get("parameters", []))


def _ruta_concreta(ruta: str, slug: str = "sol") -> str:
    return ruta.replace("{slug}", slug).replace("{reserva_id}", RESERVA)


async def test_la_redireccion_y_el_fuera_de_plazo_reales_cumplen_el_modelo_declarado(app):
    from datetime import timedelta

    from web_backend.respuestas_error import ErrorFueraDePlazoOut, ErrorRedirigidoOut
    from web_backend.tests.soporte import AHORA
    from web_backend.tests.test_cambios_unitario import _cancelar, _con_turno

    redirigido = await http(app).get("/negocios/sol-viejo", headers=_encabezados())
    assert redirigido.status_code == 301
    assert ErrorRedirigidoOut.model_validate(redirigido.json()).detail.slug_vigente == "sol"
    assert redirigido.headers["location"] == "/negocios/sol"

    app_cambios, _, cookie, turno = await _con_turno(inicio=AHORA + timedelta(hours=1))
    fuera = await _cancelar(app_cambios, cookie, turno)
    assert fuera.status_code == 409
    assert ErrorFueraDePlazoOut.model_validate(fuera.json()).detail.horas_plazo == 2
