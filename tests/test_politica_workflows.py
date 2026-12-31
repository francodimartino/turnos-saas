"""Política de los workflows: ni `pull_request_target` ni permisos de escritura por defecto.

El revisor (`.github/scripts/politica_workflows.py`) se carga desde su ruta. Una entrada inválida termina siempre en un
error de dominio con su código, nunca en un traceback.
"""

import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / ".github" / "scripts" / "politica_workflows.py"
WORKFLOWS = RAIZ / ".github" / "workflows"

_spec = importlib.util.spec_from_file_location("politica_workflows", SCRIPT)
assert _spec is not None and _spec.loader is not None
pol = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pol)

BASE = "permissions:\n  contents: read\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n"


def _wf(on: str, resto: str = BASE) -> str:
    return f"name: x\n{on}\n{resto}"


def _codigos(texto: str) -> list[str]:
    return [v.codigo for v in pol.revisar(texto)]


def test_un_workflow_sano_no_tiene_violaciones():
    assert _codigos(_wf("on:\n  pull_request:\n  push:\n    branches: [main]")) == []


@pytest.mark.parametrize(
    "on",
    [
        "on:\n  pull_request_target:\n    types: [opened]",
        "on: pull_request_target",
        "on: [push, pull_request_target]",
        "on:\n  push:\n  pull_request_target:",
        '"on": pull_request_target',
    ],
)
def test_detecta_pull_request_target_en_cualquier_forma_del_trigger(on):
    assert "pull_request_target" in _codigos(_wf(on))


def test_pull_request_comun_no_se_confunde_con_pull_request_target():
    assert _codigos(_wf("on: pull_request")) == []


def test_exige_permissions_de_nivel_superior():
    assert _codigos(_wf("on: push", "jobs:\n  a:\n    runs-on: x\n    steps: []\n")) == ["permisos_ausentes"]


@pytest.mark.parametrize(
    "permisos",
    ["permissions:\n  contents: write", "permissions: write-all", "permissions:\n  contents: read\n  issues: write"],
)
def test_rechaza_permisos_de_escritura_por_defecto(permisos):
    assert _codigos(_wf("on: push", permisos + "\njobs: {}\n")) == ["permisos_de_escritura"]


@pytest.mark.parametrize("permisos", ["permissions: read-all", "permissions: {}", "permissions:\n  contents: none"])
def test_acepta_permisos_de_solo_lectura_o_vacios(permisos):
    assert _codigos(_wf("on: push", permisos + "\njobs: {}\n")) == []


def test_junta_varias_violaciones():
    assert sorted(_codigos(_wf("on: pull_request_target", "permissions: write-all\njobs: {}\n"))) == [
        "permisos_de_escritura",
        "pull_request_target",
    ]


@pytest.mark.parametrize("texto", ["", "   \n", "- a\n- b\n", "solo texto", "a: [1, 2\n"])
def test_entradas_invalidas_dan_error_de_dominio(texto):
    with pytest.raises(pol.ErrorPolitica) as exc:
        pol.revisar(texto)
    assert exc.value.codigo in {"workflow_vacio", "workflow_invalido"}


def test_sin_trigger_es_un_error_de_dominio():
    with pytest.raises(pol.ErrorPolitica) as exc:
        pol.revisar("permissions: read-all\njobs: {}\n")
    assert exc.value.codigo == "workflow_sin_trigger"


def test_revisar_es_idempotente():
    texto = _wf("on: pull_request_target")
    assert pol.revisar(texto) == pol.revisar(texto)


def test_la_cli_falla_con_un_fixture_malo_y_pasa_con_uno_bueno(tmp_path, capsys):
    malo = tmp_path / "malo.yml"
    malo.write_text(_wf("on: pull_request_target"), encoding="utf-8")
    bueno = tmp_path / "bueno.yml"
    bueno.write_text(_wf("on: push"), encoding="utf-8")
    assert pol.main([str(bueno)]) == 0
    assert pol.main([str(bueno), str(malo)]) == 1
    assert "pull_request_target" in capsys.readouterr().err
    assert pol.main([str(tmp_path / "no-existe.yml")]) == 2
    assert "error[archivo_ilegible]" in capsys.readouterr().err
    assert pol.main([]) == 2


def test_la_cli_no_encuentra_workflows_en_un_directorio_vacio(tmp_path, capsys):
    assert pol.main([str(tmp_path)]) == 2
    assert "error[sin_workflows]" in capsys.readouterr().err


