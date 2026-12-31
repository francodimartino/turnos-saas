import type { Hueco, TramoDeOnda } from "../../api/tiposDeHoy";
import { altoDeBarra, horasDeOnda, resumenDeOnda } from "./barras";

/** La onda del día: una barra por media hora. Para lectores de pantalla es una sola imagen con su resumen. */
export function Onda({ onda, hueco }: { onda: readonly TramoDeOnda[]; hueco: Hueco | null }) {
  const horas = horasDeOnda(onda);
  return (
    <div className="hoy-onda" role="img" aria-label={resumenDeOnda(onda, hueco)}>
      <div className="hoy-barras">
        {onda.map((t) => (
          <span
            key={t.start_at}
            className={`hoy-barra hoy-barra-${t.hueco ? "hueco" : (t.nivel ?? "cerrada")}`}
            style={{ height: altoDeBarra(t) }}
          />
        ))}
      </div>
      <div className="hoy-horas">
        {horas.barras.map((h, i) => (
          <span key={onda[i]!.start_at}>{h}</span>
        ))}
        {horas.final && <span className="hoy-hora-final">{horas.final}</span>}
      </div>
    </div>
  );
}
