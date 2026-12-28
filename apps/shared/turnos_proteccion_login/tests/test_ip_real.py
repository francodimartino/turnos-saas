"""ip_real: solo confía en un header si la configuración inyectada lo pide; no lee el entorno del proceso."""

from types import SimpleNamespace

from turnos_proteccion_login import ConfigIp, ip_real, ip_visitante


def req(headers=None, host="10.0.0.9"):
    return SimpleNamespace(headers=headers or {}, client=SimpleNamespace(host=host))


def test_sin_header_configurado_usa_client_host_e_ignora_headers_falsificados():
    r = req({"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "5.6.7.8"})
    assert ip_real(r) == "10.0.0.9"
    assert ip_real(r, ConfigIp()) == "10.0.0.9"


def test_cf_connecting_ip():
    assert ip_real(req({"cf-connecting-ip": "1.2.3.4"}), ConfigIp(header="CF-Connecting-IP")) == "1.2.3.4"


def test_x_forwarded_for_toma_el_salto_confiable():
    # el cliente puede anteponer IPs falsas; el proxy confiable agrega la real al final
    uno = ConfigIp(header="X-Forwarded-For")
    assert ip_real(req({"x-forwarded-for": "9.9.9.9, 1.2.3.4"}), uno) == "1.2.3.4"
    dos = ConfigIp(header="X-Forwarded-For", proxies_confiables=2)
    assert ip_real(req({"x-forwarded-for": "9.9.9.9, 1.2.3.4, 172.16.0.1"}), dos) == "1.2.3.4"
    # menos saltos que proxies confiables: no se puede confiar en la cadena
    assert ip_real(req({"x-forwarded-for": "1.2.3.4"}), dos) == "10.0.0.9"


def test_header_configurado_ausente_o_invalido_cae_a_client_host():
    cfg = ConfigIp(header="CF-Connecting-IP")
    assert ip_real(req({}), cfg) == "10.0.0.9"
    assert ip_real(req({"cf-connecting-ip": "no-es-ip"}), cfg) == "10.0.0.9"


def test_header_no_soportado_se_ignora():
    assert ip_real(req({"x-custom": "1.2.3.4"}), ConfigIp(header="X-Custom")) == "10.0.0.9"


def test_sin_client():
    assert ip_real(SimpleNamespace(headers={}, client=None)) == "desconocida"


def test_el_entorno_del_proceso_no_tiene_efecto(monkeypatch):
    monkeypatch.setenv("LOGIN_IP_HEADER", "CF-Connecting-IP")
    monkeypatch.setenv("LOGIN_PROXIES_CONFIABLES", "3")
    assert ip_real(req({"cf-connecting-ip": "1.2.3.4"})) == "10.0.0.9"
    cfg = ConfigIp(header="X-Forwarded-For")
    assert ip_real(req({"x-forwarded-for": "9.9.9.9, 1.2.3.4"}), cfg) == "1.2.3.4"


def req_con_estado(headers, verificado, host="10.0.0.9"):
    estado = SimpleNamespace(origen_verificado=True) if verificado else SimpleNamespace()
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host), state=estado)


def test_cf_connecting_ip_con_origen_exigido_solo_se_confia_si_el_origen_esta_verificado():
    cfg = ConfigIp(header="CF-Connecting-IP", exigir_origen_verificado=True)
    assert ip_real(req_con_estado({"cf-connecting-ip": "1.2.3.4"}, True), cfg) == "1.2.3.4"
    # pedido directo con la IP falsificada: se ignora y cuenta la IP del socket
    assert ip_real(req_con_estado({"cf-connecting-ip": "1.2.3.4"}, False), cfg) == "10.0.0.9"


def test_con_origen_exigido_un_request_sin_estado_no_confia_en_el_header():
    cfg = ConfigIp(header="CF-Connecting-IP", exigir_origen_verificado=True)
    assert ip_real(req({"cf-connecting-ip": "1.2.3.4"}), cfg) == "10.0.0.9"


