import { createContext, useContext, useLayoutEffect, useRef, type RefObject } from "react";

/** Anota en la hoja un paso abierto (una confirmación) y devuelve cómo sacarlo. */
export const ContextoPasoDeHoja = createContext<((volver: RefObject<() => void>) => () => void) | null>(null);

/**
 * Mientras `abierto`, la hoja que contiene a quien llama esconde su "Cerrar": la salida es el "Volver" del paso, que
 * es también lo que hacen Escape y tocar el velo. Fuera de una hoja no hace nada.
 */
export function usePasoDeHoja(abierto: boolean, volver: () => void): void {
  const anotar = useContext(ContextoPasoDeHoja);
  const actual = useRef(volver);
  useLayoutEffect(() => {
    actual.current = volver;
  });
  useLayoutEffect(() => (abierto ? anotar?.(actual) : undefined), [abierto, anotar]);
}
