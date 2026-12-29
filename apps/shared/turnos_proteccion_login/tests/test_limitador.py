"""Limitador de intentos en memoria con reloj inyectado."""

import pytest

from turnos_proteccion_login import ClavesConocidas, LimitadorIntentos, RitmoPorClave, limites_desde_entorno


class Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_rechaza_el_intento_n_mas_uno_con_espera_restante():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=3, ventana_seg=60, reloj=reloj)
    for _ in range(3):
        assert lim.intentar("a").permitido
        reloj.t += 10
    r = lim.intentar("a")
    assert not r.permitido
    # el primer intento fue en t=1000; ahora es 1030: faltan 30 s para que salga de la ventana
    assert r.espera_seg == pytest.approx(30)


def test_otra_clave_no_se_afecta():
    lim = LimitadorIntentos(limite=1, ventana_seg=60, reloj=Reloj())
    assert lim.intentar("a").permitido
    assert not lim.intentar("a").permitido
    assert lim.intentar("b").permitido


def test_pasada_la_ventana_vuelve_a_permitir():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=1, ventana_seg=60, reloj=reloj)
    assert lim.intentar("a").permitido
    assert not lim.intentar("a").permitido
    reloj.t += 60.1
    assert lim.intentar("a").permitido


def test_ventana_deslizante_libera_de_a_un_intento():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=2, ventana_seg=60, reloj=reloj)
    assert lim.intentar("a").permitido
    reloj.t += 40
    assert lim.intentar("a").permitido
    reloj.t += 30  # el primero ya salió; el segundo todavía no
    assert lim.intentar("a").permitido
    assert not lim.intentar("a").permitido


def test_tope_de_claves_en_memoria():
    lim = LimitadorIntentos(limite=5, ventana_seg=60, max_claves=3, reloj=Reloj())
    for i in range(10):
        lim.intentar(f"k{i}")
    assert lim.cantidad_claves() <= 3


def test_limites_desde_entorno_con_defaults_y_override(monkeypatch):
    for v in ("LOGIN_LIMITE_IP", "LOGIN_LIMITE_EMAIL", "LOGIN_VENTANA_SEG"):
        monkeypatch.delenv(v, raising=False)
    cfg = limites_desde_entorno()
    assert cfg.por_ip == 20 and cfg.por_email == 5 and cfg.ventana_seg == 900
    monkeypatch.setenv("LOGIN_LIMITE_IP", "7")
    monkeypatch.setenv("LOGIN_LIMITE_EMAIL", "2")
    monkeypatch.setenv("LOGIN_VENTANA_SEG", "60")
    cfg = limites_desde_entorno()
    assert (cfg.por_ip, cfg.por_email, cfg.ventana_seg) == (7, 2, 60)


def test_valor_invalido_en_entorno_usa_el_default(monkeypatch):
    monkeypatch.setenv("LOGIN_LIMITE_IP", "abc")
    monkeypatch.setenv("LOGIN_LIMITE_EMAIL", "0")
    cfg = limites_desde_entorno()
    assert cfg.por_ip == 20 and cfg.por_email == 5


def test_consultar_no_registra_intentos_y_informa_el_bloqueo():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=2, ventana_seg=60, reloj=reloj)
    for _ in range(5):
        assert lim.consultar("a").permitido  # mirar no cuenta
    assert lim.cantidad_claves() == 0
    lim.intentar("a")
    lim.intentar("a")
    reloj.t += 20
    r = lim.consultar("a")
    assert not r.permitido
    assert r.espera_seg == pytest.approx(40)
    reloj.t += 41
    assert lim.consultar("a").permitido


def test_llenar_el_limitador_con_claves_basura_no_desaloja_una_clave_bloqueada():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=5, ventana_seg=900, max_claves=100, reloj=reloj)
    for _ in range(5):
        lim.intentar("dueno@ejemplo.test")
    assert not lim.consultar("dueno@ejemplo.test").permitido
    for i in range(1000):
        reloj.t += 0.001
        lim.intentar(f"basura{i}@x.test")
    assert not lim.consultar("dueno@ejemplo.test").permitido
    assert lim.cantidad_claves() <= 100


