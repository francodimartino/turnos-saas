import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const FOCALIZABLES =
  'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

interface Props {
  /** Título visible y nombre del diálogo. */
  titulo: string;
  alCerrar: () => void;
  textoCerrar?: string;
  /** Con un pedido en curso no se cierra: la respuesta tiene que verse en la hoja. */
  bloqueada?: boolean;
  children: ReactNode;
}

/** ¿Hay otro diálogo encima (el que pide confirmar la identidad)? Ese maneja su propio foco y teclado. */
function hayOtroDialogo(caja: HTMLElement): boolean {
  return [...document.querySelectorAll('[role="dialog"]')].some((d) => d !== caja);
}

/**
 * Hoja de Clientes: sube desde abajo en el celular y es una ventana de 480 px desde 768. Atrapa el foco, se cierra con
 * Escape, con su botón o tocando el velo, y devuelve el foco a lo que la abrió; si eso ya no existe, a
 * `[data-foco-de-respaldo]`.
 */
export function HojaCliente({ titulo, alCerrar, textoCerrar = "Volver", bloqueada = false, children }: Props) {
  const idTitulo = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [origen] = useState(() => document.activeElement);
  const cerrar = useRef(alCerrar);
  useLayoutEffect(() => {
    cerrar.current = bloqueada ? () => undefined : alCerrar;
  });

  useEffect(() => {
    const desplazamiento = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.focus();

    function alTeclear(e: KeyboardEvent) {
      const caja = panel.current;
      if (!caja || hayOtroDialogo(caja)) return;
      if (e.key === "Escape") {
        e.preventDefault();
        cerrar.current();
        return;
      }
      if (e.key !== "Tab") return;
      const items = [...caja.querySelectorAll<HTMLElement>(FOCALIZABLES)];
      const primero = items[0];
      const ultimo = items[items.length - 1];
      if (!primero || !ultimo) return;
      const actual = document.activeElement;
      const afuera = !caja.contains(actual);
      if (e.shiftKey && (actual === primero || actual === caja || afuera)) {
        e.preventDefault();
        ultimo.focus();
      } else if (!e.shiftKey && (actual === ultimo || afuera)) {
        e.preventDefault();
        primero.focus();
      }
    }
    document.addEventListener("keydown", alTeclear);
    return () => {
      document.removeEventListener("keydown", alTeclear);
      document.body.style.overflow = desplazamiento;
      if (origen instanceof HTMLElement && origen.isConnected && origen !== document.body) origen.focus();
      else document.querySelector<HTMLElement>("[data-foco-de-respaldo]")?.focus();
    };
  }, [origen]);

  // Si lo que tenía el foco desapareció o quedó deshabilitado, el foco vuelve a la hoja y no a la página.
  useLayoutEffect(() => {
    const caja = panel.current;
    if (!caja || hayOtroDialogo(caja)) return;
    const actual = document.activeElement;
    if (actual === document.body || (actual !== null && caja.contains(actual) && actual.matches(":disabled"))) {
      caja.focus();
    }
  });

  return createPortal(
    <div
      className="clientes-velo"
      onMouseDown={(e) => {
        if (e.target !== e.currentTarget) return;
        // Sin esto el navegador manda el foco a la página después de devolverlo a lo que abrió la hoja.
        e.preventDefault();
        cerrar.current();
      }}
    >
      <div ref={panel} role="dialog" aria-modal="true" aria-labelledby={idTitulo} className="clientes-hoja" tabIndex={-1}>
        <h2 id={idTitulo}>{titulo}</h2>
        {children}
        <button type="button" className="clientes-contorno" disabled={bloqueada} onClick={alCerrar}>
          {textoCerrar}
        </button>
      </div>
    </div>,
    document.body,
  );
}
