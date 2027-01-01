import type { TurnoPropio } from "../../api/turnos";
import { fechaEnZona, fechaLarga, horaEnZona, instanteDe } from "../../compartido/horarios/fechas";
import type { Horario } from "../../compartido/horarios/tipos";
import { Boton } from "../../compartido/ui/Boton";
import { Hoja } from "../../compartido/ui/Hoja";
import { Talon } from "../../compartido/ui/Talon";
import { cuandoEs } from "../../compartido/turnos";
import { CambioDeQuienAtiende, YaNoAtiende } from "../../compartido/QuienAtiende";
import { MoverTurno } from "./MoverTurno";
import { estadoDelTurno, NotasDelTurno } from "./TarjetaDeTurno";

export type PanelDeTurno = { tipo: "ver" } | { tipo: "cancelar" } | { tipo: "mover"; elegido: Horario | null; version: number };

interface Props {
  slug: string;
  turno: TurnoPropio;
  zona: string;
  panel: PanelDeTurno;
  /** Hay un pedido en vuelo: ningún botón actúa y la hoja no se cierra. */
  ocupado: boolean;
  /** Error del último intento sobre este turno. */
  mensaje: string | null;
  /** El error no se arregla reintentando ni con otro horario (fuera de plazo, tope de cambios): solo se puede cerrar. */
  sinSalida: boolean;
  onAbrir: (tipo: "cancelar" | "mover") => void;
  onCerrar: () => void;
  onConfirmarCancelar: () => void;
  onElegirHorario: (horario: Horario) => void;
  onConfirmarMover: () => void;
  onSesionVencida: () => void;
  onActualizar: (motivo: string) => void;
}

/** El título es la pregunta o el texto del botón que abrió la hoja. */
const TITULOS = { ver: "Ver talón", cancelar: "¿Cancelar tu turno?", mover: "Cambiar" };

/** La hoja de un turno propio: su talón y, desde ahí, cambiar de horario o cancelar. */
export function HojaDeTurno({ slug, turno, zona, panel, ocupado, mensaje, sinSalida, onAbrir, onCerrar, onConfirmarCancelar, onElegirHorario, onConfirmarMover, onSesionVencida, onActualizar }: Props) {
  const instante = instanteDe(turno.inicio);
  return (
    <Hoja titulo={TITULOS[panel.tipo]} textoCerrar={panel.tipo === "cancelar" ? "Volver" : "Cerrar"} bloqueada={ocupado} alCerrar={onCerrar}>
      {panel.tipo === "ver" && (
        <>
          <Talon
            aria-label={`Talón de ${turno.servicio}`}
            variante="tarea"
            className="turno-talon"
            pie={
              <p>
                <strong>{turno.servicio}</strong> con {turno.profesional}
              </p>
            }
          >
            <p className="turno-talon-rotulo">
              {turno.codigo} · {estadoDelTurno(turno)}
            </p>
            {instante !== null && (
              <>
                <p className="turno-talon-hora">{horaEnZona(instante, zona)}</p>
                <p className="turno-que">{fechaLarga(fechaEnZona(instante, zona))}</p>
              </>
            )}
          </Talon>
          <CambioDeQuienAtiende antes={turno.atendia_antes} ahora={turno.profesional} />
          <NotasDelTurno turno={turno} zona={zona} />
          {turno.inicio_propuesto === null && (
            <Boton disabled={ocupado} onClick={() => onAbrir("mover")}>
              Cambiar
            </Boton>
          )}
          <Boton variante="contorno" disabled={ocupado} onClick={() => onAbrir("cancelar")}>
            Cancelar
          </Boton>
        </>
      )}

      {panel.tipo === "cancelar" && (
        <>
          <p>{cuandoEs(turno.inicio, zona)}</p>
          {mensaje !== null && (
            <p role="alert" className="mensaje-error">
              {mensaje}
            </p>
          )}
          <Boton disabled={ocupado} onClick={onConfirmarCancelar}>
            {ocupado ? "Cancelando…" : "Sí, cancelar"}
          </Boton>
        </>
      )}

      {panel.tipo === "mover" && !turno.profesional_atiende && <YaNoAtiende nombre={turno.profesional} />}

      {panel.tipo === "mover" && turno.profesional_atiende && (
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
          onSesionVencida={onSesionVencida}
          onActualizar={onActualizar}
        />
      )}
    </Hoja>
  );
}
