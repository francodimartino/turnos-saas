import { useEffect, useState } from "react";
import type { HorarioOcupado } from "../../../api/cliente";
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
  /** A quién se le pidió el horario que se ocupó. */
  pedido: string;
  /** Las alternativas que mandó el servidor; `null` para buscarlas entre los horarios libres. */
  delServidor: HorarioOcupado | null;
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
export function HojaDeOcupado({ slug, servicioId, profesionales, equipo, ocupado, pedido, delServidor, zona, onElegir, onVerTodos, onCerrar }: Props) {
  const [alternativas, setAlternativas] = useState<Horario[] | "error" | null>(null);
  useEffect(() => {
    if (delServidor !== null) return;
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
  }, [slug, servicioId, profesionales, ocupado, zona, delServidor]);

  const nombreDe = (id: string) => equipo.find((p) => p.id === id)?.nombre;
  // El nombre va en cada hora con "cualquiera" y siempre que no sea de quien la persona eligió; tocarla reserva con él.
  const opcion = (horario: Horario, id: string | undefined, nombre: string | undefined) => {
    const hora = rotuloDe(horario, ocupado, zona);
    const conNombre = id !== undefined && nombre !== undefined && (profesionales.length > 1 || id !== profesionales[0] || delServidor?.deOtros === true);
    return { rotulo: conNombre ? `${hora} con ${nombre}` : hora, horario: id === undefined ? horario : { ...horario, profesionales: [id] } };
  };
  const opciones =
    delServidor !== null
      ? delServidor.alternativas.map((a) => opcion({ inicio: a.inicio, fin: a.fin, profesionales: [a.profesionalId] }, a.profesionalId, a.profesional))
      : Array.isArray(alternativas)
        ? alternativas.map((h) => {
            const id = profesionales.length > 1 ? h.profesionales[0] : undefined;
            return opcion(h, id, id === undefined ? undefined : nombreDe(id));
          })
        : null;

  return (
    <Hoja titulo="Uy, ese horario se acaba de ocupar." alCerrar={onCerrar}>
      {opciones === null && alternativas !== "error" && <p role="status">Buscando otros horarios…</p>}
      {opciones === null && alternativas === "error" && <p role="alert">No pudimos buscar otros horarios.</p>}
      {opciones?.length === 0 && <p role="status">No encontramos otro horario libre cercano.</p>}
      {opciones !== null && opciones.length > 0 && (
        <>
          <p>{delServidor?.deOtros === true ? `${nombreDe(pedido) ?? "Esa persona"} no tiene horarios libres. ¿Querés con otra persona?` : "Probá con estos:"}</p>
          <div className="hoja-horas">
            {opciones.map(({ rotulo, horario }) => (
              <button key={`${horario.inicio}-${horario.profesionales[0]}`} type="button" className="hoja-hora" onClick={() => onElegir(horario)}>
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
