import { useEffect, useRef, useState, type RefObject } from "react";

/** El primer campo con error y, si no hay ninguno, el mensaje con el resultado. */
const DESTINO = '[aria-invalid="true"], [data-resultado]';

/**
 * Lleva el foco a un destino estable después de una acción: el primer campo con error, el mensaje de resultado o lo
 * que pida `selector`. Solo se mueve cuando se llama a la función devuelta: escribir o volver a dibujar la pantalla
 * nunca le roba el foco a nadie.
 */
export function useFocoEnError<T extends HTMLElement>(): [RefObject<T | null>, (selector?: string) => void] {
  const contenedor = useRef<T>(null);
  const [pedido, setPedido] = useState({ veces: 0, selector: DESTINO });
  useEffect(() => {
    if (pedido.veces > 0) contenedor.current?.querySelector<HTMLElement>(pedido.selector)?.focus();
  }, [pedido]);
  return [contenedor, (selector = DESTINO) => setPedido((p) => ({ veces: p.veces + 1, selector }))];
}
