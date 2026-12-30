import { verHuecos } from "../../../api/negocios";
import { ahoraDelServidor } from "../../../api/relojDelServidor";
import { fechaEnZona, instanteDe, sumarDias } from "../../../compartido/horarios/fechas";
import type { Horario } from "../../../compartido/horarios/tipos";
import { correrConLimite, DIAS_CONSULTADOS, PEDIDOS_SIMULTANEOS, unirHorarios } from "../../../compartido/horarios/useHorarios";

const CUANTAS = 3;

/** Los horarios libres más cercanos al que se ocupó: primero los del mismo día, y se muestran en orden. */
export function masCercanos(horarios: readonly Horario[], ocupado: string, zona: string, cuantos = CUANTAS): Horario[] {
  const instante = instanteDe(ocupado);
  if (instante === null) return [];
  const dia = fechaEnZona(instante, zona);
  const cuando = (h: Horario) => instanteDe(h.inicio)?.getTime() ?? 0;
  const otroDia = (h: Horario) => (fechaEnZona(new Date(cuando(h)), zona) === dia ? 0 : 1);
  return horarios
    .filter((h) => cuando(h) !== instante.getTime())
    .sort((a, b) => otroDia(a) - otroDia(b) || Math.abs(cuando(a) - instante.getTime()) - Math.abs(cuando(b) - instante.getTime()))
    .slice(0, cuantos)
    .sort((a, b) => cuando(a) - cuando(b));
}

/** Vuelve a pedir los horarios libres del servicio con esos profesionales y devuelve los más cercanos al ocupado. */
export async function buscarAlternativas(
  pedido: { slug: string; servicioId: string; profesionales: readonly string[]; ocupado: string; zona: string },
  senal: AbortSignal,
): Promise<Horario[]> {
  const desde = fechaEnZona(ahoraDelServidor(), pedido.zona);
  const rango = { desde, hasta: sumarDias(desde, DIAS_CONSULTADOS - 1) };
  const respuestas = await correrConLimite(
    pedido.profesionales.map((profesionalId) => async () => ({
      profesionalId,
      huecos: await verHuecos(pedido.slug, { servicioId: pedido.servicioId, profesionalId, ...rango }, senal),
    })),
    PEDIDOS_SIMULTANEOS,
    senal,
  );
  const buenas = respuestas.flatMap((r) => (r?.ok ? [r.valor] : []));
  if (buenas.length === 0) throw new Error("sin horarios");
  return masCercanos(unirHorarios(buenas), pedido.ocupado, pedido.zona);
}
