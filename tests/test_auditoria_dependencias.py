"""Auditoría de dependencias en el CI: el decisor (`.github/scripts/auditar_dependencias.py`) y los workflows.

El decisor se carga desde su ruta (no es un paquete). Las entradas inválidas o rotas terminan siempre en un
código de salida 2 con `error[codigo]`, nunca en un traceback.
"""

import datetime as dt
import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / ".github" / "scripts" / "auditar_dependencias.py"
EXCEPCIONES = RAIZ / ".github" / "auditoria-excepciones.json"
WORKFLOWS = RAIZ / ".github" / "workflows"
HOY = "2026-12-18"

_spec = importlib.util.spec_from_file_location("auditar_dependencias", SCRIPT)
assert _spec is not None and _spec.loader is not None
aud = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aud)


def _escribir(tmp_path: Path, nombre: str, contenido) -> Path:
    ruta = tmp_path / nombre
    ruta.write_text(contenido if isinstance(contenido, str) else json.dumps(contenido), encoding="utf-8")
    return ruta


def _excepciones(tmp_path: Path, *items) -> Path:
    return _escribir(tmp_path, "exc.json", {"excepciones": list(items)})


def _exc(id_="GHSA-aaaa", motivo="solo dev", vence="2027-01-10"):
    return {"id": id_, "motivo": motivo, "vence": vence}


def _pip(*vulns, nombre="paq", version="1.0"):
    return {"dependencies": [{"name": nombre, "version": version, "vulns": list(vulns)}]}


def _vuln(id_="PYSEC-1", aliases=("GHSA-aaaa",)):
    return {"id": id_, "aliases": list(aliases), "fix_versions": ["2.0"]}


def _npm(severidad="high", ghsa="GHSA-aaaa", nombre="paq"):
    via = {
        "source": 1,
        "name": nombre,
        "severity": severidad,
        "url": f"https://github.com/advisories/{ghsa}",
        "range": "<2",
    }
    return {"vulnerabilities": {nombre: {"severity": severidad, "via": [via]}}}


def _correr(capsys, *args):
    codigo = aud.main([str(a) for a in args])
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


# --- decisión ---------------------------------------------------------------------------------------------------


def test_sin_hallazgos_pasa(tmp_path, capsys):
    exc = _excepciones(tmp_path)
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--pip", informe, "--hoy", HOY)
    assert codigo == 0 and "sin hallazgos bloqueantes" in out


def test_informe_npm_sin_vulnerabilidades_pasa(tmp_path, capsys):
    exc = _excepciones(tmp_path)
    informe = _escribir(tmp_path, "npm.json", {"vulnerabilities": {}})
    assert _correr(capsys, "--excepciones", exc, "--npm", informe, "--hoy", HOY)[0] == 0


def test_vulnerabilidad_de_pip_sin_excepcion_bloquea(tmp_path, capsys):
    exc = _excepciones(tmp_path)
    informe = _escribir(tmp_path, "pip.json", _pip(_vuln()))
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--pip", informe, "--hoy", HOY)
    assert codigo == 1 and "BLOQUEA" in out and "PYSEC-1" in out


def test_la_excepcion_vale_por_alias(tmp_path, capsys):
    exc = _excepciones(tmp_path, _exc("ghsa-AAAA"))
    informe = _escribir(tmp_path, "pip.json", _pip(_vuln()))
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--pip", informe, "--hoy", HOY)
    assert codigo == 0 and "tolerado" in out


@pytest.mark.parametrize("severidad,codigo_esperado", [("critical", 1), ("high", 1), ("moderate", 0), ("low", 0)])
def test_npm_solo_bloquea_alto_y_critico(tmp_path, capsys, severidad, codigo_esperado):
    exc = _excepciones(tmp_path)
    informe = _escribir(tmp_path, "npm.json", _npm(severidad))
    assert _correr(capsys, "--excepciones", exc, "--npm", informe, "--hoy", HOY)[0] == codigo_esperado


