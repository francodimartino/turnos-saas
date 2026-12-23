"""Política de duración de una sesión de panel: inactividad y máximo absoluto.

Una sesión vence cuando pasó el tiempo de inactividad desde su último uso **o** el máximo absoluto desde que se creó,
aunque se use todos los días. La sesión lleva en una cookie (`<prefijo>_actividad`) cuándo empezó y cuándo se usó por
última vez; esta es la única definición de qué vale y de cómo se escribe y se lee esa marca. En el borde exacto la
sesión ya venció (igual que la sesión de la web de reservas: vale mientras `último uso + duración` esté por delante).
"""

import re
from dataclasses import dataclass
from typing import Literal

# Cuánto adelanto del reloj entre instancias se tolera en la marca de una cookie antes de tomarla por inválida.
TOLERANCIA_RELOJ_SEG = 60
# Una respuesta solo reescribe la marca de uso si la anterior tiene más de esto: evita una cookie nueva por request.
GRANULARIDAD_USO_SEG = 60

_FORMA_MARCA = re.compile(r"(\d{1,12})\.(\d{1,12})")

MotivoVencimiento = Literal["inactividad", "maximo"]


@dataclass(frozen=True)
class PoliticaSesion:
    inactividad_seg: int
    maximo_seg: int

    def __post_init__(self) -> None:
        if self.inactividad_seg <= 0 or self.maximo_seg <= 0:
            raise ValueError("las duraciones de la sesión deben ser positivas")
        if self.inactividad_seg > self.maximo_seg:
            raise ValueError("la inactividad no puede superar el máximo absoluto")

    def motivo_de_vencimiento(self, marca: "MarcaSesion", ahora: float) -> MotivoVencimiento | None:
        """Por qué venció la sesión en `ahora` (epoch en segundos), o `None` si sigue vigente."""
        if ahora - marca.inicio >= self.maximo_seg:
            return "maximo"
        if ahora - marca.ultimo_uso >= self.inactividad_seg:
            return "inactividad"
        return None

    def restante_seg(self, marca: "MarcaSesion", ahora: float) -> int:
        """Lo que falta para el máximo absoluto (nunca negativo)."""
        return max(0, int(self.maximo_seg - (ahora - marca.inicio)))


@dataclass(frozen=True)
class MarcaSesion:
    """Cuándo empezó la sesión y cuándo se usó por última vez (epoch en segundos enteros)."""

    inicio: int
    ultimo_uso: int

    def usada(self, ahora: float) -> "MarcaSesion":
        return MarcaSesion(self.inicio, max(self.ultimo_uso, int(ahora)))

    def serializar(self) -> str:
        return f"{self.inicio}.{self.ultimo_uso}"

    @classmethod
    def nueva(cls, ahora: float) -> "MarcaSesion":
        return cls(int(ahora), int(ahora))

    @classmethod
    def parsear(cls, valor: str | None, ahora: float) -> "MarcaSesion | None":
        """La marca de una cookie, o `None` si falta, está mal formada o es incoherente (en el futuro o al revés)."""
        if not valor:
            return None
        coincide = _FORMA_MARCA.fullmatch(valor)
        if coincide is None:
            return None
        inicio, ultimo = int(coincide.group(1)), int(coincide.group(2))
        if ultimo < inicio or ultimo > ahora + TOLERANCIA_RELOJ_SEG:
            return None
        return cls(inicio, ultimo)
