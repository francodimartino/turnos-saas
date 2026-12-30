import { useEffect, useRef } from "react";

/** Con errores nuevos, el foco va al primer campo marcado como inválido (su mensaje está asociado al campo). */
export function useFocoEnElError<T extends HTMLElement>(errores: unknown) {
  const formulario = useRef<T>(null);
  useEffect(() => {
    formulario.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [errores]);
  return formulario;
}
