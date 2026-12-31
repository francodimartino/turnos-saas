import type { ReactNode } from "react";
import { Esqueleto } from "./ui/Estados";

/** La carga de una hoja: los bloques (`children`) aparecen recién si tarda más de 300 ms; mientras, está ocupada. */
export function TrasUnMomento({ children }: { children: ReactNode }) {
  return <Esqueleto avisoPropio>{children}</Esqueleto>;
}
