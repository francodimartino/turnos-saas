import type { Turno } from "../../api/turnos";
import { formatearFechaHora } from "../../compartido/formato";
import { Pastilla } from "../../compartido/ui/Pastilla";
import { rangoLegible } from "./fechas";
import { CambioPendiente, ETIQUETA_ESTADO } from "./TablaTurnos";
import { Cliente, TONO_ESTADO } from "./VistaAgenda";

/** Datos del turno elegido en la grilla de escritorio. */
export function DatosTurno({ turno }: { turno: Turno }) {
  return (
    <>
      <h3>
        <Cliente turno={turno} />
      </h3>
      <dl className="agenda-datos">
        <dt>Hora</dt>
        <dd>{rangoLegible(turno.start_at, turno.end_at)}</dd>
        <dt>Servicio</dt>
        <dd>{turno.service_name}</dd>
        <dt>Profesional</dt>
        <dd>{turno.professional_name}</dd>
        <dt>Estado</dt>
        <dd>
          <Pastilla tono={TONO_ESTADO[turno.status]}>{ETIQUETA_ESTADO[turno.status]}</Pastilla>
          <Vencimiento turno={turno} />
        </dd>
      </dl>
      {turno.starts_at_propuesto !== null && turno.ends_at_propuesto !== null && <CambioPendiente turno={turno} />}
    </>
  );
}

export function Vencimiento({ turno }: { turno: Turno }) {
  if (turno.status !== "pending" || !turno.pending_expires_at) return null;
  return <small> (vence {formatearFechaHora(turno.pending_expires_at)})</small>;
}
