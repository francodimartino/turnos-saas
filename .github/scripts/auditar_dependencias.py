#!/usr/bin/env python3
"""Decide si la auditoría de dependencias deja pasar o bloquea un merge.

Lee los informes JSON de `pip-audit` y de `npm audit` y el archivo de
excepciones (`.github/auditoria-excepciones.json`). Solo usa la biblioteca
estándar y es compatible con Python 3.10.

Reglas:
  - pip-audit no informa severidad: toda vulnerabilidad cuenta como bloqueante.
  - npm audit: bloquean las advisories `high` y `critical`; las demás se
    informan pero no frenan.
  - Una excepción se identifica por el id de la advisory (GHSA, CVE, PYSEC...),
    lleva un motivo y una fecha de vencimiento (YYYY-MM-DD). Vencida deja de
    valer y además hace fallar la auditoría, para que no se acumulen.

Códigos de salida:
  0  nada bloqueante
  1  hay hallazgos sin excepción vigente, o excepciones vencidas
  2  error de entrada o de configuración (siempre con un código legible:
     `error[<codigo>]: ...`), nunca un traceback
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

SEVERIDADES_BLOQUEANTES = frozenset({"high", "critical"})
# Una excepción es una deuda con fecha: no se admiten vencimientos lejanos.
HORIZONTE_MAXIMO_DIAS = 90


class ErrorAuditoria(Exception):
    """Error de dominio de la auditoría, con un código estable."""

    def __init__(self, codigo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


class Excepcion:
    def __init__(self, id_: str, motivo: str, vence: dt.date) -> None:
        self.id = id_
        self.motivo = motivo
        self.vence = vence


def _leer_json(ruta: Path, que: str) -> Any:
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError as exc:
        raise ErrorAuditoria("entrada_ilegible", f"{que}: no se pudo leer {ruta} ({exc.strerror})") from exc
    if not texto.strip():
        raise ErrorAuditoria("entrada_vacia", f"{que}: {ruta} está vacío (¿falló la herramienta de auditoría?)")
    try:
        return json.loads(texto)
    except ValueError as exc:
        raise ErrorAuditoria("json_invalido", f"{que}: {ruta} no es JSON válido") from exc


def cargar_excepciones(ruta: Path, hoy: dt.date) -> list[Excepcion]:
    datos = _leer_json(ruta, "excepciones")
    if not isinstance(datos, dict) or not isinstance(datos.get("excepciones"), list):
        raise ErrorAuditoria("excepciones_invalidas", 'excepciones: se espera {"excepciones": [...]}')
    resultado: list[Excepcion] = []
    vistos: set[str] = set()
    for i, item in enumerate(datos["excepciones"], start=1):
        if not isinstance(item, dict):
            raise ErrorAuditoria("excepciones_invalidas", f"excepciones: el elemento {i} no es un objeto")
        id_ = item.get("id")
        motivo = item.get("motivo")
        vence_txt = item.get("vence")
        if not isinstance(id_, str) or not id_.strip():
            raise ErrorAuditoria("excepciones_invalidas", f"excepciones: el elemento {i} no tiene id")
        if not isinstance(motivo, str) or not motivo.strip():
            raise ErrorAuditoria("excepciones_invalidas", f"excepciones: {id_} no tiene motivo")
        if not isinstance(vence_txt, str):
            raise ErrorAuditoria("excepciones_invalidas", f"excepciones: {id_} no tiene vencimiento (YYYY-MM-DD)")
        try:
            vence = dt.date.fromisoformat(vence_txt)
        except ValueError as exc:
            raise ErrorAuditoria(
                "excepciones_invalidas", f"excepciones: el vencimiento de {id_} no es una fecha YYYY-MM-DD"
            ) from exc
        clave = id_.strip().upper()
        if clave in vistos:
            raise ErrorAuditoria("excepciones_duplicadas", f"excepciones: {id_} está repetido")
        vistos.add(clave)
        if (vence - hoy).days > HORIZONTE_MAXIMO_DIAS:
            raise ErrorAuditoria(
                "excepciones_invalidas",
                f"excepciones: {id_} vence a más de {HORIZONTE_MAXIMO_DIAS} días; renovala por tramos cortos",
            )
        resultado.append(Excepcion(clave, motivo.strip(), vence))
    return resultado


def hallazgos_pip(ruta: Path) -> list[dict[str, Any]]:
    """Cada vulnerabilidad de pip-audit, sin duplicados. `ids` incluye los alias."""
    datos = _leer_json(ruta, "pip-audit")
    if not isinstance(datos, dict) or not isinstance(datos.get("dependencies"), list):
        raise ErrorAuditoria("formato_inesperado", f"pip-audit: {ruta} no trae la lista 'dependencies'")
    encontrados: dict[tuple[str, str, str], dict[str, Any]] = {}
    for dep in datos["dependencies"]:
        if not isinstance(dep, dict):
            continue
        for vuln in dep.get("vulns") or []:
            if not isinstance(vuln, dict) or not isinstance(vuln.get("id"), str):
                raise ErrorAuditoria("formato_inesperado", f"pip-audit: vulnerabilidad sin id en {dep.get('name')}")
            ids = {vuln["id"].upper()} | {str(a).upper() for a in vuln.get("aliases") or []}
            clave = (str(dep.get("name")), str(dep.get("version")), vuln["id"].upper())
            encontrados[clave] = {
                "origen": "pip",
                "paquete": f"{dep.get('name')} {dep.get('version')}",
                "id": vuln["id"],
                "ids": ids,
                "severidad": "desconocida",
                "arreglo": ", ".join(vuln.get("fix_versions") or []) or "sin arreglo publicado",
            }
    return list(encontrados.values())


def _id_de_advisory(via: dict[str, Any]) -> str | None:
    url = via.get("url")
    if isinstance(url, str) and url.strip():
        return url.rstrip("/").rsplit("/", 1)[-1]
    fuente = via.get("source")
    return str(fuente) if fuente is not None else None


def hallazgos_npm(ruta: Path) -> list[dict[str, Any]]:
    """Advisories directas de npm audit. Los `via` que son texto son vulnerabilidades
    heredadas de otro paquete y ya aparecen en la entrada de ese paquete."""
    datos = _leer_json(ruta, "npm audit")
    if not isinstance(datos, dict) or "error" in datos or not isinstance(datos.get("vulnerabilities"), dict):
        raise ErrorAuditoria(
            "formato_inesperado", f"npm audit: {ruta} no trae 'vulnerabilities' (¿falló la consulta al registro?)"
        )
    etiqueta = ruta.stem
    encontrados: dict[tuple[str, str], dict[str, Any]] = {}
    for nombre, entrada in datos["vulnerabilities"].items():
        if not isinstance(entrada, dict):
            continue
        for via in entrada.get("via") or []:
            if not isinstance(via, dict):
                continue
            id_ = _id_de_advisory(via)
            if id_ is None:
                raise ErrorAuditoria("formato_inesperado", f"npm audit: advisory sin id en {nombre}")
            severidad = str(via.get("severity", "desconocida")).lower()
            encontrados[(nombre, id_.upper())] = {
                "origen": f"npm ({etiqueta})",
                "paquete": nombre,
                "id": id_,
                "ids": {id_.upper()},
                "severidad": severidad,
                "arreglo": str(via.get("range") or "ver advisory"),
            }
    return list(encontrados.values())


def evaluar(
    hallazgos: list[dict[str, Any]], excepciones: list[Excepcion], hoy: dt.date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Excepcion]]:
    """Devuelve (bloqueantes, tolerados, excepciones vencidas)."""
    vigentes = {e.id: e for e in excepciones if e.vence >= hoy}
    vencidas = [e for e in excepciones if e.vence < hoy]
    bloqueantes: list[dict[str, Any]] = []
    tolerados: list[dict[str, Any]] = []
    for h in hallazgos:
        if h["origen"] != "pip" and h["severidad"] not in SEVERIDADES_BLOQUEANTES:
            continue
        cubierta = next((vigentes[i] for i in sorted(h["ids"]) if i in vigentes), None)
        if cubierta is None:
            bloqueantes.append(h)
        else:
            tolerados.append({**h, "excepcion": cubierta})
    return bloqueantes, tolerados, vencidas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--excepciones", required=True, type=Path)
    ap.add_argument("--pip", action="append", default=[], type=Path, help="informe JSON de pip-audit")
    ap.add_argument("--npm", action="append", default=[], type=Path, help="informe JSON de npm audit")
    ap.add_argument("--hoy", help="fecha de referencia YYYY-MM-DD (para pruebas)")
    args = ap.parse_args(argv)
    # La salida lleva acentos: que no dependa de la codificación de la consola.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    try:
        try:
            hoy = dt.date.fromisoformat(args.hoy) if args.hoy else dt.datetime.now(dt.timezone.utc).date()  # noqa: UP017 (dt.UTC no existe en 3.10)
        except ValueError as exc:
            raise ErrorAuditoria("fecha_invalida", "--hoy debe ser YYYY-MM-DD") from exc
        if not args.pip and not args.npm:
            raise ErrorAuditoria("sin_informes", "no se indicó ningún informe (--pip / --npm)")
        excepciones = cargar_excepciones(args.excepciones, hoy)
        hallazgos: list[dict[str, Any]] = []
        for ruta in args.pip:
            hallazgos += hallazgos_pip(ruta)
        for ruta in args.npm:
            hallazgos += hallazgos_npm(ruta)
    except ErrorAuditoria as exc:
        print(f"error[{exc.codigo}]: {exc.mensaje}", file=sys.stderr)
        return 2

    bloqueantes, tolerados, vencidas = evaluar(hallazgos, excepciones, hoy)
    for t in tolerados:
        e = t["excepcion"]
        print(f"tolerado   {t['origen']}: {t['paquete']} {t['id']} hasta {e.vence}")
    for b in bloqueantes:
        print(f"BLOQUEA    {b['origen']}: {b['paquete']} {b['id']} [{b['severidad']}] arreglo: {b['arreglo']}")
    for e in vencidas:
        print(f"VENCIDA    excepción {e.id} venció el {e.vence}: renovala con motivo o quitala")
    if bloqueantes or vencidas:
        return 1
    print("Auditoría de dependencias: sin hallazgos bloqueantes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
