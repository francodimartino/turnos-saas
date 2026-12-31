#!/usr/bin/env python3
"""Decide si el informe de Semgrep bloquea el CI.

Bloquea todo hallazgo de seguridad de severidad alta (`ERROR`, `HIGH` o `CRITICAL`) que no esté aceptado, uno por
uno, en `.github/sast-excepciones.json`. Cada excepción identifica la regla, el archivo y el texto de la línea (no el
número, que se corre con cualquier cambio), cuántas veces aparece (`veces`, 1 si falta) y el motivo. No hay
exclusiones por carpeta ni por regla, y el análisis corre con `--disable-nosem`: un comentario en el código no acepta
nada.

Falla cerrado: un informe ausente, ilegible, sin archivos analizados (Python y TypeScript) o con errores del
analizador nunca se toma como "sin hallazgos".

Uso: analisis_estatico.py --informe semgrep.json --excepciones .github/sast-excepciones.json [--prefijo /src/]

Códigos de salida: 0 sin hallazgos nuevos; 1 hay hallazgos; 2 error de entrada (`error[<codigo>]: ...`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, NamedTuple

SEVERIDADES_ALTAS = {"ERROR", "HIGH", "CRITICAL"}
LARGO_MINIMO_DEL_MOTIVO = 30


class ErrorAnalisis(Exception):
    def __init__(self, codigo: str, detalle: str) -> None:
        super().__init__(detalle)
        self.codigo = codigo
        self.detalle = detalle


class Hallazgo(NamedTuple):
    regla: str
    archivo: str
    linea: str
    numero: int


def _leer_json(ruta: Path, codigo: str) -> Any:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ErrorAnalisis(codigo, f"{ruta}: {exc}") from exc


def _relativa(ruta: str, prefijo: str) -> str:
    return ruta.replace("\\", "/").removeprefix(prefijo)


def _texto(raiz: Path, archivo: str, desde: int, hasta: int) -> str:
    try:
        lineas = (raiz / archivo).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ErrorAnalisis("archivo_ilegible", f"{archivo}: {exc}") from exc
    return " ".join(linea.strip() for linea in lineas[desde - 1 : hasta])


def hallazgos_altos(informe: Any, raiz: Path, prefijo: str = "") -> list[Hallazgo]:
    """Los hallazgos de seguridad de severidad alta del informe; `ErrorAnalisis` si el informe no es confiable."""
    try:
        errores = [e for e in informe["errors"] if e.get("level") != "warn"]
        analizados = [str(p) for p in informe["paths"]["scanned"]]
        resultados = informe["results"]
        if errores:
            raise ErrorAnalisis("analizador_con_errores", "; ".join(str(e.get("message"))[:200] for e in errores[:5]))
        for sufijo in (".py", ".tsx"):
            if not any(p.endswith(sufijo) for p in analizados):
                raise ErrorAnalisis("analisis_vacio", f"no se analizó ningún archivo {sufijo}")
        altos = []
        for r in resultados:
            extra = r["extra"]
            if str(extra["severity"]).upper() not in SEVERIDADES_ALTAS:
                continue
            if extra.get("metadata", {}).get("category") != "security":
                continue
            archivo = _relativa(r["path"], prefijo)
            numero = r["start"]["line"]
            altos.append(Hallazgo(r["check_id"], archivo, _texto(raiz, archivo, numero, r["end"]["line"]), numero))
    except (KeyError, TypeError, AttributeError) as exc:
        raise ErrorAnalisis("informe_invalido", f"el informe no tiene la forma esperada: {exc!r}") from exc
    return altos


def aceptados(excepciones: Any) -> Counter[tuple[str, str, str]]:
    if not isinstance(excepciones, list):
        raise ErrorAnalisis("excepciones_invalidas", "el archivo de excepciones debe ser una lista")
    cupos: Counter[tuple[str, str, str]] = Counter()
    for i, e in enumerate(excepciones):
        if not isinstance(e, dict) or not all(
            isinstance(e.get(k), str) and e[k] for k in ("regla", "archivo", "linea")
        ):
            raise ErrorAnalisis("excepciones_invalidas", f"la excepción {i} necesita `regla`, `archivo` y `linea`")
        motivo = e.get("motivo")
        if not isinstance(motivo, str) or len(motivo.strip()) < LARGO_MINIMO_DEL_MOTIVO:
            raise ErrorAnalisis("excepciones_invalidas", f"la excepción {i} ({e['archivo']}) no explica el motivo")
        veces = e.get("veces", 1)
        if type(veces) is not int or veces < 1:
            raise ErrorAnalisis("excepciones_invalidas", f"la excepción {i}: `veces` debe ser un entero positivo")
        cupos[(e["regla"], e["archivo"], e["linea"])] += veces
    return cupos


def evaluar(altos: list[Hallazgo], cupos: Counter[tuple[str, str, str]]) -> tuple[list[Hallazgo], list[str]]:
    """Devuelve los hallazgos no aceptados y los archivos de las excepciones que sobran."""
    libres = Counter(cupos)
    nuevos = []
    for h in sorted(altos, key=lambda h: (h.archivo, h.numero)):
        clave = (h.regla, h.archivo, h.linea)
        if libres[clave] > 0:
            libres[clave] -= 1
        else:
            nuevos.append(h)
    return nuevos, sorted({archivo for (_, archivo, _), sobra in libres.items() if sobra > 0})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--informe", required=True, type=Path)
    ap.add_argument("--excepciones", required=True, type=Path)
    ap.add_argument("--raiz", default=Path(), type=Path)
    ap.add_argument("--prefijo", default="", help="ruta del repo tal como la ve el analizador")
    args = ap.parse_args(argv)
    try:
        cupos = aceptados(_leer_json(args.excepciones, "excepciones_invalidas"))
        altos = hallazgos_altos(_leer_json(args.informe, "informe_invalido"), args.raiz, args.prefijo)
    except ErrorAnalisis as exc:
        print(f"error[{exc.codigo}]: {exc.detalle}", file=sys.stderr)
        return 2
    nuevos, sobrantes = evaluar(altos, cupos)
    for archivo in sobrantes:
        print(f"::warning::Excepción sin hallazgo en {archivo}: quitala de {args.excepciones.as_posix()}.")
    for h in nuevos:
        print(f"::error file={h.archivo},line={h.numero}::{h.regla}")
        print(json.dumps({"regla": h.regla, "archivo": h.archivo, "linea": h.linea, "motivo": ""}, ensure_ascii=False))
    if nuevos:
        print(
            f"{len(nuevos)} hallazgo(s) de severidad alta sin aceptar. Corregí el código; si es un falso positivo, "
            f"agregá la entrada de arriba a {args.excepciones.as_posix()} con el motivo."
        )
        return 1
    print(f"Sin hallazgos nuevos de severidad alta ({len(altos)} aceptado(s) por escrito).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
