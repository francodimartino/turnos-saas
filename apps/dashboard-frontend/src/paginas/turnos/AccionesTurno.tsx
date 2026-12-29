import { useState } from "react";
import {
  aprobarCambioTurno,
  aprobarTurno,
  cancelarTurno,
  completarTurno,
  moverTurno,
  rechazarCambioTurno,
  rechazarTurno,
  type ResultadoTurno,
  type Turno,
} from "../../api/turnos";
import { ErrorApi } from "../../api/cliente";
import { isoALocal, localAIso } from "../../compartido/formato";
import type { AlCambiar } from "./cambios";
import { useEnVuelo } from "./enVuelo";
import { textoError } from "./errores";
import { cambioVencido, rangoLegible } from "./fechas";

/** Conflictos de un cambio de horario tras los cuales la lista ya no refleja la realidad: se vuelve a pedir. */
const CODIGOS_CAMBIO_DESACTUALIZADO = ["cambio_no_pendiente", "cambio_vencido"];

interface Props {
  turno: Turno;
  alCambiar: AlCambiar;
  /** Ofrece solo lo que espera una decisión del negocio (solicitud o cambio de horario), no la gestión del turno. */
  soloResolver?: boolean;
}

type Modo = "mover" | "cancelar" | "rechazar" | "aprobar_cambio" | "rechazar_cambio" | null;

/** El `modo` abierto solo tiene sentido mientras el turno siga en el estado que lo permite (una recarga puede cambiarlo). */
function modoVigente(modo: Modo, turno: Turno, hayCambio: boolean): Modo {
  if (modo === "aprobar_cambio" || modo === "rechazar_cambio") return hayCambio ? modo : null;
  if (modo === "rechazar") return turno.status === "pending" ? modo : null;
  if (modo === "mover" || modo === "cancelar") return turno.status === "confirmed" ? modo : null;
  return modo;
}

/** Acciones sobre un turno según su estado. Las que mueven o cancelan piden confirmación. */
export function AccionesTurno({ turno, alCambiar, soloResolver = false }: Props) {
  const [modoElegido, setModo] = useState<Modo>(null);
  const [inicio, setInicio] = useState(isoALocal(turno.start_at));
  const [error, setError] = useState<string | null>(null);

  // El estado en vuelo se comparte por turno con las demás listas de la pantalla donde aparece el mismo turno.
  const { ocupados, tomar, soltar } = useEnVuelo();
  const trabajando = ocupados.has(turno.id);

  const hayCambio = turno.starts_at_propuesto !== null && turno.ends_at_propuesto !== null;
  const modo = modoVigente(modoElegido, turno, hayCambio);
  // Si el turno cambió por una recarga (p. ej. el cambio se resolvió desde otra lista), se descarta el modo que quedó abierto.
  if (modo !== modoElegido) setModo(modo);

  async function ejecutar(accion: () => Promise<ResultadoTurno>, hecho?: string) {
    if (!tomar(turno.id)) return;
    setError(null);
    try {
      const r = await accion();
      setModo(null);
      alCambiar(r, hecho === undefined ? undefined : { hecho });
    } catch (e) {
      if (e instanceof ErrorApi && CODIGOS_CAMBIO_DESACTUALIZADO.includes(e.codigo)) {
        // El cambio ya se resolvió o venció: se refresca la lista y el mensaje queda arriba, porque la fila puede desaparecer.
        setModo(null);
        alCambiar(undefined, { error: textoError(e) });
      } else {
        setError(textoError(e));
        // Otro usuario ya cambió el turno: se refresca la lista para mostrar su estado real.
        if (e instanceof ErrorApi && e.codigo === "estado_invalido") alCambiar();
      }
    } finally {
      soltar(turno.id);
    }
  }

  if (turno.status === "cancelled" || turno.status === "completed") return null;

  const vencido = hayCambio && cambioVencido(turno);

  return (
    <div className="acciones">
      {modo === null && hayCambio && (
        <p className="acciones-cambio">
          {!vencido && (
            <>
              <button type="button" disabled={trabajando} onClick={() => {
                  setError(null);
                  setModo("aprobar_cambio");
                }}>
                Aprobar cambio de horario
              </button>{" "}
            </>
          )}
          <button type="button" disabled={trabajando} onClick={() => setModo("rechazar_cambio")}>
            Rechazar cambio de horario
          </button>
        </p>
      )}
      {modo === null && turno.status === "pending" && (
        <>
          <button type="button" disabled={trabajando} onClick={() => void ejecutar(() => aprobarTurno(turno.id))}>
            Aprobar
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => setModo("rechazar")}>
            Rechazar
          </button>
        </>
      )}
      {modo === null && !soloResolver && turno.status === "confirmed" && (
        <>
          <button type="button" disabled={trabajando} onClick={() => void ejecutar(() => completarTurno(turno.id))}>
            Marcar completado
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => {
              setError(null);
              setInicio(isoALocal(turno.start_at));
              setModo("mover");
            }}>
            Mover
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => setModo("cancelar")}>
            Cancelar turno
          </button>
        </>
      )}
      {modo === "mover" && (
        <form
          onSubmit={(ev) => {
            ev.preventDefault();
            if (inicio) void ejecutar(() => moverTurno(turno.id, localAIso(inicio)));
          }}
        >
          <label>
            Nuevo horario
            <input type="datetime-local" required value={inicio} onChange={(e) => setInicio(e.target.value)} />
          </label>{" "}
          <button type="submit" disabled={trabajando}>
            Confirmar movimiento
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => setModo(null)}>
            Volver
          </button>
        </form>
      )}
      {(modo === "cancelar" || modo === "rechazar") && (
        <span className="confirmar">
          {modo === "cancelar" ? "¿Cancelar este turno?" : "¿Rechazar esta solicitud?"} Se le avisa al cliente.{" "}
          <button
            type="button"
            disabled={trabajando}
            onClick={() => void ejecutar(() => (modo === "cancelar" ? cancelarTurno(turno.id) : rechazarTurno(turno.id)))}
          >
            {modo === "cancelar" ? "Confirmar cancelación" : "Confirmar rechazo"}
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => setModo(null)}>
            Volver
          </button>
        </span>
      )}
      {(modo === "aprobar_cambio" || modo === "rechazar_cambio") && hayCambio && (
        <span className="confirmar">
          {modo === "aprobar_cambio"
            ? `¿Aprobar el cambio? El turno pasa a ${rangoLegible(turno.starts_at_propuesto ?? "", turno.ends_at_propuesto ?? "")}.`
            : "¿Rechazar el cambio? El turno conserva su horario actual."}{" "}
          Se le avisa al cliente.{" "}
          <button
            type="button"
            disabled={trabajando}
            onClick={() =>
              void ejecutar(
                () => (modo === "aprobar_cambio" ? aprobarCambioTurno(turno.id) : rechazarCambioTurno(turno.id)),
                modo === "aprobar_cambio" ? "Cambio de horario aprobado." : "Cambio de horario rechazado.",
              )
            }
          >
            {modo === "aprobar_cambio" ? "Confirmar aprobación del cambio" : "Confirmar rechazo del cambio"}
          </button>{" "}
          <button type="button" disabled={trabajando} onClick={() => setModo(null)}>
            Volver
          </button>
        </span>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
