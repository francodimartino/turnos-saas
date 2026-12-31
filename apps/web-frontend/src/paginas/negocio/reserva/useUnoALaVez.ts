import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Un solo pedido a la vez: el segundo toque llega antes de que el botón se deshabilite y no hace nada. La señal se cancela
 * al desmontar, así una respuesta tardía no toca una pantalla que ya no está.
 */
export function useUnoALaVez() {
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  const ejecutar = useCallback(async (tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setEnviando(true);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setEnviando(false);
    }
  }, []);

  return { enviando, ejecutar };
}
