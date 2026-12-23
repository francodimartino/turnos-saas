"""El commit que corre sale solo de la variable de la plataforma, y nunca se expone otra cosa."""

import pytest

from turnos_http import COMMIT_DESCONOCIDO, SaludOut, commit_desplegado, cuerpo_salud

SHA = "0123456789abcdef0123456789abcdef01234567"


def test_sin_variable_el_commit_es_desconocido():
    assert commit_desplegado({}) == COMMIT_DESCONOCIDO == "desconocido"


def test_devuelve_el_sha_de_render_git_commit():
    assert commit_desplegado({"RENDER_GIT_COMMIT": SHA}) == SHA


def test_normaliza_mayusculas_y_espacios_alrededor():
    assert commit_desplegado({"RENDER_GIT_COMMIT": f"  {SHA.upper()}\n"}) == SHA


@pytest.mark.parametrize(
    "valor",
    [
        "",
        "   ",
        "abc",  # demasiado corto
        "g" * 40,  # no hexadecimal
        SHA + "0",  # 41 caracteres
        "a" * 65,
        "ver: " + SHA,
        "postgresql://usuario:clave@host/db",
        SHA + "\nX-Otro: 1",
        "0123456789abcdef0123456789abcdef0123456\u0661",
    ],
)
def test_un_valor_que_no_es_un_sha_es_desconocido(valor):
    assert commit_desplegado({"RENDER_GIT_COMMIT": valor}) == COMMIT_DESCONOCIDO


def test_sin_argumento_lee_el_entorno_del_proceso(monkeypatch):
    assert commit_desplegado() == COMMIT_DESCONOCIDO
    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)
    assert commit_desplegado() == SHA


def test_el_cuerpo_tiene_solo_estado_y_commit(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)
    assert cuerpo_salud("ok") == {"estado": "ok", "commit": SHA}
    assert cuerpo_salud("no_disponible") == {"estado": "no_disponible", "commit": SHA}
    assert set(SaludOut.model_fields) == {"estado", "commit"}