def test_npm_la_severidad_la_da_la_advisory_no_el_paquete(tmp_path, capsys):
    # react-router-dom figura 'high' solo por heredar de react-router: la advisory es lo que cuenta.
    datos = _npm("moderate")
    datos["vulnerabilities"]["otro"] = {"severity": "high", "via": ["paq"]}
    informe = _escribir(tmp_path, "npm.json", datos)
    assert _correr(capsys, "--excepciones", _excepciones(tmp_path), "--npm", informe, "--hoy", HOY)[0] == 0


def test_excepcion_que_vence_hoy_todavia_vale_y_ayer_ya_no(tmp_path, capsys):
    informe = _escribir(tmp_path, "npm.json", _npm())
    borde = _excepciones(tmp_path, _exc(vence=HOY))
    assert _correr(capsys, "--excepciones", borde, "--npm", informe, "--hoy", HOY)[0] == 0
    ayer = _escribir(tmp_path, "ayer.json", {"excepciones": [_exc(vence="2026-12-17")]})
    codigo, out, _ = _correr(capsys, "--excepciones", ayer, "--npm", informe, "--hoy", HOY)
    assert codigo == 1 and "VENCIDA" in out and "BLOQUEA" in out


def test_excepcion_vencida_falla_aunque_ya_no_haya_hallazgos(tmp_path, capsys):
    exc = _excepciones(tmp_path, _exc(vence="2026-01-01"))
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--pip", informe, "--hoy", HOY)
    assert codigo == 1 and "VENCIDA" in out


def test_hallazgos_repetidos_en_el_mismo_informe_se_cuentan_una_vez(tmp_path):
    informe = _escribir(tmp_path, "pip.json", {"dependencies": _pip(_vuln(), _vuln())["dependencies"] * 2})
    assert len(aud.hallazgos_pip(informe)) == 1


def test_mismo_hallazgo_en_dos_informes_se_tolera_en_ambos(tmp_path, capsys):
    exc = _excepciones(tmp_path, _exc())
    a = _escribir(tmp_path, "a.json", _npm())
    b = _escribir(tmp_path, "b.json", _npm())
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--npm", a, "--npm", b, "--hoy", HOY)
    assert codigo == 0 and out.count("tolerado") == 2


def test_dependencia_sin_vulns_o_con_null_no_rompe(tmp_path):
    informe = _escribir(
        tmp_path,
        "pip.json",
        {"dependencies": [{"name": "x", "version": "1"}, {"name": "y", "version": "1", "vulns": None}, "raro"]},
    )
    assert aud.hallazgos_pip(informe) == []


# --- entradas inválidas: error de dominio con código, nunca traceback ----------------------------------------------


@pytest.mark.parametrize(
    "contenido,codigo_error",
    [
        ("", "entrada_vacia"),
        ("   \n", "entrada_vacia"),
        ("no es json", "json_invalido"),
        ("[]", "formato_inesperado"),
        ('{"error": {"code": "ENOAUDIT"}}', "formato_inesperado"),
        ('{"vulnerabilities": []}', "formato_inesperado"),
    ],
)
def test_informe_npm_roto_da_error_de_dominio(tmp_path, capsys, contenido, codigo_error):
    informe = _escribir(tmp_path, "npm.json", contenido)
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path), "--npm", informe, "--hoy", HOY)
    assert codigo == 2 and f"error[{codigo_error}]" in err


def test_informe_pip_sin_lista_de_dependencias_da_error(tmp_path, capsys):
    informe = _escribir(tmp_path, "pip.json", {"dependencies": "x"})
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path), "--pip", informe, "--hoy", HOY)
    assert codigo == 2 and "error[formato_inesperado]" in err


