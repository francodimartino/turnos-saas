"""Texto público: se rechaza HTML y todo lo que parece un link; el texto normal de una dirección pasa."""

import pytest

from turnos_dominio import texto_publico
from turnos_dominio.settings_tenant import validar_ajustes_del_alta, validar_valor_de_setting
from turnos_dominio.texto_publico import ErrorTextoPublico, contiene_enlace, validar_texto_publico

LIMPIOS = [
    "",
    "   ",
    "Av. Corrientes 1234, piso 2, local 5",
    "Calle 1 esq. Calle 2",
    "Local 3: de lunes a viernes",
    "Piso:2 depto B",
    "Av. San Martín s/n. Local 4",
    "Entre 9 y 18 > a pedido",
    "Rivadavia 100 - Ramos Mejía (Bs. As.)",
    "Tel 4444-5555",
    "Barrio Norte, 1.5 km del centro",
    "x" * 500,
    "a." * 250,
]

CON_ENLACE = [
    "<b>Calle 1</b>",
    "</a>",
    "<!-- x -->",
    "<?php",
    "< script>",
    "&lt;b&gt;",
    "&#60;script",
    "&#x3c;",
    "http://ejemplo.com",
    "HTTPS://EJEMPLO.COM",
    "HtTp://x",
    "https:ejemplo",
    "www.ejemplo.com",
    "WWW.EJEMPLO.COM",
    "www . ejemplo",
    "ejemplo.com",
    "EJEMPLO.COM",
    "ejemplo.com.ar/ruta",
    "visitanos en bit.ly/abc",
    "mi-negocio.shop",
    "mailto:alguien@ejemplo.com",
    "MAILTO:x",
    "alguien@ejemplo.com",
    "javascript:alert(1)",
    "JaVaScRiPt:alert(1)",
    "data:text/html;base64,AAAA",
    "file:///etc/passwd",
    "ftp://ejemplo",
    "foo://bar",
    "192.168.0.1",
    "calle 1 http://x.com",
    # ancho completo
    "ｈｔｔｐ：／／ｅｊｅｍｐｌｏ．ｃｏｍ",
    "ｗｗｗ．ｅｊｅｍｐｌｏ．ｃｏｍ",
    "ｅｊｅｍｐｌｏ．ｃｏｍ",
    "＜ｓｃｒｉｐｔ＞",
    # puntos de otros alfabetos, invisibles y confundibles
    "ejemplo。com",
    "ejemplo｡com",
    "ejem\u200bplo.com",
    "ht\u00adtp://x",
    "w\u2060ww.ejemplo.com",
    "аpp.com",
    "ejemplo.cοm",
    "ejemplo.соm",
    "hⅼtps://x",
]


@pytest.mark.parametrize("texto", LIMPIOS)
def test_un_texto_normal_no_es_un_enlace(texto):
    assert contiene_enlace(texto) is False
    validar_texto_publico("local_direccion", texto)


@pytest.mark.parametrize("texto", CON_ENLACE)
def test_html_links_y_variantes_se_rechazan(texto):
    assert contiene_enlace(texto) is True
    with pytest.raises(ErrorTextoPublico) as e:
        validar_texto_publico("local_direccion", texto)
    assert "local_direccion" in str(e.value)
    assert texto not in str(e.value)


@pytest.mark.parametrize("valor", [None, 5, ["http://x"], {"a": "http://x"}, True])
def test_lo_que_no_es_texto_no_es_de_esta_regla(valor):
    validar_texto_publico("local_direccion", valor)


def test_validar_valor_de_setting_no_cambia_para_lo_ya_guardado():
    # Lo guardado antes de la regla se sigue leyendo (la web lo muestra como texto): la regla rige al guardar.
    validar_valor_de_setting("local_direccion", "http://ejemplo.com")


def test_el_alta_rechaza_una_direccion_con_link_y_acepta_una_normal():
    with pytest.raises(ValueError, match="local_direccion"):
        validar_ajustes_del_alta({"local_direccion": "www.ejemplo.com"})
    validar_ajustes_del_alta({"local_direccion": "Calle 1", "local_contacto": "http://x.com"})


def test_la_lista_blanca_esta_vacia_por_ahora():
    assert texto_publico.DOMINIOS_PERMITIDOS == ()


def test_con_la_lista_blanca_solo_pasan_sus_dominios_y_subdominios(monkeypatch):
    monkeypatch.setattr(texto_publico, "DOMINIOS_PERMITIDOS", ("Ejemplo.com",))
    assert contiene_enlace("ejemplo.com") is False
    assert contiene_enlace("https://www.ejemplo.com/ruta") is False
    assert contiene_enlace("EJEMPLO.COM") is False
    assert contiene_enlace("ejemplo.com.evil.com") is True
    assert contiene_enlace("otro.com") is True
    assert contiene_enlace("ejemplo.com y otro.com") is True
    assert contiene_enlace("notejemplo.com") is True
    assert contiene_enlace("http://ejemplo.com@evil.com") is True


def test_con_la_lista_blanca_html_y_esquemas_peligrosos_siguen_prohibidos(monkeypatch):
    monkeypatch.setattr(texto_publico, "DOMINIOS_PERMITIDOS", ("ejemplo.com",))
    for texto in ("<a href=x>ejemplo.com</a>", "mailto:a@ejemplo.com", "javascript:ejemplo.com", "&lt;ejemplo.com"):
        assert contiene_enlace(texto) is True


def test_la_validacion_no_se_cuelga_con_entradas_patologicas():
    for texto in ("a" * 100_000, "-" * 100_000, ("a." * 50_000), "<" * 100_000, "&" * 100_000, "a@" * 50_000):
        assert contiene_enlace(texto) is True


def test_en_el_borde_del_largo_evaluado():
    assert contiene_enlace("a" * texto_publico.MAX_LARGO_EVALUADO) is False
    assert contiene_enlace("a" * (texto_publico.MAX_LARGO_EVALUADO + 1)) is True
