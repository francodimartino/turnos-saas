import { Boton } from "../../compartido/ui/Boton";
import { Talon } from "../../compartido/ui/Talon";
import { diaCorto, diaDe, horaDe } from "../../compartido/turnos/fechas";
import type { HuecoDeAgenda } from "./huecos";

interface Props {
  hueco: HuecoDeAgenda;
  diaVisible: string;
  puedeGestionar: boolean;
  /** Ya se le escribió a toda la gente que esperaba. */
  avisada: boolean;
  alOfrecer: () => void;
}

function espera(n: number): string {
  if (n === 0) return "No hay nadie en lista de espera para este hueco.";
  const gente = n === 1 ? "Hay 1 persona" : `Hay ${n} personas`;
  return `${gente} en lista de espera. El primero que confirme se lo queda.`;
}

/** El talón de un hueco libre: cuánto dura, con quién y a cuánta gente se le puede ofrecer. */
export function DetalleHueco({ hueco, diaVisible, puedeGestionar, avisada, alOfrecer }: Props) {
  const dia = diaDe(hueco.start_at);
  const pie = puedeGestionar && (hueco.ofrecible || avisada) && (
    // Ya avisada sigue pudiendo tomar el foco: al cerrar la hoja vuelve acá.
    <Boton variante="cliente" aria-disabled={avisada || undefined} onClick={avisada ? undefined : alOfrecer}>
      {avisada ? "Lista de espera avisada" : "Ofrecer este hueco"}
    </Boton>
  );
  return (
    <Talon variante="detalle" pie={pie} className="turno-talon">
      <p className="turno-rango">
        {dia !== diaVisible && `${diaCorto(dia)} · `}
        {horaDe(hueco.start_at)} a {horaDe(hueco.end_at)} · con {hueco.professional_name}
      </p>
      <h2 className="turno-nombre">Hueco libre</h2>
      <p className="turno-servicio voz">Sin reservar</p>
      <p className="turno-meta">{espera(hueco.personas_en_espera)}</p>
      {hueco.personas_en_espera > 0 && !hueco.ofrecible && <p className="turno-meta">Este hueco ya no se puede ofrecer.</p>}
    </Talon>
  );
}
