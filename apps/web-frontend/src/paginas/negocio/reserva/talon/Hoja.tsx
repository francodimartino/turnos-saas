import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import "./hoja.css";

interface Props {
  titulo: string;
  alCerrar: () => void;
  children: ReactNode;
}

const ENFOCABLES = 'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

/**
 * Hoja desde abajo en el celular y ventana centrada desde 768 px. Atrapa el foco, se cierra con Escape, con "Cerrar" o
 * tocando el velo, y devuelve el foco a lo que la abrió.
 */
export function Hoja({ titulo, alCerrar, children }: Props) {
  const id = useId();
  const caja = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const antes = document.activeElement as HTMLElement | null;
    // La opción elegida, si hay; si no, la hoja misma (el lector de pantalla anuncia el título).
    (caja.current?.querySelector<HTMLElement>('[aria-pressed="true"], input:checked') ?? caja.current)?.focus();
    return () => {
      if (antes?.isConnected) antes.focus();
    };
  }, []);

  // Si lo que tenía el foco desaparece con la hoja abierta (p. ej. "Reintentar"), el foco vuelve a la hoja.
  useEffect(() => {
    if (document.activeElement === document.body) caja.current?.focus();
  });

  const alPulsar = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      alCerrar();
      return;
    }
    if (e.key !== "Tab") return;
    const items = [...(caja.current?.querySelectorAll<HTMLElement>(ENFOCABLES) ?? [])];
    const primero = items[0];
    const ultimo = items.at(-1);
    if (primero === undefined || ultimo === undefined) {
      e.preventDefault();
    } else if (e.shiftKey && (document.activeElement === primero || document.activeElement === caja.current)) {
      e.preventDefault();
      ultimo.focus();
    } else if (!e.shiftKey && document.activeElement === ultimo) {
      e.preventDefault();
      primero.focus();
    }
  };

  return (
    <div
      className="cliente-velo"
      onClick={(e) => {
        if (e.target === e.currentTarget) alCerrar();
      }}
    >
      <div ref={caja} className="cliente-hoja" role="dialog" aria-modal="true" aria-labelledby={id} tabIndex={-1} onKeyDown={alPulsar}>
        <h2 id={id} className="cliente-hoja-titulo">
          {titulo}
        </h2>
        {children}
        <button type="button" className="cliente-hoja-cerrar" onClick={alCerrar}>
          Cerrar
        </button>
      </div>
    </div>
  );
}
