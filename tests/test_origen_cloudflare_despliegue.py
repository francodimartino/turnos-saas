"""El origen exclusivo de Cloudflare queda declarado en el despliegue y reenviado al entorno local."""

from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
BACKENDS_PUBLICOS = {"turnos-web-backend", "turnos-dashboard-backend", "turnos-admin-backend", "turnos-bot"}
VARIABLES = ("ORIGEN_CABECERA_NOMBRE", "ORIGEN_CABECERA_SECRETO")
EXCEPCION = "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"


def _servicios_render() -> dict[str, dict]:
    blueprint = yaml.safe_load((RAIZ / "render.yaml").read_text(encoding="utf-8"))
    return {s["name"]: s for s in blueprint["services"]}


def test_cada_backend_publico_declara_nombre_y_secreto_sin_valor_versionado():
    servicios = _servicios_render()
    for nombre in BACKENDS_PUBLICOS:
        variables = {v["key"]: v for v in servicios[nombre]["envVars"]}
        for clave in VARIABLES:
            assert variables[clave].get("sync") is False, f"{nombre}: {clave} se carga en el panel, no en el repo"
            assert "value" not in variables[clave], nombre


def test_la_excepcion_de_desarrollo_nunca_se_declara_en_render():
    for nombre, servicio in _servicios_render().items():
        assert EXCEPCION not in {v["key"] for v in servicio.get("envVars", [])}, nombre


def test_health_sigue_siendo_el_chequeo_de_cada_backend_publico():
    servicios = _servicios_render()
    for nombre in BACKENDS_PUBLICOS:
        assert servicios[nombre]["healthCheckPath"] == "/health"


def test_el_compose_reenvia_las_variables_de_origen_a_los_backends_con_origen():
    compose = yaml.safe_load((RAIZ / "local" / "docker-compose.yml").read_text(encoding="utf-8"))
    for nombre in ("bot", "dashboard-backend", "admin-backend"):
        entorno = compose["services"][nombre]["environment"]
        assert entorno.get(EXCEPCION) == "${" + EXCEPCION + "}", nombre


def test_la_documentacion_de_despliegue_menciona_las_variables():
    texto = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    for clave in VARIABLES:
        assert clave in texto
    for nombre in ("web-backend", "dashboard-backend", "admin-backend"):
        assert "ORIGEN_CABECERA_SECRETO" in (RAIZ / "apps" / nombre / "README.md").read_text(encoding="utf-8")


def test_el_bot_no_registra_el_webhook_key_en_el_access_log():
    assert "--no-access-log" in _servicios_render()["turnos-bot"]["startCommand"]


def test_el_bot_exige_el_origen_de_cloudflare_y_la_documentacion_lo_dice():
    app = (RAIZ / "apps" / "bot" / "turnos_bot" / "app.py").read_text(encoding="utf-8")
    assert "MiddlewareOrigenVerificado" in app
    texto = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "149.154.160.0/20" in texto and "91.108.4.0/22" in texto  # las redes de Telegram del WAF
    assert "`bot.`" in texto.split("### Origen exclusivo de Cloudflare", 1)[1].split("###", 1)[0]
