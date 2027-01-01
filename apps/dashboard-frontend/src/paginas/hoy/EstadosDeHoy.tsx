import { Boton } from "../../compartido/ui/Boton";
import { Esqueleto } from "../../compartido/ui/Estados";

/** Los bloques con la forma de la pantalla. */
export function CargandoHoy() {
  return (
    <Esqueleto className="hoy-cargando">
      {["fecha", "linea1", "linea2", "onda"].map((forma) => (
        <span key={forma} className={`hoy-bloque hoy-bloque-${forma}`} aria-hidden="true" />
      ))}
      <div className="hoy-tareas" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <span key={i} className="hoy-bloque hoy-bloque-tarea" />
        ))}
      </div>
    </Esqueleto>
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
