import { useEffect, useId, useRef, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";

const FOCALIZABLES = "button:not([disabled]), input:not([disabled]), textarea:not([disabled]), [href]";

/**
 * Hoja de confirmación: desde abajo en el celular y ventana centrada en pantallas anchas. Se cierra con Escape, con
 * «Volver» o tocando el velo (no mientras `ocupada`), y el foco vuelve a lo que la abrió.
 */
export function Hoja({
  titulo,
  ocupada = false,
  alCerrar,
  children,
}: {
  titulo: ReactNode;
  ocupada?: boolean;
  alCerrar: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const caja = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const previo = document.activeElement;
    (caja.current?.querySelector<HTMLElement>("input, textarea") ?? caja.current)?.focus();
    return () => {
      // Si lo que la abrió ya no está (la acción cambió los botones), el foco va al contenido.
      const destino = previo instanceof HTMLElement && previo.isConnected ? previo : document.getElementById("contenido");
      destino?.focus();
    };
  }, []);

  function alTeclear(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.stopPropagation();
      if (!ocupada) alCerrar();
      return;
    }
    if (e.key !== "Tab" || !caja.current) return;
    const items = Array.from(caja.current.querySelectorAll<HTMLElement>(FOCALIZABLES));
    const primero = items[0];
    const ultimo = items[items.length - 1];
    if (!primero || !ultimo) return;
    if (e.shiftKey && (document.activeElement === primero || document.activeElement === caja.current)) {
      e.preventDefault();
      ultimo.focus();
    } else if (!e.shiftKey && document.activeElement === ultimo) {
      e.preventDefault();
      primero.focus();
    }
  }

  function alTocarElVelo(e: MouseEvent<HTMLDivElement>) {
    if (e.target === e.currentTarget && !ocupada) alCerrar();
  }

  return (
    <div className="dialogo-fondo" onClick={alTocarElVelo}>
      <div
        ref={caja}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={id}
        className="dialogo hoja"
        tabIndex={-1}
        onKeyDown={alTeclear}
      >
        <h2 id={id}>{titulo}</h2>
        {children}
      </div>
    </div>
  );
}
