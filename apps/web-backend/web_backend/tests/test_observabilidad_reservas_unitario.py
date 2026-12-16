"""Reservas: nada de lo que identifica a la persona sale a los logs, a Sentry ni a las respuestas de error."""

import json
from pathlib import Path

import sentry_sdk

from web_backend import reservas
from web_backend.tests.soporte import TENANT_A, http
from web_backend.tests.test_observabilidad_unitario import (  # noqa: F401 - los fixtures los usa pytest por nombre
    CODIGO,
    EMAIL,
    ENCABEZADOS_CON_IP,
    IP,
    IP_CORTA,
    IP_V6,
    NOMBRE,
    ORIGEN_WEB,
    TELEFONO,
    TOKEN,
    _iniciar_sentry,
    _lineas,
    _sin_secretos,
    _sin_telefono,
    eventos_de_sentry,
    logs,
)
from web_backend.tests.test_reservas_unitario import _cuerpo, _entrar, _escenario, _reservar

PAQUETE = Path(reservas.__file__).resolve().parent
NOMBRE_COMPLETO = "Ana Perez Gomez"
TELEFONO_E164 = "+5491155550123"


def _sin_datos_de_la_persona(texto: str) -> None:
    _sin_secretos(texto)
    for valor in (NOMBRE_COMPLETO, "Perez", "Gomez", TELEFONO_E164, IP, IP_CORTA, IP_V6, EMAIL):
        assert valor not in texto, f"salió {valor!r}"
    _sin_telefono(texto)


async def test_reservar_y_ver_los_turnos_no_dejan_datos_de_la_persona_en_los_logs(logs):  # noqa: F811
    app, _ = _escenario()
    cookie = await _entrar(app, ip=IP)
    encabezados = {
        "Origin": ORIGEN_WEB,
        "CF-Connecting-IP": IP,
        "X-Forwarded-For": IP_CORTA,
        "User-Agent": NOMBRE,
        **cookie,
    }
    r = await http(app).post(
        "/negocios/sol/reservas", json=_cuerpo(nombre=NOMBRE_COMPLETO, telefono=TELEFONO), headers=encabezados
    )
    assert r.status_code == 201
    assert (await http(app).get("/negocios/sol/mis-turnos", headers=encabezados)).status_code == 200
    salida = logs.getvalue()
    assert '"message": "peticion"' in salida
    _sin_datos_de_la_persona(salida)
    peticiones = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert {x["ruta"] for x in peticiones} >= {"/negocios/sol/reservas", "/negocios/sol/mis-turnos"}
    assert all(x["tenant_id"] == str(TENANT_A) for x in peticiones)


async def test_los_rechazos_de_la_reserva_tampoco_filtran_nada_a_los_logs(logs):  # noqa: F811
    app, _ = _escenario(limite_reservas_por_ip=1)
    cookie = await _entrar(app)
    cuerpo = {"nombre": NOMBRE_COMPLETO, "telefono": TELEFONO}
    sin_aceptar = await _reservar(app, cookie, acepta_politica=False, **cuerpo)
    telefono_malo = await _reservar(app, cookie, **{**cuerpo, "telefono": "tel Gomez 5555"})
    sin_sesion = await _reservar(app, {}, **cuerpo)
    ok = await _reservar(app, cookie, **cuerpo)
    ocupado = await _reservar(app, cookie, **cuerpo)
    tope = await _reservar(app, cookie, inicio="2026-11-09T11:00:00-03:00", **cuerpo)
    assert [r.status_code for r in (sin_aceptar, telefono_malo, sin_sesion, ok, ocupado, tope)] == [
        422,
        422,
        401,
        201,
        429,
        429,
    ]
    for r in (sin_aceptar, telefono_malo, sin_sesion, tope):
        _sin_datos_de_la_persona(r.text)
    _sin_datos_de_la_persona(logs.getvalue())


async def test_una_excepcion_al_reservar_no_deja_datos_de_la_persona_en_sentry_ni_en_los_logs(
    eventos_de_sentry,  # noqa: F811
    logs,  # noqa: F811
    monkeypatch,
):
    _iniciar_sentry()
    app, _ = _escenario()
    cookie = await _entrar(app)

    async def _falla(*_args, **_kwargs):
        raise RuntimeError(f"fallo con {EMAIL} desde {IP} token={TOKEN} codigo={CODIGO} tel={TELEFONO_E164}")

    monkeypatch.setattr(reservas, "reservar", _falla)
    r = await http(app).post(
        "/negocios/sol/reservas",
        json=_cuerpo(nombre="Ana", telefono=TELEFONO),
        headers={"Origin": ORIGEN_WEB, **ENCABEZADOS_CON_IP, **cookie},
    )
    assert r.status_code == 500
    sentry_sdk.flush(timeout=2)
    assert eventos_de_sentry, "la excepción no llegó a Sentry"
    texto = json.dumps(eventos_de_sentry, default=str)
    for salida in (texto, logs.getvalue(), r.text):
        _sin_secretos(salida)
        for valor in (IP_CORTA, IP_V6, TELEFONO_E164):
            assert valor not in salida
        _sin_telefono(salida)
    assert EMAIL.lower() not in texto and "ana.perez" not in texto


def test_el_codigo_de_las_reservas_no_loguea_nada():
    for nombre in ("reservas.py", "rutas_reservas.py", "consultas_reservas.py", "esquemas_reservas.py"):
        fuente = (PAQUETE / nombre).read_text(encoding="utf-8")
        assert "logging" not in fuente and "print(" not in fuente, nombre


async def test_cancelar_mover_y_pedir_horarios_no_dejan_datos_de_la_persona_en_los_logs(logs):  # noqa: F811
    from web_backend.tests.test_cambios_unitario import LUNES_12, _con_turno, _iso

    app, pool, cookie, turno = await _con_turno()
    encabezados = {
        "Origin": ORIGEN_WEB,
        "CF-Connecting-IP": IP,
        "X-Forwarded-For": IP_CORTA,
        "User-Agent": NOMBRE,
        **cookie,
    }
    cliente = http(app)
    base = f"/negocios/sol/reservas/{turno}"
    r = await cliente.get(f"{base}/huecos", params={"desde": "2026-11-09", "hasta": "2026-11-09"}, headers=encabezados)
    assert r.status_code == 200
    r = await cliente.post(f"{base}/mover", json={"inicio": _iso(LUNES_12)}, headers=encabezados)
    assert r.status_code == 200
    assert (await cliente.post(f"{base}/cancelar", headers=encabezados)).status_code == 200
    salida = logs.getvalue()
    assert '"message": "peticion"' in salida
    _sin_datos_de_la_persona(salida)
    peticiones = [x for x in _lineas(logs) if x["message"] == "peticion"]
    assert {x["ruta"].rsplit("/", 1)[-1] for x in peticiones} >= {"huecos", "mover", "cancelar"}
    assert all(x["tenant_id"] == str(TENANT_A) for x in peticiones)