def test_origen_verificado_distinto_de_true_no_cuenta():
    cfg = ConfigIp(header="CF-Connecting-IP", exigir_origen_verificado=True)
    r = SimpleNamespace(
        headers={"cf-connecting-ip": "1.2.3.4"},
        client=SimpleNamespace(host="10.0.0.9"),
        state=SimpleNamespace(origen_verificado="si"),
    )
    assert ip_real(r, cfg) == "10.0.0.9"


def test_x_forwarded_for_no_depende_del_origen_verificado():
    cfg = ConfigIp(header="X-Forwarded-For", exigir_origen_verificado=True)
    assert ip_real(req({"x-forwarded-for": "9.9.9.9, 1.2.3.4"}), cfg) == "1.2.3.4"


# --- Agrupación: una red IPv6 /64 cuenta como un solo origen (cualquiera puede rotar dentro de la suya) ---

CF = ConfigIp(header="CF-Connecting-IP")


def test_ipv6_de_una_misma_red_64_da_el_mismo_origen():
    a = ip_real(req({"cf-connecting-ip": "2001:db8:1:2::1"}), CF)
    b = ip_real(req({"cf-connecting-ip": "2001:db8:1:2:ffff:ffff:ffff:9"}), CF)
    assert a == b == "2001:db8:1:2::"


def test_ipv6_de_otra_red_64_da_otro_origen():
    assert ip_real(req({"cf-connecting-ip": "2001:db8:1:3::1"}), CF) != ip_real(
        req({"cf-connecting-ip": "2001:db8:1:2::1"}), CF
    )


def test_ipv4_se_cuenta_por_direccion_exacta():
    assert ip_real(req({"cf-connecting-ip": "203.0.113.7"}), CF) == "203.0.113.7"
    assert ip_real(req({"cf-connecting-ip": "203.0.113.8"}), CF) == "203.0.113.8"


def test_ipv4_mapeada_en_ipv6_se_cuenta_como_ipv4():
    assert ip_real(req({"cf-connecting-ip": "::ffff:203.0.113.7"}), CF) == "203.0.113.7"
    assert ip_real(req({"cf-connecting-ip": "::FFFF:cb00:7107"}), CF) == "203.0.113.7"


def test_ipv6_con_ambito_y_en_mayusculas_se_normaliza():
    assert ip_real(req({"cf-connecting-ip": "FE80::1%eth0"}), CF) == "fe80::"
    assert ip_real(req({"cf-connecting-ip": "2001:DB8:1:2::1"}), CF) == "2001:db8:1:2::"


def test_x_forwarded_for_y_socket_tambien_se_agrupan():
    xff = ConfigIp(header="X-Forwarded-For")
    assert ip_real(req({"x-forwarded-for": "9.9.9.9, 2001:db8:5:6::a"}), xff) == "2001:db8:5:6::"
    assert ip_real(req({}, host="2001:db8:7:8::22")) == "2001:db8:7:8::"


def test_un_socket_que_no_es_una_ip_se_deja_como_esta():
    assert ip_real(req({}, host="testclient")) == "testclient"


def test_ip_visitante_es_la_ip_real_sin_agrupar_y_ip_real_es_su_clave_de_tope():
    cfg = ConfigIp(header="CF-Connecting-IP")
    r = req({"cf-connecting-ip": "2001:db8:1:2::abcd"})
    assert ip_visitante(r, cfg) == "2001:db8:1:2::abcd"
    assert ip_real(r, cfg) == "2001:db8:1:2::"
    assert ip_visitante(req({"cf-connecting-ip": "203.0.113.7"}), cfg) == "203.0.113.7"
    assert ip_visitante(req({}, host="testclient"), cfg) == "testclient"
    assert ip_visitante(SimpleNamespace(headers={}, client=None)) == "desconocida"
