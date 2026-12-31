import { useEffect, useState } from "react";
import { Boton } from "../../compartido/ui/Boton";

/** Los bloques con la forma de la pantalla; aparecen recién si la carga tarda más de 300 ms. */
export function CargandoHoy() {
  const [tarda, setTarda] = useState(false);
  useEffect(() => {
    const reloj = window.setTimeout(() => setTarda(true), 300);
    return () => window.clearTimeout(reloj);
  }, []);
  return (
    <div className="hoy-cargando" role="status" aria-busy="true">
      <span className="ui-solo-lectores">Cargando…</span>
      {tarda && (
        <>
          {["fecha", "linea1", "linea2", "onda"].map((forma) => (
            <span key={forma} className={`hoy-bloque hoy-bloque-${forma}`} aria-hidden="true" />
          ))}
          <div className="hoy-tareas" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <span key={i} className="hoy-bloque hoy-bloque-tarea" />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

/** "Reintentar" sin `disabled`: el foco se queda en el botón mientras se espera. */
export function Reintentar({ cargando, alReintentar }: { cargando: boolean; alReintentar: () => void }) {
  return (
    <Boton aria-disabled={cargando} onClick={cargando ? undefined : alReintentar}>
      {cargando ? "Cargando…" : "Reintentar"}
    </Boton>
  );
}
