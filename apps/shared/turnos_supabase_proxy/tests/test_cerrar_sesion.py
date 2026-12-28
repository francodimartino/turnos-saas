"""`cerrar_sesion` dice si la sesión quedó cerrada, para que el logout pruebe con el refresh si Supabase falló."""

import httpx
import pytest

from turnos_supabase_proxy import ClienteSupabaseAuth


@pytest.mark.parametrize(("estado", "cerrada"), [(204, True), (401, True), (500, False), (429, False)])
async def test_cerrar_sesion_dice_si_quedo_cerrada(estado, cerrada):
    cliente = ClienteSupabaseAuth(
        "https://proyecto.supabase.co",
        "anon",
        http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(estado))),
    )
    assert await cliente.cerrar_sesion("acceso") is cerrada
