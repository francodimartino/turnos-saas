"""`GET /negocios/{slug}/sesion` devuelve el email enmascarado, contra Postgres real con el rol `web_reservas`.

Lo que el doble en memoria no puede probar: que el rol de la web pueda leer el email de su ficha con la RLS del negocio,
el aislamiento entre dos negocios y que una ficha anonimizada o con el email cambiado ya no tenga sesión.
"""

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend.tests import test_integracion_acceso as _acceso  # noqa: E402
from web_backend.tests.soporte import ORIGEN, http  # noqa: E402
from web_backend.tests.test_integracion_acceso import (  # noqa: E402
    EMAIL_NORMALIZADO,
    _abrir_sesion,
    _cookie,
)

escenario = _acceso.escenario
servicio = _acceso.servicio


async def test_la_sesion_trae_el_email_enmascarado_y_nunca_el_completo(servicio, escenario):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    r = await http(servicio).get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token, escenario["a"]))
    assert r.status_code == 200
    assert r.json()["email_enmascarado"] == "a***@ejemplo.test"
    assert set(r.json()) == {"autenticada", "expira_en_seg", "email_enmascarado"}
    assert EMAIL_NORMALIZADO not in r.text


async def test_cada_negocio_y_cada_persona_ven_solo_el_enmascarado_de_su_ficha(servicio, escenario):
    a, b = escenario["a"], escenario["b"]
    token_a = await _abrir_sesion(servicio, escenario["slug_a"], a)
    token_b = await _abrir_sesion(servicio, escenario["slug_b"], b, email="bruno@otro.test")
    otra = await _abrir_sesion(servicio, escenario["slug_a"], a, email="carla@tercero.test")
    cliente = http(servicio)
    en_a = await cliente.get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(token_a, a))
    en_b = await cliente.get(f"/negocios/{escenario['slug_b']}/sesion", headers=_cookie(token_b, b))
    en_a_otra = await cliente.get(f"/negocios/{escenario['slug_a']}/sesion", headers=_cookie(otra, a))
    assert en_a.json()["email_enmascarado"] == "a***@ejemplo.test"
    assert en_b.json()["email_enmascarado"] == "b***@otro.test"
    assert en_a_otra.json()["email_enmascarado"] == "c***@tercero.test"
    # El token de un negocio no sirve en el otro: 401 y ningún dato.
    cruzada = await cliente.get(f"/negocios/{escenario['slug_b']}/sesion", headers=_cookie(token_a, b))
    assert cruzada.status_code == 401 and "email" not in cruzada.text


async def test_si_el_email_de_la_ficha_cambia_la_sesion_ya_esta_cerrada(servicio, escenario, db_superuser):
    token = await _abrir_sesion(servicio, escenario["slug_a"], escenario["a"])
    ruta = f"/negocios/{escenario['slug_a']}/sesion"
    cliente = http(servicio)
    assert (await cliente.get(ruta, headers=_cookie(token, escenario["a"]))).status_code == 200
    await db_superuser.execute(
        "update public.end_customers set email = 'nuevo@ejemplo.test' where tenant_id = $1", escenario["a"]
    )
    r = await cliente.get(ruta, headers=_cookie(token, escenario["a"]))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert "email" not in r.text.replace("sesion_invalida", "")


async def test_si_la_ficha_fue_anonimizada_la_sesion_ya_esta_cerrada(servicio, escenario):
    a = escenario["a"]
    token = await _abrir_sesion(servicio, escenario["slug_a"], a)
    otra = await _abrir_sesion(servicio, escenario["slug_a"], a, email="otra@ejemplo.test")
    cliente = http(servicio)
    ruta = f"/negocios/{escenario['slug_a']}/sesion"
    borrado = await cliente.delete(
        f"/negocios/{escenario['slug_a']}/mis-datos", headers={**_cookie(token, a), "Origin": ORIGEN}
    )
    assert borrado.status_code == 204
    r = await cliente.get(ruta, headers=_cookie(token, a))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert "@" not in r.text
    # Otra persona del mismo negocio sigue con su sesión y su propio enmascarado.
    sigue = await cliente.get(ruta, headers=_cookie(otra, a))
    assert sigue.status_code == 200 and sigue.json()["email_enmascarado"] == "o***@ejemplo.test"