def test_los_workflows_del_repo_cumplen_la_politica():
    archivos = sorted(WORKFLOWS.glob("*.y*ml"))
    assert archivos
    for archivo in archivos:
        assert pol.revisar(archivo.read_text(encoding="utf-8")) == [], archivo.name


def test_el_ci_corre_la_politica():
    assert "politica_workflows.py" in (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")


def test_el_procedimiento_de_rollback_esta_documentado():
    texto = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    for clave in ("Render", "Vercel", "Rollback", "Registro de deploys"):
        assert clave in texto


# --- Secrets del backup: solo en backup.yml y con el environment protegido ---

_JOB_BACKUP = (
    "permissions:\n  contents: read\njobs:\n  b:\n    runs-on: ubuntu-latest\n{entorno}"
    "    steps:\n      - run: echo\n        env:\n          X: ${{{{ secrets.BACKUP_DATABASE_URL }}}}\n"
)


def _backup(entorno: str) -> str:
    return _wf("on: workflow_dispatch", _JOB_BACKUP.format(entorno=entorno))


def test_el_secret_del_backup_sin_environment_se_rechaza():
    codigos = [v.codigo for v in pol.revisar(_backup(""), "backup.yml")]
    assert codigos == ["secret_de_backup_sin_environment"]


def test_el_secret_del_backup_con_otro_environment_se_rechaza():
    codigos = [v.codigo for v in pol.revisar(_backup("    environment: produccion\n"), "backup.yml")]
    assert codigos == ["secret_de_backup_sin_environment"]


@pytest.mark.parametrize("entorno", ["    environment: backup\n", "    environment:\n      name: backup\n"])
def test_el_secret_del_backup_con_su_environment_pasa(entorno):
    assert pol.revisar(_backup(entorno), "backup.yml") == []


def test_otro_workflow_no_puede_mencionar_los_secrets_del_backup():
    codigos = [v.codigo for v in pol.revisar(_backup("    environment: backup\n"), "ci.yml")]
    assert codigos == ["secret_de_backup_ajeno"]


@pytest.mark.parametrize(
    "expresion",
    [
        "${{ secrets['BACKUP_DATABASE_URL'] }}",
        '${{ secrets["BACKUP_BUCKET"] }}',
        "${{ secrets . BACKUP_BUCKET }}",
        "${{ toJSON(secrets) }}",
    ],
)
def test_otras_formas_de_leer_los_secrets_del_backup_tambien_se_rechazan(expresion):
    texto = _backup("").replace("${{ secrets.BACKUP_DATABASE_URL }}", expresion)
    assert [v.codigo for v in pol.revisar(texto, "backup.yml")] == ["secret_de_backup_sin_environment"]
    assert [v.codigo for v in pol.revisar(texto, "ci.yml")] == ["secret_de_backup_ajeno"]


def test_secrets_inherit_en_otro_workflow_se_rechaza():
    texto = _wf(
        "on: workflow_dispatch",
        "permissions:\n  contents: read\njobs:\n  llamar:\n"
        "    uses: ./.github/workflows/backup.yml\n    secrets: inherit\n",
    )
    assert [v.codigo for v in pol.revisar(texto, "ci.yml")] == ["secret_de_backup_ajeno"]


def test_un_env_de_nivel_de_workflow_con_secrets_del_backup_se_rechaza():
    texto = (
        "name: x\non: workflow_dispatch\npermissions:\n  contents: read\n"
        "env:\n  URL: ${{ secrets.BACKUP_DATABASE_URL }}\n"
        "jobs:\n  b:\n    runs-on: ubuntu-latest\n    environment: backup\n    steps:\n      - run: echo\n"
    )
    assert [v.codigo for v in pol.revisar(texto, "backup.yml")] == ["secret_de_backup_fuera_de_un_job"]


def test_un_workflow_sin_secrets_del_backup_pasa_aunque_use_otros_secrets():
    texto = _wf("on: push", BASE.replace("- run: echo", "- run: echo\n        env:\n          X: ${{ secrets.OTRO }}"))
    assert pol.revisar(texto, "ci.yml") == []


def test_interpolar_en_un_run_se_rechaza_y_por_env_no():
    paso = "permissions:\n  contents: read\njobs:\n  a:\n    runs-on: x\n    steps:\n"
    malo = paso + "      - run: echo ${{ github.base_ref }}\n"
    bueno = paso + '      - env:\n          B: ${{ github.base_ref }}\n        run: echo "$B"\n'
    assert _codigos(_wf("on: push", malo)) == ["interpolacion_en_run"]
    assert _codigos(_wf("on: push", bueno)) == []
