import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

export interface AccionDeMenu {
  etiqueta: string;
  alElegir: () => void;
  /** Va al final, separada y en rojo. */
  destructiva?: boolean;
  deshabilitada?: boolean;
}

interface Props {
  /** Nombre accesible del botón: conviene que diga sobre qué actúa ("Más acciones de Camila"). */
  etiqueta?: string;
  acciones: readonly AccionDeMenu[];
}

/** Botón "⋮" con el resto de las acciones de una fila. Teclado: flechas, Inicio, Fin y Escape. */
export function MenuDeAcciones({ etiqueta = "Más acciones", acciones }: Props) {
  const [abierto, setAbierto] = useState(false);
  const id = useId();
  const raiz = useRef<HTMLDivElement>(null);
  const disparador = useRef<HTMLButtonElement>(null);
  const comunes = acciones.filter((a) => !a.destructiva);
  const destructivas = acciones.filter((a) => a.destructiva);

  function disponibles(): HTMLButtonElement[] {
    return [...(raiz.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? [])];
  }

  function cerrar() {
    setAbierto(false);
    disparador.current?.focus();
  }

  useEffect(() => {
    if (!abierto) return;
    disponibles()[0]?.focus();
    const afuera = (e: Event) => {
      if (!raiz.current?.contains(e.target as Node)) setAbierto(false);
    };
    document.addEventListener("pointerdown", afuera);
    return () => document.removeEventListener("pointerdown", afuera);
  }, [abierto]);

  function alPulsar(e: KeyboardEvent) {
    if (!abierto) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      cerrar();
      return;
    }
    if (e.key === "Tab") {
      setAbierto(false);
      return;
    }
    const items = disponibles();
    const actual = items.indexOf(document.activeElement as HTMLButtonElement);
    const destino = { ArrowDown: actual + 1, ArrowUp: actual - 1, Home: 0, End: items.length - 1 }[e.key];
    if (destino === undefined || items.length === 0) return;
    e.preventDefault();
    items[(destino + items.length) % items.length]?.focus();
  }

  function item(accion: AccionDeMenu) {
    return (
      <button
        key={accion.etiqueta}
        type="button"
        role="menuitem"
        tabIndex={-1}
        disabled={accion.deshabilitada}
        className={accion.destructiva ? "ui-menu-item ui-menu-item-destructivo" : "ui-menu-item"}
        onClick={() => {
          cerrar();
          accion.alElegir();
        }}
      >
        {accion.etiqueta}
      </button>
    );
  }

  return (
    <div className="ui-menu" ref={raiz} onKeyDown={alPulsar}>
      <button
        ref={disparador}
        type="button"
        className="ui-menu-disparador"
        aria-label={etiqueta}
        aria-haspopup="menu"
        aria-expanded={abierto}
        aria-controls={abierto ? id : undefined}
        onClick={() => setAbierto((v) => !v)}
      >
        <span aria-hidden="true">⋮</span>
      </button>
      {abierto && (
        <div id={id} role="menu" aria-label={etiqueta} className="ui-menu-lista">
          {comunes.map(item)}
          {comunes.length > 0 && destructivas.length > 0 && <div role="separator" className="ui-menu-separador" />}
          {destructivas.map(item)}
        </div>
      )}
    </div>
  );
}
