import { useEffect, useMemo, type RefObject } from "react";
import { verHuecos } from "../../api/negocios";
import type { EstadoDeHorarios } from "../../compartido/horarios/tipos";
import { useHorarios } from "../../compartido/horarios/useHorarios";

export interface AccionesDeHorarios {
  reintentar: () => void;
  verMas: () => void;
}

interface Props {
  slug: string;
  servicioId: string;
  /** Debe ser el mismo arreglo mientras no cambie la elección (es dependencia de la consulta). */
  profesionales: readonly { id: string; nombre: string }[];
  zonaHoraria: string;
  /** Recibe cada estado nuevo de la consulta (debe ser estable entre renders). */
  onEstado: (estado: EstadoDeHorarios) => void;
  /** Donde quedan "reintentar" y "ver más fechas". */
  accionesRef: RefObject<AccionesDeHorarios | null>;
}

/**
 * Consulta los horarios del servicio para uno o más profesionales y se los pasa a quien dibuja la frase. No pinta nada.
 * Quien lo monta le pone una `key` con el servicio y los profesionales: al cambiar cualquiera se descarta todo lo de
 * adentro (lo pedido y los pedidos en vuelo).
 */
export function HorariosDelServicio({ slug, servicioId, profesionales, zonaHoraria, onEstado, accionesRef }: Props) {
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
    accionesRef.current = { reintentar, verMas };
  });
  useEffect(() => {
    onEstado(estado);
  }, [estado, onEstado]);
  return null;
}
