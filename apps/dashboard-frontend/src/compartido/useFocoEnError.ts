import { useEffect, useRef, useState, type RefObject } from "react";

/**
 * Lleva el foco al primer campo con error después de un envío. Solo se mueve cuando se llama a la función devuelta:
 * escribir o volver a dibujar la pantalla nunca le roba el foco a nadie.
 */
export function useFocoEnError<T extends HTMLElement>(): [RefObject<T | null>, () => void] {
  const contenedor = useRef<T>(null);
  const [pedido, setPedido] = useState(0);
  useEffect(() => {
    if (pedido > 0) contenedor.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [pedido]);
  return [contenedor, () => setPedido((n) => n + 1)];
}
