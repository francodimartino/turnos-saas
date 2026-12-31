import type { ReactNode } from "react";
import { clases } from "../../../../compartido/ui/clases";
import { Talon as TalonBase } from "../../../../compartido/ui/Talon";
import "./talon.css";

interface Props {
  /** Nombre de la región para los lectores de pantalla. */
  etiqueta?: string;
  /** La línea chica de arriba. */
  rotulo?: string;
  /** La hora grande; sin hora todavía, `children` explica qué falta. */
  hora?: string | null;
  /** La fecha en itálica. */
  fecha?: string | null;
  /** Debajo de la línea punteada: servicio, profesional, duración y precio. */
  detalle?: ReactNode;
  /** Algo más en el cuerpo, debajo de la fecha. */
  children?: ReactNode;
  /** `chico`: sin ranura, hora y fecha más chicas. */
  tamano?: "grande" | "chico";
  /** La barra de impresora de arriba, de donde sale el talón. */
  ranura?: boolean;
  /** El sello, arriba a la derecha. */
  sello?: ReactNode;
  className?: string;
}

/**
 * El talón: dos zonas separadas por una línea punteada con una muesca en cada extremo. Las muescas toman el color del
 * fondo de atrás (`--talon-muesca`; por defecto, el papel).
 */
export function Talon({ etiqueta = "Tu turno", rotulo = "Tu turno", hora, fecha, detalle, children, tamano = "grande", ranura = false, sello, className }: Props) {
  const grande = tamano === "grande";
  return (
    <div className={clases("cliente-talon-marco", className)}>
      {ranura && grande && <div className="cliente-ranura" aria-hidden="true" />}
      <TalonBase
        className={clases("cliente-talon", `cliente-talon-${tamano}`, sello != null && "cliente-talon-sellado")}
        aria-label={etiqueta}
        // El talón grande lleva la zona de abajo aunque todavía no haya detalle.
        pie={detalle !== undefined || grande ? <>{detalle}</> : undefined}
        // La zona del sello existe desde antes de sellar para que el lector de pantalla lo anuncie; `null` la deja lista.
        fuera={
          sello !== undefined && (
            <div className="cliente-talon-sellos" role="status">
              {sello}
            </div>
          )
        }
      >
        <p className="cliente-talon-rotulo">{rotulo}</p>
        {hora && <p className="cliente-talon-hora">{hora}</p>}
        {fecha && <p className="cliente-talon-fecha">{fecha}</p>}
        {children}
      </TalonBase>
    </div>
  );
}
