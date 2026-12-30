import type { HorarioOcupado } from "../../../api/cliente";
import { diaCorto, fechaEnZona, horaEnZona, instanteDe, numeroDeDia } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { Hoja } from "./talon/Hoja";

interface Props {
  /** Los nombres, para decir quién no tiene horarios. */
  equipo: readonly { id: string; nombre: string }[];
  ocupado: string;
  /** A quién se le pidió el horario que se ocupó; `null` con "cualquiera". */
  pedido: string | null;
  /** Lo que acompañó al 409; `null` si no vino. */
  respuesta: HorarioOcupado | null;
  zona: string;
  onElegir: (horario: Horario) => void;
  onVerTodos: () => void;
  onCerrar: () => void;
}

/** El texto de un horario: la hora, con el día adelante si no es el del que se ocupó. */
function rotuloDe(inicio: string, ocupado: string, zona: string): string {
  const instante = instanteDe(inicio);
  if (instante === null) return inicio;
  const fecha = fechaEnZona(instante, zona);
  const hora = horaEnZona(instante, zona);
  const otra = instanteDe(ocupado);
  return otra !== null && fechaEnZona(otra, zona) === fecha ? hora : `${diaCorto(fecha)} ${numeroDeDia(fecha)} · ${hora}`;
}

/** "Uy, ese horario se acaba de ocupar": las alternativas del servidor; elegir una confirma sin pedir otro código. */
export function HojaDeOcupado({ equipo, ocupado, pedido, respuesta, zona, onElegir, onVerTodos, onCerrar }: Props) {
  const alternativas = respuesta?.alternativas ?? [];
  const deOtros = pedido !== null && respuesta?.deOtros === true;
  return (
    <Hoja titulo="Uy, ese horario se acaba de ocupar." alCerrar={onCerrar}>
      {alternativas.length === 0 && <p role="status">No encontramos otro horario libre cercano.</p>}
      {alternativas.length > 0 && (
        <>
          <p>{deOtros ? `${equipo.find((p) => p.id === pedido)?.nombre ?? "Esa persona"} no tiene horarios libres. ¿Querés con otra persona?` : "Probá con estos:"}</p>
          <div className="hoja-horas">
            {alternativas.map((a) => {
              const hora = rotuloDe(a.inicio, ocupado, zona);
              // El nombre va con "cualquiera" y siempre que no sea de quien la persona eligió: tocarlo reserva con él.
              return (
                <button
                  key={`${a.inicio}-${a.profesionalId}`}
                  type="button"
                  className="hoja-hora"
                  onClick={() => onElegir({ inicio: a.inicio, fin: a.fin, profesionales: [a.profesionalId] })}
                >
                  {deOtros || a.profesionalId !== pedido ? `${hora} con ${a.profesional}` : hora}
                </button>
              );
            })}
          </div>
        </>
      )}
      <button type="button" className="hoja-hora hoja-todos" onClick={onVerTodos}>
        Ver todos los horarios
      </button>
    </Hoja>
  );
}
