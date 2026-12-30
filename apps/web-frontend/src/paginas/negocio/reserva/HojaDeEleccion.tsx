import type { Negocio } from "../../../api/negocios";
import { fechaEnZona, fechaLarga, horaEnZona, instanteDe } from "../../../compartido/horarios/fechas";
import { SelectorDeHorarios, VerMasFechas } from "../../../compartido/horarios/SelectorDeHorarios";
import type { EstadoDeHorarios, Horario } from "../../../compartido/horarios/tipos";
import { Hoja } from "../../../compartido/talon/Hoja";
import { formatearDuracion, formatearPrecio } from "../formatos";
import type { Servicio } from "./turno";

/** `"cualquiera"` pide los horarios de todo el equipo del servicio. */
export const CUALQUIERA = "cualquiera";

/** Qué palabra de la frase se está eligiendo (o la lista completa). */
export type Palabra = "servicio" | "profesional" | "dia" | "hora" | "todos";

const TITULOS: Record<Palabra, string> = {
  servicio: "¿Qué te hacés?",
  profesional: "¿Con quién?",
  dia: "¿Qué día?",
  hora: "¿A qué hora?",
  todos: "Todos los horarios",
};

interface Props {
  palabra: Palabra;
  negocio: Negocio;
  servicio: Servicio;
  equipo: readonly { id: string; nombre: string }[];
  profesionalId: string;
  estado: EstadoDeHorarios;
  zona: string;
  horario: Horario | null;
  onCerrar: () => void;
  onServicio: (servicio: Servicio) => void;
  onProfesional: (id: string) => void;
  onHorario: (horario: Horario) => void;
  onReintentar: () => void;
  onVerMas: () => void;
}

interface ConHora {
  horario: Horario;
  fecha: string;
  hora: string;
}

/** La hoja que abre cada palabra de la frase, con todas las opciones disponibles. */
export function HojaDeEleccion(props: Props) {
  const { palabra, negocio, servicio, equipo, profesionalId, estado, zona, horario, onCerrar } = props;

  const libres: ConHora[] =
    estado.tipo !== "listo"
      ? []
      : estado.horarios.flatMap((h) => {
          const instante = instanteDe(h.inicio);
          return instante === null ? [] : [{ horario: h, fecha: fechaEnZona(instante, zona), hora: horaEnZona(instante, zona) }];
        });
  const elegido = libres.find((l) => horario !== null && instanteDe(l.horario.inicio)?.getTime() === instanteDe(horario.inicio)?.getTime());
  const fecha = elegido?.fecha ?? libres[0]?.fecha;

  const opcion = (clave: string, seleccionada: boolean, onClick: () => void, titulo: string, detalle?: string, deshabilitada = false) => (
    <button key={clave} type="button" className="hoja-opcion" aria-pressed={seleccionada} disabled={deshabilitada} onClick={onClick}>
      <span className="hoja-opcion-titulo">{titulo}</span>
      {detalle !== undefined && <span className="hoja-opcion-detalle">{detalle}</span>}
    </button>
  );

  const contenido = () => {
    if (palabra === "servicio") {
      return (
        <div className="hoja-lista">
          {negocio.servicios.map((s) => {
            const sinEquipo = !negocio.profesionales.some((p) => s.profesionales.includes(p.id));
            return opcion(
              s.id,
              s.id === servicio.id,
              () => props.onServicio(s),
              s.nombre,
              `${formatearDuracion(s.duracion_minutos)} · ${formatearPrecio(s.precio)}${sinEquipo ? " · Sin profesionales por ahora" : ""}`,
              sinEquipo,
            );
          })}
        </div>
      );
    }
    if (palabra === "profesional") {
      return (
        <div className="hoja-lista">
          {equipo.length > 1 &&
            opcion(CUALQUIERA, profesionalId === CUALQUIERA, () => props.onProfesional(CUALQUIERA), "Cualquiera", "Ver los horarios de todo el equipo")}
          {equipo.map((p) => opcion(p.id, profesionalId === p.id, () => props.onProfesional(p.id), p.nombre))}
        </div>
      );
    }
    if (palabra === "todos") {
      return (
        <SelectorDeHorarios
          estado={estado}
          zonaHoraria={zona}
          elegido={horario?.inicio ?? null}
          onElegir={props.onHorario}
          onReintentar={props.onReintentar}
          onVerMas={props.onVerMas}
        />
      );
    }
    if (estado.tipo === "cargando") return <p role="status">Buscando horarios…</p>;
    if (estado.tipo === "error") {
      return (
        <>
          <p role="alert">{estado.mensaje}</p>
          <button type="button" className="hoja-hora" onClick={props.onReintentar}>
            Reintentar
          </button>
        </>
      );
    }
    if (palabra === "dia") {
      return (
        <>
          {libres.length === 0 && <p>No hay horarios libres en los próximos {estado.dias} días.</p>}
          <div className="hoja-lista">
            {[...new Set(libres.map((l) => l.fecha))].map((dia) => {
              const delDia = libres.filter((l) => l.fecha === dia);
              // Al cambiar de día se conserva la hora, si ese día también la tiene.
              const destino = delDia.find((l) => l.hora === elegido?.hora) ?? delDia[0]!;
              return opcion(
                dia,
                dia === elegido?.fecha,
                () => {
                  props.onHorario(destino.horario);
                  onCerrar();
                },
                fechaLarga(dia),
              );
            })}
          </div>
          <VerMasFechas masFechas={estado.masFechas} hoy={estado.hoy} onVerMas={props.onVerMas} />
        </>
      );
    }
    return (
      <>
        {fecha === undefined ? <p>No hay horarios libres.</p> : <p>{fechaLarga(fecha)}</p>}
        <div className="hoja-horas">
          {libres
            .filter((l) => l.fecha === fecha)
            .map((l) => (
              <button
                key={l.horario.inicio}
                type="button"
                className="hoja-hora"
                aria-pressed={l === elegido}
                onClick={() => {
                  props.onHorario(l.horario);
                  onCerrar();
                }}
              >
                {l.hora}
              </button>
            ))}
        </div>
      </>
    );
  };

  return (
    <Hoja titulo={TITULOS[palabra]} alCerrar={onCerrar}>
      {contenido()}
    </Hoja>
  );
}