def test_vulnerabilidad_de_pip_sin_id_da_error(tmp_path, capsys):
    informe = _escribir(tmp_path, "pip.json", _pip({"aliases": []}))
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path), "--pip", informe, "--hoy", HOY)
    assert codigo == 2 and "error[formato_inesperado]" in err


def test_informe_inexistente_da_error(tmp_path, capsys):
    codigo, _, err = _correr(
        capsys, "--excepciones", _excepciones(tmp_path), "--pip", tmp_path / "no-existe.json", "--hoy", HOY
    )
    assert codigo == 2 and "error[entrada_ilegible]" in err


def test_archivo_de_excepciones_inexistente_da_error(tmp_path, capsys):
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, _, err = _correr(capsys, "--excepciones", tmp_path / "no.json", "--pip", informe, "--hoy", HOY)
    assert codigo == 2 and "error[entrada_ilegible]" in err


def test_sin_informes_da_error(tmp_path, capsys):
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path), "--hoy", HOY)
    assert codigo == 2 and "error[sin_informes]" in err


def test_fecha_de_referencia_invalida_da_error(tmp_path, capsys):
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path), "--pip", informe, "--hoy", "18/12/2026")
    assert codigo == 2 and "error[fecha_invalida]" in err


@pytest.mark.parametrize(
    "item,codigo_error",
    [
        ({"motivo": "x", "vence": "2027-01-01"}, "excepciones_invalidas"),
        ({"id": "  ", "motivo": "x", "vence": "2027-01-01"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "", "vence": "2027-01-01"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "   ", "vence": "2027-01-01"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "x"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "x", "vence": "mañana"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "x", "vence": "2027-02-30"}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "x", "vence": 20270101}, "excepciones_invalidas"),
        ({"id": "A", "motivo": "x", "vence": "2028-01-01"}, "excepciones_invalidas"),
        ("texto", "excepciones_invalidas"),
    ],
)
def test_excepcion_malformada_da_error(tmp_path, capsys, item, codigo_error):
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, _, err = _correr(capsys, "--excepciones", _excepciones(tmp_path, item), "--pip", informe, "--hoy", HOY)
    assert codigo == 2 and f"error[{codigo_error}]" in err


def test_excepcion_en_el_borde_del_horizonte_se_acepta(tmp_path):
    limite = dt.date.fromisoformat(HOY) + dt.timedelta(days=aud.HORIZONTE_MAXIMO_DIAS)
    exc = _excepciones(tmp_path, _exc(vence=limite.isoformat()))
    assert len(aud.cargar_excepciones(exc, dt.date.fromisoformat(HOY))) == 1


def test_excepciones_duplicadas_dan_error(tmp_path, capsys):
    informe = _escribir(tmp_path, "pip.json", _pip())
    exc = _excepciones(tmp_path, _exc("GHSA-x"), _exc("ghsa-X"))
    codigo, _, err = _correr(capsys, "--excepciones", exc, "--pip", informe, "--hoy", HOY)
    assert codigo == 2 and "error[excepciones_duplicadas]" in err


def test_excepciones_vacias_son_validas(tmp_path):
    assert aud.cargar_excepciones(_excepciones(tmp_path), dt.date.fromisoformat(HOY)) == []


# --- el archivo real y los workflows ------------------------------------------------------------------------------


def test_el_archivo_de_excepciones_del_repo_es_valido():
    excepciones = aud.cargar_excepciones(EXCEPCIONES, dt.date.fromisoformat(HOY))
    assert excepciones and all(e.motivo for e in excepciones)


def _workflow(nombre: str) -> dict:
    return yaml.safe_load((WORKFLOWS / nombre).read_text(encoding="utf-8"))


def _triggers(wf: dict) -> dict:
    # YAML 1.1 interpreta `on` como True.
    return wf.get("on") or wf.get(True)


