#!/usr/bin/env bash
# Corre toda la suite de pytest repartida en varios procesos a la vez y falla si alguno falla.
# Cada proceso recolecta la suite entera y se queda con los archivos de su parte (`--parte`, en conftest.py).
# La salida de cada uno se muestra junta al terminar, así no se mezclan.
#
# Uso: bash .github/scripts/pytest-en-partes.sh PARTES [opciones de pytest]
set -uo pipefail

partes="$1"
shift
# Menor que el tope del trabajo del CI (lo que queda es para instalar y el lint): una prueba colgada se corta acá y se
# alcanza a mostrar lo que corrió. Holgado para un runner lento: la parte más larga ronda los 5 minutos.
tope="${TOPE_SEG:-500}"
salidas="$(mktemp -d)"
trap 'rm -rf "$salidas"' EXIT

pids=()
for parte in $(seq "$partes"); do
  # Sin la caché de pytest: los procesos la escribirían a la vez.
  timeout "$tope" pytest --parte "$parte/$partes" -p no:cacheprovider "$@" >"$salidas/$parte.txt" 2>&1 &
  pids+=("$!")
done

fallidas=""
for parte in $(seq "$partes"); do
  wait "${pids[parte - 1]}"
  codigo=$?
  echo "::group::pytest, parte $parte de $partes"
  cat "$salidas/$parte.txt"
  echo "::endgroup::"
  if [ "$codigo" -ne 0 ]; then
    fallidas="$fallidas parte $parte (código $codigo);"
  fi
done

if [ -n "$fallidas" ]; then
  echo "::error::Fallaron pruebas de Python:$fallidas abrí el grupo de esa parte (124: cortada a los $tope s)."
  exit 1
fi
