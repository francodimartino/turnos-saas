import { useId, type KeyboardEvent, type PointerEvent, type ReactNode, type Ref } from "react";
import { Boton } from "../../compartido/ui/Boton";

export type EstadoDePaso = "hecho" | "abierto" | "futuro";

interface Props {
  numero: number;
  estado: EstadoDePaso;
  titulo: string;
  /** Con el paso hecho: el rótulo corto, lo elegido y, si hay otra opción posible, el botón para cambiarlo. */
  rotulo?: string;
  valor?: ReactNode;
  textoCambiar?: string;
  onCambiar?: () => void;
  /** El paso no es una región con nombre: para uno por venir que se llama igual que el campo del paso abierto. */
  sinRegion?: boolean;
  ref?: Ref<HTMLElement>;
  onPointerDown?: (e: PointerEvent) => void;
  onKeyDown?: (e: KeyboardEvent) => void;
  children?: ReactNode;
}

/** La marca de un paso hecho. */
export function Tilde() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" focusable="false">
      <path fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" d="m5 12.5 4.5 4.5L19 7.5" />
    </svg>
  );
}

/** Un paso de la reserva: hecho (colapsado en su elección), abierto o todavía por venir. */
export function PasoDeReserva({ numero, estado, titulo, rotulo, valor, textoCambiar, onCambiar, sinRegion = false, ref, onPointerDown, onKeyDown, children }: Props) {
  const id = useId();
  return (
    <section ref={ref} className={`paso paso-${estado}`} aria-labelledby={sinRegion ? undefined : id} onPointerDown={onPointerDown} onKeyDown={onKeyDown}>
      <div className="paso-cabecera">
        <span className="paso-numero" aria-hidden="true">
          {estado === "hecho" ? (
            <Tilde />
          ) : (
            numero
          )}
        </span>
        <div className="paso-textos">
          <h2 id={id} tabIndex={-1}>
            {estado === "hecho" ? (rotulo ?? titulo) : titulo}
          </h2>
          {estado === "hecho" && <p className="paso-valor">{valor}</p>}
        </div>
        {estado === "hecho" && onCambiar !== undefined && (
          <Boton variante="secundario" className="boton-de-texto" aria-label={textoCambiar} onClick={onCambiar}>
            Cambiar
          </Boton>
        )}
      </div>
      {estado !== "hecho" && children !== undefined && <div className="paso-cuerpo">{children}</div>}
    </section>
  );
}