@pytest.mark.parametrize("archivo", sorted(p.name for p in WORKFLOWS.glob("*.y*ml")))
def test_los_workflows_no_usan_pull_request_target_y_fijan_las_actions_por_sha(archivo):
    wf = _workflow(archivo)
    assert "pull_request_target" not in _triggers(wf)
    texto = (WORKFLOWS / archivo).read_text(encoding="utf-8")
    for usa in re.findall(r"^\s*-?\s*uses:\s*(\S+)", texto, flags=re.M):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", usa), f"{archivo}: {usa} no está fijada por SHA completo"


def test_la_auditoria_corre_en_prs_y_semanalmente_sin_secretos():
    wf = _workflow("auditoria-dependencias.yml")
    triggers = _triggers(wf)
    assert {"pull_request", "schedule", "workflow_dispatch"} <= set(triggers)
    assert wf["permissions"] == {"contents": "read"}
    assert "secrets." not in (WORKFLOWS / "auditoria-dependencias.yml").read_text(encoding="utf-8")


def test_scorecard_es_semanal_con_permisos_minimos():
    wf = _workflow("scorecard.yml")
    triggers = _triggers(wf)
    assert "schedule" in triggers and "pull_request" not in triggers
    assert wf["permissions"] == {"contents": "read"}
    assert wf["jobs"]["scorecard"]["permissions"] == {"contents": "read", "actions": "read"}
    texto = (WORKFLOWS / "scorecard.yml").read_text(encoding="utf-8")
    assert "secrets." not in texto and "publish_results: false" in texto


def test_el_ci_instala_los_frontends_sin_scripts_de_instalacion():
    texto = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    instalaciones = re.findall(r"^\s*npm ci\b.*$", texto, flags=re.M)
    assert instalaciones and all("--ignore-scripts" in linea for linea in instalaciones)


def test_ci_conserva_los_nombres_de_los_checks_requeridos():
    jobs = _workflow("ci.yml")["jobs"]
    nombres = {j["name"] for j in jobs.values()}
    for requerido in (
        "Detectar cambios",
        "Escaneo de secretos",
        "Tests Python (pytest)",
        "Tests de integración Python (Supabase local)",
        "Tests pgTAP de aislamiento (Supabase local)",
    ):
        assert requerido in nombres


def test_dependabot_tiene_cuarentena_de_siete_dias_en_todos_los_ecosistemas():
    config = yaml.safe_load((RAIZ / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert config["updates"]
    for entrada in config["updates"]:
        assert entrada["cooldown"]["default-days"] == 7, entrada["package-ecosystem"]


@pytest.mark.parametrize(
    "carpeta",
    ["apps/dashboard-frontend", "apps/admin-frontend", "apps/web-frontend", "platform/admin-frontend-template"],
)
def test_cada_frontend_declara_la_cuarentena_de_npm(carpeta):
    npmrc = (RAIZ / carpeta / ".npmrc").read_text(encoding="utf-8")
    assert re.search(r"^min-release-age=7$", npmrc, flags=re.M)


def test_main_sin_fecha_explicita_usa_el_reloj(tmp_path, capsys):
    exc = _excepciones(tmp_path)
    informe = _escribir(tmp_path, "pip.json", _pip())
    codigo, out, _ = _correr(capsys, "--excepciones", exc, "--pip", informe)
    assert codigo == 0 and "sin hallazgos bloqueantes" in out


@pytest.mark.parametrize(
    "carpeta",
    ["apps/dashboard-frontend", "apps/admin-frontend", "apps/web-frontend", "platform/admin-frontend-template"],
)
def test_solo_esbuild_y_fsevents_tienen_script_de_instalacion(carpeta):
    # Respalda el `npm ci --ignore-scripts` del CI: si aparece otro paquete con script, hay que revisarlo.
    lock = json.loads((RAIZ / carpeta / "package-lock.json").read_text(encoding="utf-8"))
    con_script = {ruta for ruta, p in lock["packages"].items() if p.get("hasInstallScript")}
    assert con_script <= {"node_modules/esbuild", "node_modules/fsevents"}
