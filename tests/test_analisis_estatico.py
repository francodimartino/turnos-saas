"""Qué bloquea el análisis estático de seguridad del CI (`.github/scripts/analisis_estatico.py`) y cómo está fijado."""

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / ".github" / "scripts" / "analisis_estatico.py"
_spec = importlib.util.spec_from_file_location("analisis_estatico", SCRIPT)
assert _spec is not None and _spec.loader is not None
analisis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(analisis)

REGLA = "python.lang.security.regla-de-prueba"
LINEA = "ejecutar(entrada)"
MOTIVO = "Falso positivo: la entrada es una constante del propio módulo."


def _hallazgo(linea: int = 1, severidad: str = "ERROR", categoria: str = "security", ruta: str = "/src/a.py") -> dict:
    return {
        "check_id": REGLA,
        "path": ruta,
        "start": {"line": linea},
        "end": {"line": linea},
        "extra": {"severity": severidad, "metadata": {"category": categoria}},
    }


def _informe(*hallazgos: dict, errores: list | None = None, analizados: list | None = None) -> dict:
    return {
        "results": list(hallazgos),
        "errors": errores or [],
        "paths": {"scanned": ["/src/a.py", "/src/b.tsx"] if analizados is None else analizados},
    }


def _correr(tmp_path: Path, informe: object, excepciones: object, codigo: str = f"    {LINEA}\n") -> int:
    (tmp_path / "a.py").write_text(codigo, encoding="utf-8")
    (tmp_path / "informe.json").write_text(json.dumps(informe), encoding="utf-8")
    (tmp_path / "excepciones.json").write_text(json.dumps(excepciones), encoding="utf-8")
    return analisis.main(
        [
            "--informe",
            str(tmp_path / "informe.json"),
            "--excepciones",
            str(tmp_path / "excepciones.json"),
            "--raiz",
            str(tmp_path),
            "--prefijo",
            "/src/",
        ]
    )


def _excepcion(**cambios: object) -> dict:
    return {"regla": REGLA, "archivo": "a.py", "linea": LINEA, "motivo": MOTIVO, **cambios}


@pytest.mark.parametrize("severidad", ["ERROR", "HIGH", "CRITICAL"])
def test_un_hallazgo_alto_nuevo_falla(tmp_path, severidad):
    assert _correr(tmp_path, _informe(_hallazgo(severidad=severidad)), []) == 1


@pytest.mark.parametrize("cambios", [{"severidad": "WARNING"}, {"categoria": "best-practice"}])
def test_lo_que_no_es_de_seguridad_alta_no_bloquea(tmp_path, cambios):
    assert _correr(tmp_path, _informe(_hallazgo(**cambios)), []) == 0


def test_una_excepcion_escrita_acepta_ese_hallazgo_aunque_cambie_de_numero_de_linea(tmp_path):
    codigo = f"# una línea nueva arriba\n    {LINEA}\n"
    assert _correr(tmp_path, _informe(_hallazgo(linea=2)), [_excepcion()], codigo) == 0


def test_la_excepcion_no_cubre_una_segunda_aparicion_ni_otra_linea(tmp_path):
    codigo = f"{LINEA}\n{LINEA}\n"
    informe = _informe(_hallazgo(1), _hallazgo(2))
    assert _correr(tmp_path, informe, [_excepcion()], codigo) == 1
    assert _correr(tmp_path, informe, [_excepcion(veces=2)], codigo) == 0
    assert _correr(tmp_path, _informe(_hallazgo()), [_excepcion()], "ejecutar(otra_cosa)\n") == 1


@pytest.mark.parametrize(
    "excepciones",
    [{}, [_excepcion(motivo="ok")], [_excepcion(archivo="")], [_excepcion(veces=0)], [{"regla": REGLA}]],
)
def test_una_excepcion_sin_motivo_o_mal_formada_es_un_error(tmp_path, excepciones):
    assert _correr(tmp_path, _informe(), excepciones) == 2


@pytest.mark.parametrize(
    "informe",
    [
        {},
        _informe(analizados=[]),
        _informe(analizados=["/src/a.py"]),
        _informe(errores=[{"level": "error", "message": "no cargaron las reglas"}]),
        _informe({"check_id": REGLA}),
    ],
)
def test_un_informe_que_no_prueba_que_se_analizo_no_pasa(tmp_path, informe):
    assert _correr(tmp_path, informe, []) == 2


def test_un_aviso_del_analizador_no_invalida_el_informe(tmp_path):
    assert _correr(tmp_path, _informe(errores=[{"level": "warn", "message": "parseo parcial"}]), []) == 0


def test_las_excepciones_del_repo_son_validas_y_siguen_apuntando_a_codigo_que_existe():
    excepciones = json.loads((RAIZ / ".github" / "sast-excepciones.json").read_text(encoding="utf-8"))
    analisis.aceptados(excepciones)
    for e in excepciones:
        lineas = [li.strip() for li in (RAIZ / e["archivo"]).read_text(encoding="utf-8").splitlines()]
        texto = " ".join(lineas)
        assert texto.count(e["linea"]) >= e.get("veces", 1), f"{e['archivo']}: ya no existe `{e['linea']}`"


def test_el_ci_fija_la_herramienta_y_las_reglas_y_no_deja_aceptar_con_comentarios():
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    job = ci["jobs"]["analisis-estatico"]
    assert re.fullmatch(r"semgrep/semgrep@sha256:[0-9a-f]{64}", job["env"]["SEMGREP_IMAGEN"])
    assert re.fullmatch(r"[0-9a-f]{40}", job["env"]["REGLAS_COMMIT"])
    pasos = "\n".join(p.get("run", "") for p in job["steps"])
    for fragmento in ("--disable-nosem", "--network none", "--config python", "--config typescript"):
        assert fragmento in pasos
    assert "analisis_estatico.py" in pasos
    assert "needs" not in job and "if" not in job, "corre en todas las PR, en paralelo"


def test_el_ci_genera_el_sbom_de_python_y_de_los_tres_frontends():
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    pasos = ci["jobs"]["sbom"]["steps"]
    script = "\n".join(p.get("run", "") for p in pasos)
    for nombre in ("cyclonedx-py requirements", "npm sbom", "dashboard-frontend", "admin-frontend", "web-frontend"):
        assert nombre in script
    assert any(str(p.get("uses", "")).startswith("actions/upload-artifact@") for p in pasos)
