import type { TurnoCancelado, TurnoPropio } from "../../api/turnos";
import { diaCorto, fechaEnZona, horaEnZona, instanteDe, mesCorto, numeroDeDia } from "../../compartido/horarios/fechas";
import { Boton } from "../../compartido/ui/Boton";
import { Talon } from "../../compartido/ui/Talon";
import { descripcion } from "../../compartido/turnos";
import { CambioDeQuienAtiende } from "../../compartido/QuienAtiende";

export function estadoDelTurno(turno: TurnoPropio): string {
  return turno.estado === "pending" ? "En espera" : "Agendado";
}

/** "Lun 21 dic · 11:00". */
function diaYHora(inicio: string, zona: string): string {
  const instante = instanteDe(inicio);
  if (instante === null) return "—";
  const fecha = fechaEnZona(instante, zona);
  const dia = diaCorto(fecha).replace(/^./, (c) => c.toUpperCase());
  return `${dia} ${numeroDeDia(fecha)} ${mesCorto(fecha)} · ${horaEnZona(instante, zona)}`;
}

/** Lo que hay que saber de un turno que todavía no está firme o que espera un cambio. */
export function NotasDelTurno({ turno, zona }: { turno: TurnoPropio; zona: string }) {
  const vence = turno.cambio_vence_en === null ? "" : descripcion(turno.cambio_vence_en, zona);
  return (
    <>
      {turno.estado === "pending" && <p className="turno-nota">El negocio todavía tiene que aprobar este turno.</p>}
      {turno.inicio_propuesto !== null && (
        <div className="cambio-pendiente">
          <p>
            <strong>Cambio en espera:</strong> pediste moverlo al {descripcion(turno.inicio_propuesto, zona)}.
          </p>
          <p>El negocio tiene que aprobarlo{vence !== "" ? ` (hasta el ${vence})` : ""}. Hasta que responda, tu turno sigue en su horario vigente.</p>
        </div>
      )}
    </>
  );
}

const RESULTADOS_DEL_CAMBIO: Record<NonNullable<TurnoPropio["resultado_cambio"]>, { titulo: string; detalle: string }> = {
  aprobado: { titulo: "Cambio aprobado.", detalle: "Este es tu horario nuevo." },
  rechazado: { titulo: "No pudieron cambiarlo.", detalle: "Tu turno sigue en este horario." },
  vencido: { titulo: "Tu pedido de cambio venció.", detalle: "Tu turno sigue en este horario." },
};

/** Qué pasó con el último pedido de cambio. El servidor decide hasta cuándo se informa. */
function ResultadoDelCambio({ resultado }: { resultado: TurnoPropio["resultado_cambio"] }) {
  if (!resultado) return null;
  const { titulo, detalle } = RESULTADOS_DEL_CAMBIO[resultado];
  return (
    <p className={`resultado-cambio resultado-cambio-${resultado}`}>
      <strong>{titulo}</strong> <span>{detalle}</span>
    </p>
  );
}

/** Un turno por venir: cuándo, qué y con quién, en qué estado está y el botón que abre su talón. */
export function TarjetaDeTurno({ turno, zona, ocupado, onVer }: { turno: TurnoPropio; zona: string; ocupado: boolean; onVer: () => void }) {
  return (
    <li>
      <Talon
        aria-label={turno.servicio}
        variante="tarea"
        className="turno"
        pie={
          <div className="turno-pie">
            <strong>
              {turno.codigo} · {estadoDelTurno(turno)}
            </strong>
            <Boton variante="enlace" disabled={ocupado} aria-label={`Ver talón de ${turno.servicio} del ${descripcion(turno.inicio, zona)}`} onClick={onVer}>
              Ver talón
            </Boton>
          </div>
        }
      >
        <h3 className="turno-cuando">{diaYHora(turno.inicio, zona)}</h3>
        <p className="turno-que">
          {turno.servicio} con {turno.profesional}
        </p>
        <CambioDeQuienAtiende antes={turno.atendia_antes} ahora={turno.profesional} />
        <NotasDelTurno turno={turno} zona={zona} />
        <ResultadoDelCambio resultado={turno.resultado_cambio} />
      </Talon>
    </li>
  );
}

const DESENLACES: Record<TurnoCancelado["desenlace"], { estado: string; detalle: string | null }> = {
  cancelado: { estado: "Cancelado", detalle: null },
  rechazado: { estado: "Rechazado", detalle: "El local no pudo tomarlo." },
  vencido: { estado: "Vencido", detalle: "No llegaron a confirmarte." },
};

/** Un turno que no salió (cancelado, rechazado o vencido): solo se informa. */
export function FilaAnterior({ turno, zona }: { turno: TurnoCancelado; zona: string }) {
  const instante = instanteDe(turno.inicio);
  const fecha = instante === null ? null : fechaEnZona(instante, zona);
  const { estado, detalle } = DESENLACES[turno.desenlace];
  return (
    <li className="turno-anterior">
      <p>
        <strong>
          {fecha === null ? "—" : `${numeroDeDia(fecha)} ${mesCorto(fecha)}`} · {turno.servicio}
        </strong>
      </p>
      <p className="turno-anterior-nota">con {turno.profesional}</p>
      <p>
        <strong>{estado}.</strong> {detalle}
      </p>
      {turno.motivo !== null && <p>Motivo: {turno.motivo}</p>}
    </li>
  );
}
