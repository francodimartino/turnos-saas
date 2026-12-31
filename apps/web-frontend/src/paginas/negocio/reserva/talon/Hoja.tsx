import type { ReactNode } from "react";
import { Hoja as HojaBase } from "../../../../compartido/ui/Hoja";
import "./hoja.css";

interface Props {
  titulo: string;
  alCerrar: () => void;
  bloqueada?: boolean;
  className?: string;
  children: ReactNode;
}

/** La hoja de la reserva: la misma del sistema de diseño, con los colores de la página y el foco en lo ya elegido. */
export function Hoja(props: Props) {
  return <HojaBase {...props} piel="cliente" enfocarElegida />;
}
