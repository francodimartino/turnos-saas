import type { ReactNode } from "react";
import { useTrasUnMomento } from "./ui/Estados";

/** La carga de una hoja: los bloques (`children`) aparecen recién si tarda más de 300 ms; mientras, está ocupada. */
export function TrasUnMomento({ children }: { children: ReactNode }) {
  const tarda = useTrasUnMomento();
  return (
    <div aria-busy="true">
      {tarda ? (
        children
      ) : (
        <span className="ui-solo-lectores" role="status">
          Cargando…
        </span>
      )}
    </div>
  );
}
