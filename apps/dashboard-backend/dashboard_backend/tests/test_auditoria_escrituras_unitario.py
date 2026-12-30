"""Cada ruta que escribe del panel tiene su caso de auditoría o una excepción con motivo (sin base: solo mira la app).

Los casos viven en `soporte_auditoria_escrituras` y se ejecutan en `test_auditoria_escrituras_integracion.py`.
"""

from dashboard_backend.tests.soporte import app_de_prueba
from dashboard_backend.tests.soporte_auditoria_escrituras import CASOS, EXCEPCIONES, rutas_que_escriben


def _sin_declarar(app) -> set[tuple[str, str]]:
    return rutas_que_escriben(app) - set(CASOS) - set(EXCEPCIONES)


def test_toda_ruta_que_escribe_tiene_caso_de_auditoria_o_excepcion_con_motivo():
    app, _, _ = app_de_prueba()
    assert _sin_declarar(app) == set(), "falta su caso en soporte_auditoria_escrituras (o una excepción con motivo)"
    assert (set(CASOS) | set(EXCEPCIONES)) - rutas_que_escriben(app) == set(), "declaradas que la app ya no tiene"
    assert set(CASOS) & set(EXCEPCIONES) == set()
    assert all(motivo.strip() for motivo in EXCEPCIONES.values())
    assert all(c.acciones and c.destinos for c in CASOS.values())


def test_una_ruta_nueva_sin_caso_se_detecta():
    app, _, _ = app_de_prueba()

    @app.post("/ruta-nueva-sin-caso")
    async def _nueva():
        return {}

    assert _sin_declarar(app) == {("POST", "/ruta-nueva-sin-caso")}
