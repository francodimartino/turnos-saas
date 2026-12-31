import { useEffect, useRef, useState } from "react";

/**
 * Una sección con su lista y, en su lugar, el formulario de lo que se abrió. Cada fila y el botón de alta llevan
 * `data-fila`: al volver, el foco va a lo que abrió el formulario y, si ya no está, al título.
 */
export function useListaYFormulario() {
  const contenedor = useRef<HTMLDivElement>(null);
  const [abierto, setAbierto] = useState<string | null>(null);
  const [pedido, setPedido] = useState<{ destino: string } | null>(null);

  useEffect(() => {
    if (pedido === null) return;
    const caja = contenedor.current;
    (caja?.querySelector<HTMLElement>(pedido.destino) ?? caja?.querySelector<HTMLElement>("h1"))?.focus();
  }, [pedido]);

  return {
    contenedor,
    abierto,
    abrir: setAbierto,
    enfocar: (destino: string) => setPedido({ destino }),
    /** Cierra el formulario y lleva el foco a `destino` (por defecto, a lo que lo abrió). */
    volver(destino = `[data-fila="${abierto ?? ""}"]`) {
      setAbierto(null);
      setPedido({ destino });
    },
  };
}
