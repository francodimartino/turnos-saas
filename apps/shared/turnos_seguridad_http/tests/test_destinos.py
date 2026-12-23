"""Defensa contra SSRF: lista de hosts, direcciones no públicas después de resolver el DNS y redirecciones."""

import httpx
import pytest

from turnos_seguridad_http import (
    HOSTS_EXTERNOS_FIJOS,
    DestinoProhibido,
    TransporteSeguro,
    es_host_de_supabase,
    ip_prohibida,
    validar_destino,
    validar_url,
)

PUBLICA = "8.8.8.8"


def resolvedor_de(*direcciones: str):
    async def resolver(_host: str):
        return list(direcciones)

    return resolver


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "127.1.2.3",
        "10.0.0.5",
        "172.16.0.1",
        "172.31.255.255",
        "192.168.1.1",
        "169.254.169.254",  # metadatos de AWS, GCP y Azure
        "169.254.0.1",
        "100.64.0.1",  # CGNAT
        "0.0.0.0",  # noqa: S104 - dirección a rechazar, no a escuchar
        "224.0.0.1",
        "240.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fd00:ec2::254",  # metadatos de AWS por IPv6
        "fc00::1",
        "::ffff:127.0.0.1",  # IPv4 de loopback embebida
        "::ffff:169.254.169.254",
        "2002:a9fe:a9fe::1",  # 6to4 con 169.254.169.254
        "2001:0:4136:e378:8000:63bf:3fff:fdd2",  # Teredo
        "no-es-una-ip",
        "",
    ],
)
def test_direcciones_no_publicas_son_prohibidas(ip):
    assert ip_prohibida(ip)


@pytest.mark.parametrize("ip", [PUBLICA, "1.1.1.1", "142.250.80.46", "2606:4700:4700::1111"])
def test_direcciones_publicas_pasan(ip):
    assert not ip_prohibida(ip)


@pytest.mark.parametrize("host", sorted(HOSTS_EXTERNOS_FIJOS))
def test_hosts_fijos_pasan(host):
    assert validar_url(f"https://{host}/ruta?x=1") == host


@pytest.mark.parametrize(
    "url",
    [
        "http://api.resend.com/emails",  # sin TLS
        "ftp://api.resend.com/emails",
        "file:///etc/passwd",
        "//api.resend.com/emails",
        "https://evil.example/emails",
        "https://api.resend.com.evil.example/emails",  # el host permitido como prefijo
        "https://evil.example/api.resend.com",
        "https://evil.api.resend.com/emails",  # subdominio que no está en la lista
        "https://api.resend.com@evil.example/emails",  # el host real es el de después de la arroba
        "https://user:pass@api.resend.com/emails",
        "https://api.resend.com:8443/emails",
        "https://api.resend.com:22/",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/",
        "https://127.0.0.1/",
        "https://localhost/",
        "https://api.resend.com\\@evil.example/",
        " https://api.resend.com/emails",
        "https://api.resend.com/emails\n",
        "https://",
        "",
    ],
)
def test_urls_fuera_de_la_lista_son_prohibidas(url):
    with pytest.raises(DestinoProhibido):
        validar_url(url)


def test_el_mensaje_no_incluye_la_url():
    with pytest.raises(DestinoProhibido) as e:
        validar_url("https://usuario:clave-secreta@evil.example/x")
    assert "clave-secreta" not in str(e.value)
    assert "evil.example" not in str(e.value)


def test_el_host_de_supabase_se_pasa_como_extra():
    with pytest.raises(DestinoProhibido):
        validar_url("https://proyecto.supabase.co/auth/v1")
    assert (
        validar_url("https://proyecto.supabase.co/auth/v1", hosts_extra=["proyecto.supabase.co"])
        == "proyecto.supabase.co"
    )
    assert (
        validar_url("https://PROYECTO.supabase.co./x", hosts_extra=["proyecto.supabase.co"]) == "proyecto.supabase.co"
    )
    with pytest.raises(DestinoProhibido):
        validar_url("https://otro.supabase.co/x", hosts_extra=["proyecto.supabase.co"])


