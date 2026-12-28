import type { TurnoPropio } from "../../api/turnos";
import { describirInstante, instanteDe } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { MoverTurno } from "./MoverTurno";

export type PanelDeTurno = { tipo: "cancelar" } | { tipo: "mover"; elegido: Horario | null; version: number };

interface Props {
  slug: string;
  turno: TurnoPropio;
  zona: string;
  panel: PanelDeTurno | null;
  /** Hay un pedido en vuelo (de cualquier turno): ningún botón actúa hasta que termine. */
  ocupado: boolean;
  /** Error del último intento sobre este turno. */
  mensaje: string | null;
  /** El error no se arregla reintentando ni con otro horario (fuera de plazo, tope de cambios): el panel de mover solo se cierra. */
  sinSalida: boolean;
  onAbrir: (tipo: "cancelar" | "mover") => void;
  onCerrar: () => void;
  onConfirmarCancelar: () => void;
  onElegirHorario: (horario: Horario) => void;
  onConfirmarMover: () => void;
  onSesionVencida: () => void;
  onActualizar: (motivo: string) => void;
}

function texto(iso: string, zona: string): string {
  const instante = instanteDe(iso);
  return instante === null ? "—" : describirInstante(instante, zona);
}

/** Un turno propio: cuándo es, con quién, en qué estado está y qué se puede hacer (mover y cancelar). */
export function TarjetaDeTurno({ slug, turno, zona, panel, ocupado, mensaje, sinSalida, onAbrir, onCerrar, onConfirmarCancelar, onElegirHorario, onConfirmarMover, onSesionVencida, onActualizar }: Props) {
  const cambioPendiente = turno.inicio_propuesto !== null;
  const aprobacionPendiente = turno.estado === "pending";
  const vence = turno.cambio_vence_en === null ? null : texto(turno.cambio_vence_en, zona);
  return (
    <li className="turno">
      <article aria-labelledby={`turno-${turno.id}`}>
        <header className="turno-cabecera">
          <h3 id={`turno-${turno.id}`}>{turno.servicio}</h3>
          <span className={`turno-estado${aprobacionPendiente ? " turno-estado-pendiente" : ""}`}>
            {aprobacionPendiente ? "Pendiente de aprobación" : "Confirmado"}
          </span>
        </header>
        <dl className="resumen-datos">
          <dt>Profesional</dt>
          <dd>{turno.profesional}</dd>
          <dt>{cambioPendiente ? "Horario vigente" : "Día y hora"}</dt>
          <dd>{texto(turno.inicio, zona)}</dd>
        </dl>
        {aprobacionPendiente && <p className="turno-nota">El negocio todavía tiene que aprobar este turno.</p>}
        {cambioPendiente && turno.inicio_propuesto !== null && (
          <div className="cambio-pendiente">
            <p>
              <strong>Cambio en espera:</strong> pediste moverlo al {texto(turno.inicio_propuesto, zona)}.
            </p>
            <p>
              El negocio tiene que aprobarlo{vence !== null ? ` (hasta el ${vence})` : ""}. Hasta que responda, tu turno sigue en su horario vigente.
            </p>
          </div>
        )}

        {panel === null && (
          <p className="acciones">
            {!cambioPendiente && (
              <button type="button" className="boton boton-secundario" disabled={ocupado} onClick={() => onAbrir("mover")}>
                Mover
              </button>
            )}
            <button type="button" className="boton boton-secundario" disabled={ocupado} onClick={() => onAbrir("cancelar")}>
              Cancelar
            </button>
          </p>
        )}

        {panel?.tipo === "cancelar" && (
          <div className="panel-turno" role="group" aria-label="Confirmar la cancelación">
            <h4>¿Querés cancelar este turno?</h4>
            <p>
              Vas a cancelar <strong>{turno.servicio}</strong> con {turno.profesional}, {texto(turno.inicio, zona)}. No se puede deshacer.
            </p>
            {mensaje !== null && (
              <p role="alert" className="mensaje-error">
                {mensaje}
              </p>
            )}
            <p className="acciones">
              <button type="button" className="boton boton-peligro" disabled={ocupado} onClick={onConfirmarCancelar}>
                {ocupado ? "Cancelando…" : "Sí, cancelar el turno"}
              </button>
              <button type="button" className="boton boton-secundario" disabled={ocupado} onClick={onCerrar}>
                No, mantener el turno
              </button>
            </p>
          </div>
        )}

        {panel?.tipo === "mover" && (
          <MoverTurno
            key={panel.version}
            slug={slug}
            turno={turno}
            zona={zona}
            elegido={panel.elegido}
            onElegir={onElegirHorario}
            ocupado={ocupado}
            mensaje={mensaje}
            sinSalida={sinSalida}
            onConfirmar={onConfirmarMover}
            onCerrar={onCerrar}
            onSesionVencida={onSesionVencida}
            onActualizar={onActualizar}
          />
        )}
      </article>
    </li>
  );
}
