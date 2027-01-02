"""El asunto de los emails con código empieza por el código (se lee desde la notificación) y nada de eso queda escrito:
ni en los logs, ni en Sentry, ni en `audit_log`, tampoco cuando el envío falla."""

import json

import pytest
import sentry_sdk
from turnos_email import ErrorEmail

from web_backend import acceso, externos
from web_backend.tests import test_observabilidad_unitario as _observabilidad
from web_backend.tests.soporte import ORIGEN, app_de_prueba, http
from web_backend.tests.soporte_acceso import EmailFalso
from web_backend.tests.test_acceso_unitario import _con_cookie, _pedir, _sesion_abierta

# Sentry y los logs, armados como en las pruebas de observabilidad.
eventos_de_sentry = _observabilidad.eventos_de_sentry
logs = _observabilidad.logs
_iniciar_sentry = _observabilidad._iniciar_sentry

# Con letras fuera del hexadecimal: solo con dígitos puede aparecer por azar en un UUID, un id de Sentry o una hora.
CODIGO = "ZQ482913"
NUEVO = "nueva.casilla@ejemplo.test"


async def _asunto(negocio: str, *, de_cambio: bool = False) -> str:
    correo = EmailFalso([])
    await externos.enviar_codigo(correo, "quien@ejemplo.test", negocio, CODIGO, de_cambio=de_cambio)
    return correo.enviados[-1]["asunto"]


@pytest.mark.parametrize("de_cambio", [False, True], ids=["ingreso", "cambio_de_email"])
async def test_el_asunto_empieza_por_el_codigo_y_nombra_al_negocio(de_cambio):
    assert await _asunto("Estética Sol", de_cambio=de_cambio) == f"{CODIGO} es tu código · Estética Sol"


@pytest.mark.parametrize("de_cambio", [False, True], ids=["ingreso", "cambio_de_email"])
@pytest.mark.parametrize("separador", ["\r\n", "\n", "\r", " ", "\x0b", "\x00"])
async def test_un_nombre_con_saltos_de_linea_no_inyecta_encabezados(separador, de_cambio):
    asunto = await _asunto(f"Sol{separador}Bcc: otro@x.test", de_cambio=de_cambio)
    assert asunto == f"{CODIGO} es tu código · Sol Bcc: otro@x.test"


async def test_un_nombre_enorme_se_acorta_y_uno_vacio_deja_solo_el_codigo():
    assert len(await _asunto("N" * 500)) < 100
    assert await _asunto("  ​ ") == f"{CODIGO} es tu código"


async def _pedir_de_ingreso(app):
    return await _pedir(http(app))


async def _pedir_de_cambio(app):
    token = await _sesion_abierta(app, email="ana@ejemplo.test")
    return await http(app).post(
        "/negocios/sol/mis-datos/email/codigos",
        json={"email": NUEVO, "turnstile_token": "captcha"},
        headers=_con_cookie(token, Origin=ORIGEN),
    )


@pytest.mark.parametrize("pedir", [_pedir_de_ingreso, _pedir_de_cambio], ids=["ingreso", "cambio_de_email"])
@pytest.mark.parametrize("fallo", [None, "proveedor", "inesperado"])
async def test_ni_el_asunto_ni_el_codigo_quedan_en_logs_sentry_ni_audit_log(
    eventos_de_sentry, logs, monkeypatch, pedir, fallo
):
    _iniciar_sentry()
    app, pool = app_de_prueba()
    correo = app.state.cliente_email
    asuntos: list[str] = []
    enviar = correo.enviar

    async def enviar_y_anotar(destino, asunto, texto, html=None, **opciones):
        asuntos.append(asunto)
        if fallo and asunto.startswith(CODIGO) and destino != "ana@ejemplo.test":
            if fallo == "proveedor":
                raise ErrorEmail(estado_http=503)
            raise RuntimeError(f"falló el envío de «{asunto}»: {texto}")
        await enviar(destino, asunto, texto, html, **opciones)

    correo.enviar = enviar_y_anotar
    # La sesión previa (para el cambio) usa otro código: el que se vigila es el del pedido que se prueba.
    codigos = iter(["111111", CODIGO] if pedir is _pedir_de_cambio else [CODIGO])
    monkeypatch.setattr(acceso, "generar_codigo", lambda: next(codigos))
    r = await pedir(app)
    assert r.status_code == (202 if fallo is None else 503)
    assert asuntos[-1].startswith(f"{CODIGO} es tu código")
    sentry_sdk.flush(timeout=2)
    if fallo == "inesperado":
        assert eventos_de_sentry, "el fallo inesperado no llegó a Sentry"
    auditado = [(a["accion"], a["metadata"]) for a in pool.conn.acceso.auditoria]
    for salida in (
        json.dumps(eventos_de_sentry, default=str, ensure_ascii=False),
        logs.getvalue(),
        str(auditado),
        r.text,
    ):
        assert CODIGO not in salida and "es tu código" not in salida
