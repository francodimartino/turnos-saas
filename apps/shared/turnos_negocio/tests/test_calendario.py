import uuid
from datetime import datetime, timedelta

from turnos_negocio.calendario import (
    TEXTO_EVENTO_ANONIMIZADO,
    es_id_de_evento_valido,
    evento_de_turno,
    id_evento_de_turno,
)

INICIO = datetime.fromisoformat("2026-11-03T15:00:00+00:00")
FIN = INICIO + timedelta(minutes=45)


def _evento(**kw):
    datos = dict(
        servicio="Corte de pelo",
        cliente_nombre="Ana Pérez",
        cliente_anonimizado=False,
        inicio=INICIO,
        fin=FIN,
    )
    datos.update(kw)
    return evento_de_turno(**datos)


def test_el_evento_lleva_servicio_y_cliente_con_el_texto_de_siempre():
    e = _evento(id_externo="evt-1")
    assert e.titulo == "Corte de pelo — Ana Pérez"
    assert e.descripcion == "Servicio: Corte de pelo\nCliente: Ana Pérez"
    assert (e.inicio, e.fin, e.id_externo) == (INICIO, FIN, "evt-1")


def test_un_cliente_anonimizado_no_aporta_datos_ni_se_inventan():
    e = _evento(cliente_nombre="Ana Pérez", cliente_anonimizado=True)
    assert "Ana" not in e.titulo + e.descripcion
    assert e.titulo == "Corte de pelo — (cliente anonimizado)"


def test_sin_nombre_el_cliente_se_muestra_generico():
    assert _evento(cliente_nombre=None).titulo == "Corte de pelo — Cliente"


def test_el_texto_neutro_es_el_de_siempre():
    assert TEXTO_EVENTO_ANONIMIZADO == ("Turno (cliente anonimizado)", "Datos del cliente eliminados.")


def test_el_id_del_evento_de_un_turno_es_siempre_el_mismo_y_lo_acepta_google():
    turno = uuid.uuid4()
    assert id_evento_de_turno(turno) == turno.hex == id_evento_de_turno(turno)
    assert es_id_de_evento_valido(id_evento_de_turno(turno))


def test_si_el_evento_se_borro_a_mano_el_id_nuevo_es_otro_estable_y_valido():
    turno = uuid.uuid4()
    primero = id_evento_de_turno(turno)
    segundo = id_evento_de_turno(turno, primero)
    assert segundo != primero and segundo == id_evento_de_turno(turno, primero)
    assert es_id_de_evento_valido(segundo)
    assert id_evento_de_turno(turno, segundo) not in (primero, segundo)


def test_el_id_depende_del_turno():
    assert id_evento_de_turno(uuid.uuid4()) != id_evento_de_turno(uuid.uuid4())
    assert id_evento_de_turno(uuid.uuid4(), "evt") != id_evento_de_turno(uuid.uuid4(), "evt")


def test_un_id_con_mayusculas_guiones_o_corto_no_es_valido():
    assert not es_id_de_evento_valido("ABCDE12345")
    assert not es_id_de_evento_valido(str(uuid.uuid4()))
    assert not es_id_de_evento_valido("abc")


def test_el_evento_lleva_el_id_a_crear():
    assert _evento(id_a_crear="abc123").id_a_crear == "abc123"
