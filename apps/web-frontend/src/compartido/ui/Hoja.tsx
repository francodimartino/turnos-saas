import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Boton } from "./Boton";
import { clases } from "./clases";

const FOCALIZABLES =
  'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], summary, [tabindex]:not([tabindex="-1"])';

/** Las hojas abiertas, en orden: el teclado lo atiende la de arriba. */
const pila: symbol[] = [];

interface Props {
  /** Título visible; también es el nombre del diálogo. */
  titulo?: string;
  /** Nombre del diálogo cuando no lleva título visible. */
  etiqueta?: string;
  alCerrar: () => void;
  textoCerrar?: string;
  /** Entre 768 y 1199 px se muestra como cajón a un costado en lugar de ventana centrada. */
  lateral?: boolean;
  children: ReactNode;
}

/**
 * Hoja: sube desde abajo en el celular y es una ventana de 480 px desde 768. Atrapa el foco, se cierra con Escape, con
 * el botón o tocando el velo, y devuelve el foco a lo que la abrió.
 */
export function Hoja({ titulo, etiqueta, alCerrar, textoCerrar = "Cerrar", lateral = false, children }: Props) {
  const idTitulo = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [origen] = useState(() => document.activeElement);
  const cerrar = useRef(alCerrar);
  useLayoutEffect(() => {
    cerrar.current = alCerrar;
  });

  useEffect(() => {
    const yo = Symbol("hoja");
    pila.push(yo);
    const desplazamiento = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.focus();

    function alTeclear(e: KeyboardEvent) {
      const caja = panel.current;
      if (pila[pila.length - 1] !== yo || !caja) return;
      // Otro diálogo por encima (p. ej. confirmar la identidad) maneja su propio teclado.
      if (document.activeElement !== document.body && !caja.contains(document.activeElement)) return;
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
      if (e.shiftKey && (actual === primero || actual === caja || actual === document.body)) {
        e.preventDefault();
        ultimo.focus();
      } else if (!e.shiftKey && (actual === ultimo || actual === document.body)) {
        e.preventDefault();
        primero.focus();
      }
    }
    document.addEventListener("keydown", alTeclear);
    return () => {
      document.removeEventListener("keydown", alTeclear);
      pila.splice(pila.indexOf(yo), 1);
      document.body.style.overflow = desplazamiento;
      if (origen instanceof HTMLElement && origen.isConnected) origen.focus();
    };
  }, [origen]);

  // Si lo que tenía el foco desapareció (un botón que ya no corresponde), el foco vuelve a la hoja y no a la página.
  useLayoutEffect(() => {
    if (document.activeElement === document.body) panel.current?.focus();
  });

  return createPortal(
    <div
      className={clases("ui-velo", lateral && "ui-velo-lateral")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) alCerrar();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titulo ? idTitulo : undefined}
        aria-label={titulo ? undefined : etiqueta}
        className="ui-hoja"
        tabIndex={-1}
      >
        {titulo && (
          <h2 id={idTitulo} className="ui-hoja-titulo">
            {titulo}
          </h2>
        )}
        {children}
        <Boton variante="contorno" className="ui-hoja-cerrar" onClick={alCerrar}>
          {textoCerrar}
        </Boton>
      </div>
    </div>,
    document.body,
  );
}
