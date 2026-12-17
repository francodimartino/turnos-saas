import type { ReactNode } from "react";

interface Props {
  nombre: string;
  seleccionada: boolean;
  deshabilitada?: boolean;
  onElegir: () => void;
  children: ReactNode;
}

/** Una opción de un grupo excluyente: radio nativo (flechas y teclado gratis) dibujado como tarjeta táctil. */
export function OpcionRadio({ nombre, seleccionada, deshabilitada = false, onElegir, children }: Props) {
  return (
    <label className={`opcion${deshabilitada ? " opcion-deshabilitada" : ""}`}>
      <input type="radio" name={nombre} checked={seleccionada} disabled={deshabilitada} onChange={onElegir} />
      <span className="opcion-caja">
        <span className="opcion-contenido">{children}</span>
        <svg className="opcion-tilde" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
          <path fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" d="m5 12.5 4.5 4.5L19 7.5" />
        </svg>
      </span>
    </label>
  );
}
