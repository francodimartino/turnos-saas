import type { ReactNode } from "react";
import "./troquel.css";

/**
 * La parte de abajo de un talón: una línea punteada con una muesca en cada extremo y lo que va debajo. La usan el talón
 * de la reserva y los pasos de la página de inicio; la tarjeta de alrededor (color y contenido de arriba) es de cada
 * uno. Las muescas toman el color del fondo de atrás (`--talon-muesca`; por defecto, el papel).
 */
export function Troquel({ children }: { children: ReactNode }) {
  return <div className="talon-troquel">{children}</div>;
}
