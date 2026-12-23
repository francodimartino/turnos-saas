"""Cobertura por categoría de la lista de slugs reservados: nombres que sirven para suplantar a un tercero."""

import pytest

from platform_admin import SlugReservado
from platform_admin.slugs_reservados import SLUGS_RESERVADOS, es_slug_reservado

from .test_cambio_slug_unitario import ConexionSlugs, _cambiar

CATEGORIAS = {
    "bancos": [
        "banco",
        "bancos",
        "banco-nacion",
        "banco-provincia",
        "banco-ciudad",
        "banco-galicia",
        "banco-santander",
        "banco-macro",
        "banco-patagonia",
        "banco-credicoop",
        "galicia",
        "santander",
        "bbva",
        "hsbc",
        "icbc",
        "supervielle",
        "brubank",
    ],
    "entidades_publicas": [
        "arca",
        "afip",
        "anses",
        "mi-argentina",
        "miargentina",
        "pami",
        "renaper",
        "gobierno",
        "argentina",
    ],
    "billeteras_virtuales": [
        "mercadopago",
        "mercado-pago",
        "mercadolibre",
        "uala",
        "naranjax",
        "naranja-x",
        "personal-pay",
        "modo",
        "cuenta-dni",
        "cuentadni",
        "lemon",
        "belo",
        "prex",
    ],
    "confianza_y_soporte": [
        "soporte",
        "seguridad",
        "verificacion",
        "verificar",
        "pagos",
        "pago",
        "login",
        "agendemos",
    ],
}


@pytest.mark.parametrize("categoria", sorted(CATEGORIAS))
def test_cada_categoria_esta_reservada_completa(categoria):
    faltan = [s for s in CATEGORIAS[categoria] if s not in SLUGS_RESERVADOS]
    assert faltan == []


@pytest.mark.parametrize("categoria", sorted(CATEGORIAS))
async def test_un_slug_de_cada_categoria_es_slug_reservado_sin_tocar_la_base(categoria):
    for slug in CATEGORIAS[categoria]:
        conn = ConexionSlugs()
        with pytest.raises(SlugReservado):
            await _cambiar(conn, slug)
        assert conn.comandos == []


def test_un_nombre_comun_que_no_suplanta_a_nadie_sigue_libre():
    assert not es_slug_reservado("barberia-del-centro")
    assert not es_slug_reservado("banco-de-sangre-del-barrio")
