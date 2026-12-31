"""Las fechas y horas que aceptan las rutas del panel y de la administración: entre los años 2000 y 2100.

Fuera de ese rango, pasar un instante a otra zona (lo hacen el controlador de la base y las respuestas) o sumarle una
duración se sale de lo que `datetime` puede guardar, y el pedido termina en 500. Acá se rechaza al validar la entrada:
cada ruta responde con su 422 de siempre.

No decide si el instante necesita zona horaria: eso lo sigue diciendo cada ruta. No sirve para fechas que pueden ser
legítimamente viejas (una de nacimiento, por ejemplo).
"""

from datetime import date, datetime, time
from typing import Annotated, TypeVar

from pydantic import AfterValidator, AwareDatetime

PRIMER_DIA = date(2000, 1, 1)
ULTIMO_DIA = date(2100, 12, 31)


def en_rango(valor: date) -> bool:
    """Si el año de `valor` (una fecha o un instante) está entre los admitidos."""
    return PRIMER_DIA.year <= valor.year <= ULTIMO_DIA.year


_Fecha = TypeVar("_Fecha", bound=date)


def _exigir_en_rango(valor: _Fecha) -> _Fecha:
    if not en_rango(valor):
        raise ValueError(f"el año tiene que estar entre {PRIMER_DIA.year} y {ULTIMO_DIA.year}")
    return valor


def _exigir_sin_zona(valor: time) -> time:
    if valor.tzinfo is not None:
        raise ValueError("la hora es la del local: va sin zona horaria")
    return valor


Instante = Annotated[datetime, AfterValidator(_exigir_en_rango)]
InstanteConZona = Annotated[AwareDatetime, AfterValidator(_exigir_en_rango)]
Dia = Annotated[date, AfterValidator(_exigir_en_rango)]
HoraLocal = Annotated[time, AfterValidator(_exigir_sin_zona)]
