import { SelectorDeHorarios } from "../../compartido/horarios/SelectorDeHorarios";
import type { Horario } from "../../compartido/horarios/tipos";
import { useHorarios } from "./useHorarios";

interface Props {
  slug: string;
  servicioId: string;
  /** Debe ser el mismo arreglo mientras no cambie la elección (es dependencia de la consulta). */
  profesionales: readonly { id: string; nombre: string }[];
  zonaHoraria: string;
  elegido: string | null;
  onElegir: (horario: Horario) => void;
}

/**
 * Consulta y muestra los horarios del servicio para uno o más profesionales. Quien lo monta le pone una `key` con el
 * servicio y los profesionales: al cambiar cualquiera se descarta todo lo de adentro (día elegido, pedidos en vuelo).
 */
export function HorariosDelServicio({ slug, servicioId, profesionales, zonaHoraria, elegido, onElegir }: Props) {
  const { estado, reintentar } = useHorarios({ slug, servicioId, profesionales, zonaHoraria });
  return <SelectorDeHorarios estado={estado} zonaHoraria={zonaHoraria} elegido={elegido} onElegir={onElegir} onReintentar={reintentar} />;
}
