import { useEffect, useState, type ReactNode } from "react";

/** La carga de una hoja: los bloques (`children`) aparecen recién si tarda más de 300 ms; mientras, está ocupada. */
export function TrasUnMomento({ children }: { children: ReactNode }) {
  const [tarda, setTarda] = useState(false);
  useEffect(() => {
    const reloj = window.setTimeout(() => setTarda(true), 300);
    return () => window.clearTimeout(reloj);
  }, []);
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