def test_con_todas_las_claves_bloqueadas_la_clave_nueva_se_rechaza_y_nada_se_desaloja():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=1, ventana_seg=900, max_claves=3, reloj=reloj)
    for k in ("a", "b", "c"):
        lim.intentar(k)
    reloj.t += 100
    nuevo = lim.intentar("d")
    assert not nuevo.permitido and nuevo.espera_seg == pytest.approx(800)
    assert lim.cantidad_claves() == 3
    assert all(not lim.consultar(k).permitido for k in ("a", "b", "c"))
    reloj.t += 801  # vencidas las bloqueadas, la clave nueva entra
    assert lim.intentar("d").permitido


def test_ritmo_por_clave_pone_en_fila_y_rechaza_solo_si_la_fila_pasa_el_maximo():
    reloj = Reloj()
    ritmo = RitmoPorClave(demora_seg=2, espera_max_seg=5, reloj=reloj)
    assert ritmo.reservar("a") == 0
    assert ritmo.reservar("a") == pytest.approx(2)
    assert ritmo.reservar("a") == pytest.approx(4)
    assert ritmo.reservar("a") is None  # la fila ya pide 6 s
    assert ritmo.reservar("b") == 0  # otra clave no se afecta
    reloj.t += 10
    assert ritmo.reservar("a") == 0


def test_ritmo_por_clave_tiene_tope_de_claves_y_falla_cerrado():
    reloj = Reloj()
    ritmo = RitmoPorClave(demora_seg=2, espera_max_seg=5, max_claves=2, reloj=reloj)
    assert ritmo.reservar("a") == 0 and ritmo.reservar("b") == 0
    assert ritmo.reservar("c") is None
    reloj.t += 3
    assert ritmo.reservar("c") == 0


def test_una_clave_bloqueada_vencida_si_se_puede_desalojar():
    reloj = Reloj()
    lim = LimitadorIntentos(limite=1, ventana_seg=60, max_claves=2, reloj=reloj)
    lim.intentar("a")
    lim.intentar("b")
    reloj.t += 61
    lim.intentar("c")
    assert lim.cantidad_claves() <= 2 and lim.consultar("a").permitido


def test_liberar_devuelve_el_ultimo_intento():
    lim = LimitadorIntentos(limite=1, ventana_seg=60, reloj=Reloj())
    lim.intentar("a")
    assert not lim.consultar("a").permitido
    lim.liberar("a")
    assert lim.consultar("a").permitido and lim.cantidad_claves() == 0
    lim.liberar("no-existe")  # no rompe


def test_el_rechazo_por_limitador_lleno_se_distingue_del_tope_de_la_clave():
    limitador = LimitadorIntentos(1, 100, max_claves=1, reloj=lambda: 0.0)
    assert limitador.intentar("a").permitido
    propio = limitador.intentar("a")
    nueva = limitador.intentar("b")
    assert not propio.permitido and not propio.lleno
    assert not nueva.permitido and nueva.lleno


def test_claves_conocidas_vencen_y_tienen_tope():
    ahora = [0.0]
    conocidas = ClavesConocidas(vida_seg=10, max_claves=2, reloj=lambda: ahora[0])
    conocidas.agregar("a")
    conocidas.agregar("b")
    conocidas.agregar("c")  # sale la más vieja
    assert conocidas.huella_de("a") is None and conocidas.huella_de("b") == "" and conocidas.huella_de("c") == ""
    ahora[0] = 10
    assert conocidas.huella_de("b") is None


def test_claves_conocidas_solo_valen_con_la_misma_huella():
    conocidas = ClavesConocidas(vida_seg=10, reloj=lambda: 0.0)
    conocidas.agregar("a", "huella-vieja")
    assert conocidas.huella_de("a") == "huella-vieja"
    assert conocidas.huella_de("a") != "huella-nueva"
