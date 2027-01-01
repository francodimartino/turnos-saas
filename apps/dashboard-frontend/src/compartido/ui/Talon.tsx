import type { ComponentProps, ReactNode } from "react";
import { clases } from "./clases";

interface Props extends ComponentProps<"article"> {
  /** La parte de abajo del talón, después de la línea punteada: en general, las acciones. */
  pie?: ReactNode;
  /** Lo que va sobre el talón, fuera de sus dos zonas (la región del sello). */
  fuera?: ReactNode;
  /** `tarea` (radio 20 y muescas de 22 px), la de la web, o `detalle` (radio 24 y muescas de 26 px). */
  variante?: "detalle" | "tarea";
}

/**
 * El talón: dos zonas separadas por una línea punteada con una muesca en cada extremo. Las muescas se pintan del color
 * de lo que hay detrás: quien lo usa sobre otro fondo define `--ui-talon-detras` en el contenedor.
 */
export function Talon({ pie, fuera, variante = "tarea", className, children, ...resto }: Props) {
  return (
    <article {...resto} className={clases("ui-talon", `ui-talon-${variante}`, className)}>
      <div className="ui-talon-cuerpo">{children}</div>
      {pie != null && pie !== false && <div className="ui-talon-pie">{pie}</div>}
      {fuera}
    </article>
  );
}
