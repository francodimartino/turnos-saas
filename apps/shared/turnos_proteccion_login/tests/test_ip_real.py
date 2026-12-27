"""ip_real: solo confía en un header si la configuración inyectada lo pide; no lee el entorno del proceso."""

from types import SimpleNamespace

from turnos_proteccion_login import ConfigIp, ip_real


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


def test_clave_ip_agrupa_ipv6_por_64_y_deja_ipv4_igual():
    from turnos_proteccion_login import clave_ip

    assert clave_ip("2001:db8:1:2::1") == clave_ip("2001:db8:1:2:ffff:ffff:ffff:ffff")
    assert clave_ip("2001:db8:1:2::1") != clave_ip("2001:db8:1:3::1")
    assert clave_ip("2001:DB8:1:2::1") == clave_ip("2001:db8:1:2:0:0:0:9")
    assert clave_ip("203.0.113.5") == "203.0.113.5"
    assert clave_ip("::ffff:203.0.113.5") == "203.0.113.5"  # IPv4 mapeada: es la misma persona que la IPv4
    assert clave_ip("desconocida") == "desconocida" and clave_ip("") == ""
    assert clave_ip("fe80::1%eth0") == clave_ip("fe80::2")  # con zona: no rompe
