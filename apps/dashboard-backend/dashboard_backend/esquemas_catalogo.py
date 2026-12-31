"""Cuerpos de entrada del catálogo, la disponibilidad y los settings del local.

Reglas comunes:
  - Nunca hay `tenant_id` en un cuerpo: los modelos ignoran campos desconocidos y el tenant sale de la sesión.
  - Acá solo se valida forma y tipo. Los límites de negocio que ya hace cumplir la base (duración > 0, precio >= 0,
    fin > inicio, día 0-6, rango no vacío, 1-168 horas de aprobación) los decide la base y `errores_db` los traduce a
    422: así hay una sola fuente de verdad y el `check` queda ejercitado.
  - En los PATCH solo cuentan los campos enviados; `null` explícito solo se acepta donde la columna admite NULL.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)
from turnos_dominio.settings_tenant import CLAVE_ANTICIPACION_MAXIMA, validar_settings
from turnos_dominio.valores_json import contiene_no_finito
from turnos_http.fechas import HoraLocal, Instante
from turnos_negocio import Articulo

Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Dinero = Annotated[Decimal, Field(max_digits=14, decimal_places=2, allow_inf_nan=False)]
# Una duración de más de un día no es un servicio; el piso (> 0) lo pone la base.
Minutos = Annotated[StrictInt, Field(le=1440)]
# Rango sano del smallint/integer de la base; los límites reales (0-6) los pone el `check`.
DiaDeSemana = Annotated[StrictInt, Field(ge=-100, le=100)]
Motivo = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]

MODOS_ELEGIBLES = ("auto", "approval")


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Parche(_Entrada):
    """PATCH: al menos un campo, y `null` solo en los campos de `NULEABLES`."""

    NULEABLES: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _revisar(self):
        enviados = self.model_fields_set
        if not enviados:
            raise ValueError("no se envió ningún campo para modificar")
        for campo in enviados:
            if getattr(self, campo) is None and campo not in self.NULEABLES:
                raise ValueError(f"{campo} no puede ser null")
        return self

    def cambios(self) -> dict[str, Any]:
        return {campo: getattr(self, campo) for campo in type(self).model_fields if campo in self.model_fields_set}


# --- servicios --------------------------------------------------------------------------------------------------


class ServicioIn(_Entrada):
    name: Nombre
    duration_minutes: Minutos
    price: Dinero
    deposit_amount: Dinero | None = None
    article: Articulo = "un"
    is_active: StrictBool = True


class ServicioParche(_Parche):
    NULEABLES: ClassVar[frozenset[str]] = frozenset({"deposit_amount"})

    name: Nombre | None = None
    duration_minutes: Minutos | None = None
    price: Dinero | None = None
    deposit_amount: Dinero | None = None
    article: Articulo | None = None
    is_active: StrictBool | None = None


# --- profesionales ----------------------------------------------------------------------------------------------


class ProfesionalIn(_Entrada):
    name: Nombre
    tenant_user_id: uuid.UUID | None = None
    is_active: StrictBool = True


class ProfesionalParche(_Parche):
    NULEABLES: ClassVar[frozenset[str]] = frozenset({"tenant_user_id"})

    name: Nombre | None = None
    tenant_user_id: uuid.UUID | None = None
    is_active: StrictBool | None = None


class ServicioDeProfesionalIn(_Entrada):
    """`deposit` existe en la base para no requerir una migración cuando se integre el cobro, pero en el piloto no
    se puede elegir (§7.1)."""

    confirmation_mode: Literal["auto", "approval", "deposit"]

    @field_validator("confirmation_mode")
    @classmethod
    def _sin_deposit(cls, v: str) -> str:
        if v not in MODOS_ELEGIBLES:
            raise ValueError("el modo 'deposit' todavía no está disponible: el cobro de señas no está integrado")
        return v


# --- disponibilidad ---------------------------------------------------------------------------------------------


class ReglaIn(_Entrada):
    professional_id: uuid.UUID
    day_of_week: DiaDeSemana
    start_time: HoraLocal
    end_time: HoraLocal


class ReglaParche(_Parche):
    day_of_week: DiaDeSemana | None = None
    start_time: HoraLocal | None = None
    end_time: HoraLocal | None = None


def _con_zona(v: datetime) -> datetime:
    if v.tzinfo is None or v.tzinfo.utcoffset(v) is None:
        raise ValueError("la fecha y hora necesita zona horaria (por ejemplo -03:00)")
    return v


class BloqueoIn(_Entrada):
    """Con `professional_id` null el bloqueo es de todo el local."""

    professional_id: uuid.UUID | None = None
    start_at: Instante
    end_at: Instante
    reason: Motivo | None = None

    @field_validator("start_at", "end_at")
    @classmethod
    def _zona(cls, v: datetime) -> datetime:
        return _con_zona(v)

    @model_validator(mode="after")
    def _orden(self):
        # Igual (rango vacío) lo rechaza el `check` de la base; invertido ni siquiera es un rango.
        if self.end_at < self.start_at:
            raise ValueError("el inicio del bloqueo debe ser anterior a su fin")
        return self


class BloqueoParche(_Parche):
    NULEABLES: ClassVar[frozenset[str]] = frozenset({"reason"})

    start_at: Instante | None = None
    end_at: Instante | None = None
    reason: Motivo | None = None

    @field_validator("start_at", "end_at")
    @classmethod
    def _zona(cls, v: datetime | None) -> datetime | None:
        return None if v is None else _con_zona(v)


# --- settings del local -----------------------------------------------------------------------------------------


class SettingsParche(_Entrada):
    """Mezcla de primer nivel sobre `tenants.settings`: cada clave enviada reemplaza a la existente y `null` la borra.

    El contenido es del propio tenant (datos del local para el bot, campos accesorios de end_customers). Las claves
    conocidas se validan por tipo y largo (`validar_valor_de_setting`); las desconocidas se aceptan dentro de los
    topes de claves y de tamaño. Ningún valor puede contener floats no finitos. El tope de tamaño del resultado de la
    mezcla lo aplica la ruta.
    """

    settings: dict[str, Any]

    @field_validator("settings")
    @classmethod
    def _revisar(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not v:
            raise ValueError("no se envió ninguna clave para modificar")
        # La anticipación máxima se valida en el dominio del local (`settings_local`), con su código estable y después
        # de comprobar que quien la cambia es owner; acá solo se exige que no sea un valor no finito.
        validar_settings({**v, CLAVE_ANTICIPACION_MAXIMA: None} if CLAVE_ANTICIPACION_MAXIMA in v else v)
        if CLAVE_ANTICIPACION_MAXIMA in v and contiene_no_finito(v[CLAVE_ANTICIPACION_MAXIMA]):
            raise ValueError(f"{CLAVE_ANTICIPACION_MAXIMA} no admite valores no finitos (Infinity, NaN)")
        return v


class AparienciaParche(_Parche):
    """Colores de la marca (`#RRGGBB`) y plazo de cancelación (horas); `null` borra la clave.

    Los valores se declaran sin tipo estricto a propósito: su validación (tipo, formato y rango) la hace
    `marca_local` con las reglas de `turnos_dominio.settings_tenant` y responde 422 `apariencia_invalida`, con un
    mensaje que nombra la clave y nunca el valor recibido.
    """

    NULEABLES: ClassVar[frozenset[str]] = frozenset({"color_principal", "color_secundario", "cancelacion_plazo_horas"})

    color_principal: Any = None
    color_secundario: Any = None
    cancelacion_plazo_horas: Any = None
