"""Ningún par de servicios del entorno local comparte puerto: .env.example, compose, scripts y READMEs coinciden."""

import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
PUERTO_EN_ORIGEN = re.compile(r"^(\w+_ORIGIN)=https?://(?:localhost|127\.0\.0\.1):(\d+)\s*$", re.MULTILINE)
PUERTO_EN_LOCAL = re.compile(r"^(P_[A-Z_]+) = (\d+)$", re.MULTILINE)


def _origenes_de_ejemplo() -> dict[str, int]:
    """Puerto local de cada `*_ORIGIN` que declara un `.env.example` (clave: `app:VARIABLE`)."""
    encontrados: dict[str, int] = {}
    for ruta in sorted((RAIZ / "apps").glob("*/.env.example")):
        for variable, puerto in PUERTO_EN_ORIGEN.findall(ruta.read_text(encoding="utf-8")):
            encontrados[f"{ruta.parent.name}:{variable}"] = int(puerto)
    return encontrados


def _puertos_del_entorno_local() -> dict[str, int]:
    texto = (RAIZ / "scripts" / "local.py").read_text(encoding="utf-8")
    return {nombre: int(puerto) for nombre, puerto in PUERTO_EN_LOCAL.findall(texto)}


def test_web_origin_de_ejemplo_no_choca_con_los_frontends_locales():
    origenes = _origenes_de_ejemplo()
    assert "web-backend:WEB_ORIGIN" in origenes
    puerto_web = origenes["web-backend:WEB_ORIGIN"]
    ocupados = _puertos_del_entorno_local()
    assert puerto_web not in ocupados.values(), f"WEB_ORIGIN usa el puerto {puerto_web}, ya ocupado: {ocupados}"


def test_puertos_del_entorno_local_sin_duplicados():
    puertos = _puertos_del_entorno_local()
    assert puertos, "no se encontraron puertos en local.py"
    repetidos = {p for p in puertos.values() if list(puertos.values()).count(p) > 1}
    assert not repetidos, f"puertos repetidos: {repetidos}"


def test_origenes_de_ejemplo_no_repiten_puerto():
    origenes = _origenes_de_ejemplo()
    puertos = list(origenes.values())
    assert len(puertos) == len(set(puertos)), f"dos orígenes comparten puerto: {origenes}"


def test_compose_no_publica_dos_servicios_en_el_mismo_puerto_del_host():
    compose = yaml.safe_load((RAIZ / "local" / "docker-compose.yml").read_text(encoding="utf-8"))
    publicados: dict[str, str] = {}
    for servicio, definicion in compose["services"].items():
        for puerto in definicion.get("ports", []):
            host = str(puerto).rsplit(":", 2)[-2] if str(puerto).count(":") >= 2 else str(puerto).split(":")[0]
            assert host not in publicados, f"{servicio} y {publicados[host]} publican {host}"
            publicados[host] = servicio


def test_readme_del_web_frontend_usa_el_puerto_de_web_origin():
    puerto = _origenes_de_ejemplo()["web-backend:WEB_ORIGIN"]
    texto = (RAIZ / "apps" / "web-frontend" / "README.md").read_text(encoding="utf-8")
    assert f"http://localhost:{puerto}" in texto
    vite = (RAIZ / "apps" / "web-frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert f"port: {puerto}" in vite


def test_docs_locales_mencionan_cada_puerto_de_frontend():
    texto = (RAIZ / "docs" / "local.md").read_text(encoding="utf-8")
    for puerto in (5173, 5174):
        assert str(puerto) in texto
