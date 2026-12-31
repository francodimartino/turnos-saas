"""Lo compartido entre flujos del bot: una sola lista de palabras de cancelar, normalizar y la acción de Calendar."""

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from platform_calendar import ErrorApiCalendar
from turnos_dominio import limites
from turnos_negocio import ZONA_HORARIA

from turnos_bot import compartido
from turnos_bot.compartido import PALABRAS_CANCELAR, a_uuid, normalizar, pide_cancelar_o_reprogramar
from turnos_bot.despachador import Recursos

RAIZ = Path(__file__).resolve().parents[1]


def test_la_lista_de_palabras_es_la_union_de_las_que_tenian_los_flujos():
    assert {
        "cancelar",
        "cancelo",
        "cancelacion",
        "reprogramar",
        "reprogramo",
        "posponer",
        "anular",
        "anulo",
    } == PALABRAS_CANCELAR


@pytest.mark.parametrize("palabra", sorted(PALABRAS_CANCELAR))
def test_cada_palabra_se_reconoce_sola_con_barra_con_acentos_y_en_una_frase(palabra):
    assert pide_cancelar_o_reprogramar(palabra)
    assert pide_cancelar_o_reprogramar(f"/{palabra}")
    assert pide_cancelar_o_reprogramar(f"  Quiero {palabra.upper()} mi turno ")


def test_la_cancelacion_con_tilde_tambien_se_reconoce():
    assert pide_cancelar_o_reprogramar("Cancelación")


@pytest.mark.parametrize("texto", ["hola", "mis turnos", "cancelado", "", None, "servicios"])
def test_otros_textos_no_piden_cancelar(texto):
    assert pide_cancelar_o_reprogramar(texto) is False


def test_normalizar_saca_acentos_pasa_a_minusculas_y_colapsa_espacios():
    assert normalizar("  ¿Qué  TAL, Ñandú? ") == "¿que tal, nandu?"
    assert normalizar(None) == "" and normalizar("") == ""


def test_a_uuid():
    valor = uuid.uuid4()
    assert a_uuid(str(valor)) == valor and a_uuid("no-es-uuid") is None and a_uuid("") is None


def test_ningun_flujo_tiene_su_propia_copia_de_lo_compartido():
    copias = []
    for archivo in RAIZ.rglob("*.py"):
        if "tests" in archivo.relative_to(RAIZ).parts or archivo.name == "compartido.py":
            continue
        texto = archivo.read_text(encoding="utf-8")
        if re.search(
            r"^_?PALABRAS_CANCELAR\s*=|^def _?normalizar\(|^def _uuid\(|^(HORIZONTE_DIAS|HORARIOS_POR_PAGINA) =",
            texto,
            re.M,
        ):
            copias.append(archivo.name)
    assert copias == []


# --- acción de Calendar -------------------------------------------------------------------------------------


def recursos(cliente) -> Recursos:
    return Recursos(pool=object(), cliente_http=cliente)


async def test_la_accion_usa_el_cliente_http_del_webhook_y_no_lo_cierra():
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    vistos = []

    async def sincronizar(rec, http):
        vistos.append(http)

    await compartido.accion_de_calendario(sincronizar, logging.getLogger("prueba"))(recursos(cliente))
    assert vistos == [cliente] and not cliente.is_closed
    await cliente.aclose()


async def test_sin_cliente_http_abre_uno_propio_y_lo_cierra_aunque_falle():
    vistos = []

    async def sincronizar(rec, http):
        vistos.append(http)
        raise ErrorApiCalendar(503)

    await compartido.accion_de_calendario(sincronizar, logging.getLogger("prueba"))(recursos(None))
    assert len(vistos) == 1 and vistos[0].is_closed


async def test_un_error_de_calendar_se_loguea_sin_propagarse_ni_datos(caplog):
    async def sincronizar(rec, http):
        raise ErrorApiCalendar(503)

    with caplog.at_level(logging.WARNING, logger="prueba"):
        await compartido.accion_de_calendario(sincronizar, logging.getLogger("prueba"))(recursos(None))
    assert "calendar_sync_fallido" in caplog.text


# --- anticipación máxima ------------------------------------------------------------------------------------


