import { useEffect, useState } from "react";
import { fechaEnZona, horaEnZona, instanteDe, diaCorto, numeroDeDia } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { Hoja } from "../../../compartido/talon/Hoja";
import { buscarAlternativas } from "./alternativas";

interface Props {
  slug: string;
  servicioId: string;
  /** Los que la persona aceptó: el que eligió, o todo el equipo si eligió "cualquiera". Solo de ellos se ofrecen horarios. */
  profesionales: readonly string[];
  /** Cómo se llama cada uno: con "cualquiera", cada horario dice con quién es. */
  equipo: readonly { id: string; nombre: string }[];
  ocupado: string;
  zona: string;
  onElegir: (horario: Horario) => void;
  onVerTodos: () => void;
  onCerrar: () => void;
}

/** El texto de un horario: la hora, con el día adelante si no es el del que se ocupó. */
function rotuloDe(horario: Horario, ocupado: string, zona: string): string {
  const instante = instanteDe(horario.inicio)!;
  const fecha = fechaEnZona(instante, zona);
  const hora = horaEnZona(instante, zona);
  const otra = instanteDe(ocupado);
  return otra !== null && fechaEnZona(otra, zona) === fecha ? hora : `${diaCorto(fecha)} ${numeroDeDia(fecha)} · ${hora}`;
}

/** "Uy, ese horario se acaba de ocupar": los tres libres más cercanos; elegir uno confirma sin pedir otro código. */
export function HojaDeOcupado({ slug, servicioId, profesionales, equipo, ocupado, zona, onElegir, onVerTodos, onCerrar }: Props) {
  const [alternativas, setAlternativas] = useState<Horario[] | "error" | null>(null);
  useEffect(() => {
    const control = new AbortController();
    buscarAlternativas({ slug, servicioId, profesionales, ocupado, zona }, control.signal).then(
      (libres) => {
        if (!control.signal.aborted) setAlternativas(libres);
      },
      () => {
        if (!control.signal.aborted) setAlternativas("error");
      },
    );
    return () => control.abort();
    // Los profesionales no cambian mientras la hoja está abierta.
  }, [slug, servicioId, profesionales, ocupado, zona]);

  /** Con "cualquiera", la hora va con un nombre y al tocarla se reserva con esa persona. */
  const opcion = (h: Horario) => {
    const id = profesionales.length > 1 ? h.profesionales[0] : undefined;
    const nombre = equipo.find((p) => p.id === id)?.nombre;
    const hora = rotuloDe(h, ocupado, zona);
    return id === undefined || nombre === undefined
      ? { rotulo: hora, horario: h }
      : { rotulo: `${hora} con ${nombre}`, horario: { ...h, profesionales: [id] } };
  };

  return (
    <Hoja titulo="Uy, ese horario se acaba de ocupar." onCerrar={onCerrar}>
      {alternativas === null && <p role="status">Buscando otros horarios…</p>}
      {alternativas === "error" && <p role="alert">No pudimos buscar otros horarios.</p>}
      {Array.isArray(alternativas) && alternativas.length === 0 && <p role="status">No encontramos otro horario libre cercano.</p>}
      {Array.isArray(alternativas) && alternativas.length > 0 && (
        <>
          <p>Probá con estos:</p>
          <div className="hoja-horas">
            {alternativas.map(opcion).map(({ rotulo, horario }) => (
              <button key={horario.inicio} type="button" className="hoja-hora" onClick={() => onElegir(horario)}>
                {rotulo}
              </button>
            ))}
          </div>
        </>
      )}
      <button type="button" className="hoja-hora hoja-todos" onClick={onVerTodos}>
        Ver todos los horarios
      </button>
    </Hoja>
  );
}
