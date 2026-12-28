"""La sesión de un canje de invitación con la contraseña rechazada vive poco, tiene tope y se limpia sola."""

import httpx
import pytest

from turnos_supabase_proxy import ClienteSupabaseAuth, ContrasenaDebil, InvitacionInvalida
from turnos_supabase_proxy import cliente as modulo

URL = "https://proyecto.supabase.co"
SESION = {"access_token": "a-1", "refresh_token": "r-1", "expires_in": 3600, "user": {"email": "ana@ejemplo.test"}}


def _cliente(llamadas: list[str], *, verify: int = 200) -> ClienteSupabaseAuth:
    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(request.url.path)
        if request.url.path.endswith("/verify"):
            return httpx.Response(verify, json=SESION if verify == 200 else {"error_code": "otp_expired"})
        return httpx.Response(200, json=SESION)

    return ClienteSupabaseAuth(URL, "anon", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _rechazar(_email):
    return False


async def test_un_canje_vencido_vuelve_a_verify_y_el_enlace_gastado_es_invalido(monkeypatch):
    llamadas: list[str] = []
    cliente = _cliente(llamadas)
    with pytest.raises(ContrasenaDebil):
        await cliente.aceptar_invitacion("hash-1", "x" * 14, validar_contrasena=_rechazar)
    assert len(cliente._canjes) == 1
    # Pasado el plazo (o tras un reinicio o en otra réplica) no queda nada: el enlace ya se gastó.
    ahora = modulo.time.monotonic()
    monkeypatch.setattr(modulo.time, "monotonic", lambda: ahora + modulo.VIGENCIA_CANJE_SEG + 1)
    cliente_gastado = _cliente(llamadas, verify=403)
    cliente_gastado._canjes = cliente._canjes
    with pytest.raises(InvitacionInvalida):
        await cliente_gastado.aceptar_invitacion("hash-1", "x" * 14)
    assert llamadas.count("/auth/v1/verify") == 2
    assert cliente_gastado._canjes == {}


async def test_dentro_del_plazo_el_reintento_no_vuelve_a_verify():
    llamadas: list[str] = []
    cliente = _cliente(llamadas)
    with pytest.raises(ContrasenaDebil):
        await cliente.aceptar_invitacion("hash-2", "x" * 14, validar_contrasena=_rechazar)
    await cliente.aceptar_invitacion("hash-2", "otra-clave-larga-1")
    assert llamadas.count("/auth/v1/verify") == 1
    assert cliente._canjes == {}


async def test_al_llegar_al_tope_se_desaloja_el_canje_mas_viejo(monkeypatch):
    monkeypatch.setattr(modulo, "MAX_CANJES_PENDIENTES", 3)
    cliente = _cliente([])
    for n in range(5):
        with pytest.raises(ContrasenaDebil):
            await cliente.aceptar_invitacion(f"hash-{n}", "x" * 14, validar_contrasena=_rechazar)
    assert len(cliente._canjes) == 3
    claves = [modulo.hashlib.sha256(f"hash-{n}".encode()).hexdigest() for n in range(5)]
    assert set(cliente._canjes) == set(claves[2:])


async def test_un_canje_nuevo_limpia_los_vencidos(monkeypatch):
    cliente = _cliente([])
    for n in range(3):
        with pytest.raises(ContrasenaDebil):
            await cliente.aceptar_invitacion(f"viejo-{n}", "x" * 14, validar_contrasena=_rechazar)
    assert len(cliente._canjes) == 3
    ahora = modulo.time.monotonic()
    monkeypatch.setattr(modulo.time, "monotonic", lambda: ahora + modulo.VIGENCIA_CANJE_SEG + 1)
    with pytest.raises(ContrasenaDebil):
        await cliente.aceptar_invitacion("nuevo", "x" * 14, validar_contrasena=_rechazar)
    assert set(cliente._canjes) == {modulo.hashlib.sha256(b"nuevo").hexdigest()}


@pytest.mark.parametrize(("estado", "cerrada"), [(204, True), (401, True), (500, False), (429, False)])
async def test_cerrar_sesion_dice_si_quedo_cerrada(estado, cerrada):
    cliente = ClienteSupabaseAuth(
        URL, "anon", http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(estado)))
    )
    assert await cliente.cerrar_sesion("acceso") is cerrada