@pytest.mark.parametrize(
    ("host", "esperado"),
    [
        ("abc.supabase.co", True),
        ("ABC.supabase.co.", True),
        ("supabase.co", False),
        (".supabase.co", False),
        ("a.b.supabase.co", False),
        ("abc.supabase.co.evil.example", False),
        ("evilsupabase.co", False),
    ],
)
def test_host_de_supabase(host, esperado):
    assert es_host_de_supabase(host) is esperado


async def test_destino_valido_con_dns_publico_pasa():
    url = "https://api.resend.com/emails"
    assert await validar_destino(url, resolvedor=resolvedor_de(PUBLICA)) == url


@pytest.mark.parametrize(
    "direcciones",
    [
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["10.1.2.3"],
        ["::1"],
        ["::ffff:10.0.0.1"],
        [PUBLICA, "169.254.169.254"],  # una sola dirección privada entre varias alcanza para rechazar
        ["169.254.169.254", PUBLICA],
        [],
    ],
)
async def test_host_permitido_que_resuelve_a_una_ip_no_publica_es_prohibido(direcciones):
    # DNS rebinding: el nombre está en la lista pero el DNS lo manda adentro de la red.
    with pytest.raises(DestinoProhibido):
        await validar_destino("https://api.resend.com/emails", resolvedor=resolvedor_de(*direcciones))


async def test_un_host_que_no_resuelve_es_prohibido():
    async def no_resuelve(_host):
        raise DestinoProhibido("el host no se pudo resolver")

    with pytest.raises(DestinoProhibido):
        await validar_destino("https://api.resend.com/", resolvedor=no_resuelve)


async def test_ip_literal_publica_fuera_de_la_lista_es_prohibida():
    with pytest.raises(DestinoProhibido):
        await validar_destino(f"https://{PUBLICA}/", resolvedor=resolvedor_de(PUBLICA))


async def test_el_transporte_corta_antes_de_conectar():
    llamadas = []

    def interno(request):
        llamadas.append(request.url.host)
        return httpx.Response(200, json={})

    transporte = TransporteSeguro(httpx.MockTransport(interno), resolvedor=resolvedor_de(PUBLICA))
    async with httpx.AsyncClient(transport=transporte) as cliente:
        assert (await cliente.get("https://api.resend.com/emails")).status_code == 200
        for url in (
            "https://evil.example/",
            "http://api.resend.com/",
            "https://169.254.169.254/latest/meta-data/",
            "https://api.resend.com:8443/",
        ):
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente.get(url)
    assert llamadas == ["api.resend.com"]


async def test_el_transporte_rechaza_un_host_permitido_que_resuelve_a_metadatos():
    llamadas = []
    transporte = TransporteSeguro(
        httpx.MockTransport(lambda r: llamadas.append(r) or httpx.Response(200)),
        resolvedor=resolvedor_de("169.254.169.254"),
    )
    async with httpx.AsyncClient(transport=transporte) as cliente:
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get("https://api.telegram.org/bot/getMe")
    assert llamadas == []


async def test_una_redireccion_a_un_host_no_permitido_no_se_sigue():
    vistos = []

    def interno(request):
        vistos.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest/meta-data/"})

    transporte = TransporteSeguro(httpx.MockTransport(interno), resolvedor=resolvedor_de(PUBLICA))
    # Con `follow_redirects=False` (el valor por defecto de los clientes del proyecto) la 302 llega tal cual.
    async with httpx.AsyncClient(transport=transporte) as cliente:
        respuesta = await cliente.get("https://api.resend.com/emails")
    assert respuesta.status_code == 302
    assert vistos == ["https://api.resend.com/emails"]


async def test_aun_siguiendo_redirecciones_el_transporte_corta_la_segunda_conexion():
    vistos = []

    def interno(request):
        vistos.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest/meta-data/"})

    transporte = TransporteSeguro(httpx.MockTransport(interno), resolvedor=resolvedor_de(PUBLICA))
    async with httpx.AsyncClient(transport=transporte, follow_redirects=True) as cliente:
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get("https://api.resend.com/emails")
    assert vistos == ["https://api.resend.com/emails"]
