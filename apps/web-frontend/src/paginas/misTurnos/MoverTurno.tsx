import { useEffect, useMemo } from "react";
import { verHuecosDeTurno, type TurnoPropio } from "../../api/turnos";
import { SelectorDeHorarios } from "../../compartido/horarios/SelectorDeHorarios";
import { describirInstante, instanteDe } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { useHorarios } from "../../compartido/horarios/useHorarios";
import { falloDeTurno } from "./mensajes";

interface Props {
  slug: string;
  turno: TurnoPropio;
  zona: string;
  elegido: Horario | null;
  onElegir: (horario: Horario) => void;
  ocupado: boolean;
  /** Error del último intento de mover (se muestra arriba del botón). */
  mensaje: string | null;
  /** El último intento de mover falló de una forma que no se arregla con otro horario: solo queda el mensaje y cerrar. */
  sinSalida: boolean;
  onConfirmar: () => void;
  onCerrar: () => void;
  /** La sesión venció al pedir los horarios. */
  onSesionVencida: () => void;
  /** El turno cambió (ya no se puede modificar...): hay que actualizar la lista. */
  onActualizar: (motivo: string) => void;
}

/**
 * Elegir el nuevo día y hora de un turno: los horarios salen del endpoint del turno (servicio y profesional son los del
 * turno y el propio turno no cuenta como ocupado); el selector es el mismo de la página del negocio, con su "Ver más fechas" hasta el último día reservable.
 */
export function MoverTurno({ slug, turno, zona, elegido, onElegir, ocupado, mensaje, sinSalida, onConfirmar, onCerrar, onSesionVencida, onActualizar }: Props) {
  const fuentes = useMemo(
    () => [{ id: turno.id, nombre: "los horarios del turno", consultar: (rango: { desde: string; hasta: string }, senal: AbortSignal) => verHuecosDeTurno(slug, turno.id, rango, senal) }],
    [slug, turno.id],
  );
  const { estado, reintentar, verMas } = useHorarios({ fuentes, zonaHoraria: zona });

  const fallo = estado.tipo === "error" ? falloDeTurno(estado.causa, "mover") : null;
  useEffect(() => {
    if (fallo?.tipo === "sesion") onSesionVencida();
  }, [fallo?.tipo, onSesionVencida]);

  const instante = elegido === null ? null : instanteDe(elegido.inicio);

  return (
    <div className="panel-turno">
      <h4>Elegí el nuevo día y hora</h4>
      {fallo?.tipo === "sesion" ? (
        <p className="panel-nota">Tu sesión venció…</p>
      ) : sinSalida || fallo?.tipo === "fuera_de_plazo" || fallo?.tipo === "actualizar" ? (
        <>
          <p role="alert" className="mensaje-error">
            {fallo !== null ? fallo.mensaje : mensaje}
          </p>
          <p className="acciones">
            {fallo?.tipo === "actualizar" && (
              <button type="button" className="boton" onClick={() => onActualizar(fallo.mensaje)}>
                Actualizar mis turnos
              </button>
            )}
            <button type="button" className="boton boton-secundario" onClick={onCerrar}>
              Cerrar
            </button>
          </p>
        </>
      ) : (
        <>
          <SelectorDeHorarios estado={estado} zonaHoraria={zona} elegido={elegido?.inicio ?? null} onElegir={onElegir} onReintentar={reintentar} onVerMas={verMas} nivelDeTitulo={5} />
          {mensaje !== null && (
            <p role="alert" className="mensaje-error">
              {mensaje}
            </p>
          )}
          {instante !== null && <p className="panel-nota">Nuevo horario: {describirInstante(instante, zona)}.</p>}
          <p className="panel-nota">Si el negocio tiene que aprobar el cambio, tu turno sigue en su horario original hasta que responda.</p>
          <p className="acciones">
            <button type="button" className="boton" disabled={elegido === null || ocupado} onClick={onConfirmar}>
              {ocupado ? "Moviendo…" : "Mover el turno"}
            </button>
            <button type="button" className="boton boton-secundario" disabled={ocupado} onClick={onCerrar}>
              No mover
            </button>
          </p>
        </>
      )}
    </div>
  );
}
