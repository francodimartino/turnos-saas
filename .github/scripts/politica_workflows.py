#!/usr/bin/env python3
"""Revisa que los workflows de GitHub Actions cumplan la política de seguridad.

Reglas:
  - Ningún workflow usa el trigger `pull_request_target`: corre con los secretos
    del repo base sobre código de la PR, el vector clásico de robo de secretos.
  - Los secrets `BACKUP_*` (credenciales del backup) solo los lee un job que declara
    `environment: backup` (el environment limita las ramas que pueden usarlos) y solo desde
    `backup.yml`: ningún otro workflow puede mencionarlos.
  - Cada workflow declara `permissions` de nivel superior y son de solo lectura
    (`read-all`, `{}` o solo valores `read`/`none`). Un job que necesite más lo
    pide explícitamente en su propio bloque.
  - Ningún paso interpola `${{ ... }}` dentro de `run:`: el valor se pegaría como código del script. Se pasa por `env:`.

Uso: politica_workflows.py <archivo-o-directorio> [...]

Códigos de salida:
  0  todo cumple
  1  hay violaciones
  2  error de entrada (siempre `error[<codigo>]: ...`), nunca un traceback

Requiere PyYAML. Compatible con Python 3.10.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import NamedTuple

import yaml

PERMISOS_SEGUROS = {"read", "none"}
ARCHIVO_DEL_BACKUP = "backup.yml"
ENVIRONMENT_DEL_BACKUP = "backup"
# Cualquier forma de llegar a los secrets del backup: `secrets.BACKUP_X`, `secrets['BACKUP_X']`,
# `secrets["BACKUP_X"]`, `toJSON(secrets)` (los vuelca todos) y `secrets: inherit` (los pasa a otro workflow).
_SECRET_DEL_BACKUP = re.compile(
    r"""secrets\s*\.\s*BACKUP_|secrets\s*\[\s*['"]BACKUP_|toJSON\(\s*secrets\s*\)|\bsecrets\s*:\s*inherit\b""",
    re.IGNORECASE,
)


class ErrorPolitica(Exception):
    def __init__(self, codigo: str, detalle: str) -> None:
        super().__init__(detalle)
        self.codigo = codigo
        self.detalle = detalle


class Violacion(NamedTuple):
    codigo: str
    detalle: str


def _triggers(wf: dict) -> set[str]:
    # YAML 1.1 interpreta la clave `on` como True.
    on = wf.get("on", wf.get(True))
    if on is None:
        raise ErrorPolitica("workflow_sin_trigger", "el workflow no declara `on`")
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {str(x) for x in on}
    if isinstance(on, dict):
        return {str(k) for k in on}
    raise ErrorPolitica("workflow_invalido", "`on` tiene un formato no soportado")


def _nombre_environment(job: object) -> str | None:
    if not isinstance(job, dict):
        return None
    entorno = job.get("environment")
    if isinstance(entorno, dict):
        entorno = entorno.get("name")
    return str(entorno) if entorno is not None else None


def _violaciones_del_backup(wf: dict, texto: str, nombre_archivo: str | None) -> list[Violacion]:
    if not _SECRET_DEL_BACKUP.search(texto):
        return []
    if nombre_archivo is not None and nombre_archivo != ARCHIVO_DEL_BACKUP:
        return [Violacion("secret_de_backup_ajeno", f"solo {ARCHIVO_DEL_BACKUP} puede usar secrets.BACKUP_*")]
    violaciones: list[Violacion] = []
    if _SECRET_DEL_BACKUP.search(yaml.safe_dump({k: v for k, v in wf.items() if k != "jobs"})):
        violaciones.append(
            Violacion("secret_de_backup_fuera_de_un_job", "los secrets del backup no pueden ir a nivel de workflow")
        )
    jobs = wf.get("jobs")
    for nombre, job in (jobs if isinstance(jobs, dict) else {}).items():
        if _SECRET_DEL_BACKUP.search(yaml.safe_dump(job)) and _nombre_environment(job) != ENVIRONMENT_DEL_BACKUP:
            violaciones.append(
                Violacion(
                    "secret_de_backup_sin_environment",
                    f"el job `{nombre}` usa secrets.BACKUP_* sin `environment: {ENVIRONMENT_DEL_BACKUP}`",
                )
            )
    return violaciones


def _violaciones_de_interpolacion(wf: dict) -> list[Violacion]:
    jobs = wf.get("jobs")
    violaciones = []
    for nombre, job in (jobs if isinstance(jobs, dict) else {}).items():
        pasos = job.get("steps") if isinstance(job, dict) else None
        for paso in pasos if isinstance(pasos, list) else []:
            if isinstance(paso, dict) and "${{" in str(paso.get("run", "")):
                detalle = f"el job `{nombre}` interpola `${{{{ }}}}` dentro de `run:`; pasalo por `env:`"
                violaciones.append(Violacion("interpolacion_en_run", detalle))
    return violaciones


def revisar(texto: str, nombre_archivo: str | None = None) -> list[Violacion]:
    """Devuelve las violaciones de un workflow; levanta `ErrorPolitica` si no se puede interpretar.

    `nombre_archivo` (solo el nombre, sin carpeta) habilita la regla de que los secrets del backup
    no aparezcan fuera de `backup.yml`."""
    if not texto.strip():
        raise ErrorPolitica("workflow_vacio", "el workflow está vacío")
    try:
        wf = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise ErrorPolitica("workflow_invalido", f"YAML inválido: {exc}") from exc
    if not isinstance(wf, dict):
        raise ErrorPolitica("workflow_invalido", "el workflow no es un mapa YAML")

    violaciones: list[Violacion] = []
    if "pull_request_target" in _triggers(wf):
        violaciones.append(Violacion("pull_request_target", "usa el trigger pull_request_target"))

    if "permissions" not in wf:
        violaciones.append(Violacion("permisos_ausentes", "falta `permissions` de nivel superior"))
    else:
        permisos = wf["permissions"]
        if permisos is None or permisos == "read-all":
            pass
        elif isinstance(permisos, dict):
            if any(str(v) not in PERMISOS_SEGUROS for v in permisos.values()):
                violaciones.append(
                    Violacion("permisos_de_escritura", "`permissions` por defecto no es de solo lectura")
                )
        else:
            violaciones.append(Violacion("permisos_de_escritura", f"`permissions: {permisos}` no es de solo lectura"))
    violaciones.extend(_violaciones_de_interpolacion(wf))
    violaciones.extend(_violaciones_del_backup(wf, texto, nombre_archivo))
    return violaciones


def _archivos(rutas: list[str]) -> list[Path]:
    archivos: list[Path] = []
    for ruta in rutas:
        p = Path(ruta)
        if p.is_dir():
            encontrados = sorted([*p.glob("*.yml"), *p.glob("*.yaml")])
            if not encontrados:
                raise ErrorPolitica("sin_workflows", f"{ruta} no tiene workflows")
            archivos.extend(encontrados)
        else:
            archivos.append(p)
    return archivos


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if not args:
            raise ErrorPolitica("sin_argumentos", "indicá al menos un archivo o directorio de workflows")
        hubo_violaciones = False
        for archivo in _archivos(args):
            try:
                texto = archivo.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise ErrorPolitica("archivo_ilegible", f"{archivo}: {exc}") from exc
            try:
                violaciones = revisar(texto, archivo.name)
            except ErrorPolitica as exc:
                raise ErrorPolitica(exc.codigo, f"{archivo}: {exc.detalle}") from exc
            for v in violaciones:
                print(f"{archivo}: {v.codigo}: {v.detalle}", file=sys.stderr)
                hubo_violaciones = True
        return 1 if hubo_violaciones else 0
    except ErrorPolitica as exc:
        print(f"error[{exc.codigo}]: {exc.detalle}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
