import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type Negocio = Esquemas["NegocioOut"];

/**
 * `GET /negocios/{slug}`. Con un slug anterior el backend responde 301 y el navegador sigue solo hasta el vigente:
 * `Negocio.slug` es siempre la dirección vigente, que puede diferir de la pedida.
 */
export function verNegocio(slug: string, senal?: AbortSignal): Promise<Negocio> {
  return solicitar<Negocio>(`/negocios/${encodeURIComponent(slug)}`, { senal });
}

/** La parte común de los horarios libres: zona y huecos (sin los avisos del límite de reserva). */
export type Huecos = Pick<Esquemas["HuecosMoverOut"], "zona_horaria" | "huecos">;
/** Horarios libres para mover un turno: además dice si la ventana llegó al último día reservable. */
export type HuecosParaMover = Esquemas["HuecosMoverOut"];
/** Los horarios de la página del negocio: además dicen si la ventana ya llegó al último día que se puede reservar. */
export type HuecosNegocio = Esquemas["HuecosNegocioOut"];

export interface ConsultaDeHuecos {
  servicioId: string;
  profesionalId: string;
  /** Primer día (`AAAA-MM-DD`, calendario del negocio). */
  desde: string;
  /** Último día incluido (`AAAA-MM-DD`). */
  hasta: string;
}

/**
 * `GET /negocios/{slug}/huecos`: los horarios libres de un profesional para un servicio. El backend acepta hasta 31
 * días por pedido, desde hoy y hasta el límite de anticipación de cada negocio (`limite_alcanzado` avisa cuando la
 * ventana llega a ese último día y `ultima_fecha` dice cuál es), y exige un profesional.
 */
export function verHuecos(slug: string, consulta: ConsultaDeHuecos, senal?: AbortSignal): Promise<HuecosNegocio> {
  return solicitar<HuecosNegocio>(`/negocios/${encodeURIComponent(slug)}/huecos`, {
    consulta: {
      servicio_id: consulta.servicioId,
      profesional_id: consulta.profesionalId,
      desde: consulta.desde,
      hasta: consulta.hasta,
    },
    senal,
  });
}
