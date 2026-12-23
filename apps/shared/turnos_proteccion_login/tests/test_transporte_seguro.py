"""Turnstile usa `TransporteSeguro` por defecto y falla cerrado con `TurnstileNoDisponible`."""

import asyncio

import httpx
import pytest
from turnos_seguridad_http import TransporteSeguro

from turnos_proteccion_login.turnstile import TurnstileNoDisponible, VerificadorTurnstile


def test_turnstile_por_defecto_usa_transporte_seguro_y_rechaza_otro_host():
    async def probar() -> None:
        verificador = VerificadorTurnstile("secreto-de-prueba", reutilizar_cliente=True)
        try:
            assert verificador._http is not None
            transporte = verificador._http._transport
            assert isinstance(transporte, TransporteSeguro)
            assert transporte._hosts_extra == ("challenges.cloudflare.com",)
            with pytest.raises(httpx.UnsupportedProtocol):
                await verificador._http.post("https://169.254.169.254/x", data={})
            with pytest.raises(httpx.UnsupportedProtocol):
                await verificador._http.post("https://otro.example.com/x", data={})
        finally:
            await verificador.cerrar()

    asyncio.run(probar())


def test_turnstile_transporte_inyectado_se_respeta():
    propio = httpx.MockTransport(lambda p: httpx.Response(200, json={"success": True}))

    async def probar() -> bool:
        return await VerificadorTurnstile("secreto-de-prueba", propio).verificar("token")

    assert asyncio.run(probar()) is True


def test_turnstile_sin_inyeccion_falla_cerrado_si_el_destino_fuera_prohibido(monkeypatch):
    from turnos_proteccion_login import turnstile

    monkeypatch.setattr(turnstile, "SITEVERIFY_URL", "https://10.0.0.5/siteverify")
    with pytest.raises(TurnstileNoDisponible):
        asyncio.run(VerificadorTurnstile("secreto-de-prueba").verificar("token"))
