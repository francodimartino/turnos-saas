import type { ReactNode } from "react";
import { clases } from "../../../../compartido/ui/clases";
import "./talon.css";

/** Anchos de las barras de adorno (no codifican nada). */
const ANCHOS = [3, 1, 1, 2, 3, 1, 2, 1, 1, 3, 2, 1, 3, 1, 1, 2, 2, 1, 3, 1, 1, 2, 3, 1];
const BARRAS = Array.from({ length: 3 }, () => ANCHOS)
  .flat()
  .reduce<{ x: number; ancho: number }[]>((todas, ancho) => {
    const anterior = todas.at(-1);
    return [...todas, { x: anterior === undefined ? 0 : anterior.x + anterior.ancho + 2, ancho }];
  }, []);

function CodigoDeBarras() {
  const ultima = BARRAS.at(-1)!;
  return (
    <svg className="cliente-talon-barras" viewBox={`0 0 ${ultima.x + ultima.ancho} 34`} preserveAspectRatio="none" aria-hidden="true" focusable="false">
      {BARRAS.map((b) => (
        <rect key={b.x} x={b.x} width={b.ancho} height="34" />
      ))}
    </svg>
  );
}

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
  /** `chico`: sin ranura ni código de barras, hora y fecha más chicas. */
  tamano?: "grande" | "chico";
  /** La barra de impresora de arriba, de donde sale el talón. */
  ranura?: boolean;
  /** El sello (`Sello`), arriba a la derecha. */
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
      <article className={clases("cliente-talon", `cliente-talon-${tamano}`)} aria-label={etiqueta}>
        <div className="cliente-talon-cuerpo">
          <p className="cliente-talon-rotulo">{rotulo}</p>
          {hora && <p className="cliente-talon-hora">{hora}</p>}
          {fecha && <p className="cliente-talon-fecha">{fecha}</p>}
          {children}
        </div>
        {(detalle !== undefined || grande) && (
          <div className="cliente-talon-pie">
            {detalle}
            {grande && <CodigoDeBarras />}
          </div>
        )}
        {/* La zona del sello existe desde antes de sellar para que el lector de pantalla lo anuncie; `null` la deja lista. */}
        {sello !== undefined && (
          <div className="cliente-talon-sellos" role="status">
            {sello}
          </div>
        )}
      </article>
    </div>
  );
}
