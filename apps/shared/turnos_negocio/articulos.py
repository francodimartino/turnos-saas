"""Artículo del nombre de un servicio, para escribirlo en una frase con su género y número («una depilación»).

La base tiene el mismo `check` (`services.article`). Es solo texto para mostrar: nada une ni filtra por él.
"""

from typing import Literal

Articulo = Literal["un", "una", "unos", "unas"]