def test_el_horizonte_es_el_menor_entre_el_del_bot_y_el_limite():
    assert compartido.horizonte_dias(1) == 1
    assert compartido.horizonte_dias(compartido.HORIZONTE_DIAS) == compartido.HORIZONTE_DIAS
    assert compartido.horizonte_dias(365) == compartido.HORIZONTE_DIAS


def test_el_ultimo_dia_reservable_se_acepta_entero_y_el_primer_instante_del_siguiente_no():
    ahora = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)  # noqa: UP017  (09:00 del 05/10 en Buenos Aires)
    ultimo = datetime(2026, 10, 8, 23, 59, tzinfo=ZONA_HORARIA)
    siguiente = datetime(2026, 10, 9, 0, 0, tzinfo=ZONA_HORARIA)
    assert not compartido.supera_anticipacion_maxima(ultimo, ahora, 3)
    assert compartido.supera_anticipacion_maxima(siguiente, ahora, 3)
    assert not compartido.supera_anticipacion_maxima(ahora, ahora, 1)


def test_el_fin_del_horizonte_es_el_final_del_ultimo_dia_reservable_si_llega_antes_que_el_horizonte():
    ahora = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)  # noqa: UP017
    assert compartido.fin_del_horizonte(ahora, 3) == datetime(2026, 10, 9, tzinfo=ZONA_HORARIA)
    assert compartido.fin_del_horizonte(ahora, compartido.HORIZONTE_DIAS) == ahora + timedelta(
        days=compartido.HORIZONTE_DIAS
    )
    assert compartido.fin_del_horizonte(ahora, 365) == ahora + timedelta(days=compartido.HORIZONTE_DIAS)


class _ConnQueFalla:
    def __init__(self, error: Exception | None, fila=(None,)) -> None:
        self.error, self.fila = error, fila

    async def fetchrow(self, sql, *args):
        if self.error:
            raise self.error
        return self.fila


async def test_una_falla_de_la_base_al_leer_la_anticipacion_maxima_sale_como_error_de_dominio_con_su_codigo():
    for causa in (TimeoutError(), ZeroDivisionError()):
        with pytest.raises(limites.AnticipacionMaximaNoDisponible) as error:
            await compartido.leer_anticipacion_maxima(_ConnQueFalla(causa), uuid.uuid4())
        assert error.value.codigo == limites.CODIGO_ANTICIPACION_NO_DISPONIBLE
        assert error.value.__cause__ is causa


async def test_un_negocio_inexistente_sale_como_error_de_dominio_y_la_clave_ausente_da_el_default():
    with pytest.raises(limites.AnticipacionMaximaNoDisponible) as error:
        await compartido.leer_anticipacion_maxima(_ConnQueFalla(None, fila=None), uuid.uuid4())
    assert error.value.codigo == limites.CODIGO_NEGOCIO_INEXISTENTE
    assert await compartido.leer_anticipacion_maxima(_ConnQueFalla(None), uuid.uuid4()) == 90


def test_los_textos_de_dias_concuerdan_en_numero():
    assert (compartido.texto_dias(1), compartido.texto_dias(7)) == ("1 día", "7 días")
    assert (compartido.texto_proximos_dias(1), compartido.texto_proximos_dias(7)) == (
        "el próximo día",
        "los próximos 7 días",
    )


def test_el_bot_no_tiene_su_propia_lectura_de_la_anticipacion_maxima():
    copias = [
        archivo.name
        for archivo in RAIZ.rglob("*.py")
        if "tests" not in archivo.relative_to(RAIZ).parts
        and "booking_max_advance_days" in archivo.read_text(encoding="utf-8")
    ]
    assert copias == []


@pytest.mark.parametrize(
    "valor", ["-62135596800", "-62135596800000", "-62135593200", "253402300800", "9" * 40, "abc", "", "1.5", "nan"]
)
def test_un_instante_de_boton_que_no_tiene_hora_local_del_negocio_se_descarta(valor):
    assert compartido.instante_de_boton(valor) is None


def test_un_instante_de_boton_valido_se_convierte_igual_en_cualquier_plataforma():
    esperado = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)  # noqa: UP017
    assert compartido.instante_de_boton(str(int(esperado.timestamp()))) == esperado
    assert compartido.instante_de_boton("253402300799") == datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)  # noqa: UP017
    assert compartido.instante_de_boton("0") == datetime(1970, 1, 1, tzinfo=timezone.utc)  # noqa: UP017
