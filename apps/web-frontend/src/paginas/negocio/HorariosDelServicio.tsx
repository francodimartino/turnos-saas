import { useEffect, useMemo } from "react";
import { verHuecos } from "../../api/negocios";
import { SelectorDeHorarios } from "../../compartido/horarios/SelectorDeHorarios";
import type { Horario } from "../../compartido/horarios/tipos";
import { useHorarios } from "../../compartido/horarios/useHorarios";

interface Props {
  slug: string;
  servicioId: string;
  /** Debe ser el mismo arreglo mientras no cambie la elección (es dependencia de la consulta). */
  profesionales: readonly { id: string; nombre: string }[];
  zonaHoraria: string;
  elegido: string | null;
  onElegir: (horario: Horario) => void;
  /** Se llama con los horarios libres cada vez que llega una respuesta nueva (debe ser estable entre renders). */
  onActualizados: (horarios: readonly Horario[]) => void;
}

/**
 * Consulta y muestra los horarios del servicio para uno o más profesionales. Quien lo monta le pone una `key` con el
 * servicio y los profesionales: al cambiar cualquiera se descarta todo lo de adentro (día elegido, pedidos en vuelo).
 */
export function HorariosDelServicio({ slug, servicioId, profesionales, zonaHoraria, elegido, onElegir, onActualizados }: Props) {
  const fuentes = useMemo(
    () =>
      profesionales.map((p) => ({
        id: p.id,
        nombre: p.nombre,
        consultar: (rango: { desde: string; hasta: string }, senal: AbortSignal) =>
          verHuecos(slug, { servicioId, profesionalId: p.id, ...rango }, senal),
      })),
    [slug, servicioId, profesionales],
  );
  const { estado, reintentar, verMas } = useHorarios({ fuentes, zonaHoraria });
  useEffect(() => {
    if (estado.tipo === "listo") onActualizados(estado.horarios);
  }, [estado, onActualizados]);
  return <SelectorDeHorarios estado={estado} zonaHoraria={zonaHoraria} elegido={elegido} onElegir={onElegir} onReintentar={reintentar} onVerMas={verMas} />;
}
