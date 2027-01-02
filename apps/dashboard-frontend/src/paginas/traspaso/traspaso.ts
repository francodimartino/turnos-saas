/* Las cuentas de pasar turnos: quién puede, qué se manda y qué se cuenta después. */
import { pasarTurnos, TANDA, type Asignacion, type ResultadoDePasar, type TurnoFuturo } from "../../api/bajas";
import { quedoSinSaber } from "../../compartido/useSinSaber";

/** Lo elegido por turno: el id de la persona. */
export type Elegidos = Readonly<Record<string, string>>;

/** Solo vale lo elegido que todavía se puede: una lista nueva puede traer menos gente libre. */
export function asignacionesDe(lista: readonly TurnoFuturo[], elegidos: Elegidos): Asignacion[] {
  return lista.flatMap((t) => {
    const destino = elegidos[t.id];
    return t.pueden_tomarlo.some((p) => p.id === destino) ? [{ turno_id: t.id, profesional_id: destino as string }] : [];
  });
}

/** Cada persona que puede tomar alguno, con cuántos de la lista. */
export function candidatos(lista: readonly TurnoFuturo[]): { id: string; name: string; puede: number }[] {
  const porId = new Map<string, { id: string; name: string; puede: number }>();
  for (const t of lista) {
    for (const p of t.pueden_tomarlo) {
      const antes = porId.get(p.id);
      porId.set(p.id, { id: p.id, name: p.name, puede: (antes?.puede ?? 0) + 1 });
    }
  }
  return [...porId.values()];
}

export interface Envio {
  pasados: ResultadoDePasar["pasados"];
  noPasados: ResultadoDePasar["no_pasados"];
  /** El error que cortó el envío, si una tanda falló: las siguientes no se mandaron. */
  corte: { error: unknown } | null;
}

/**
 * Una tanda. Si no se sabe qué pasó, se repite una sola vez: es el mismo contenido y lleva la misma clave, así que no
 * pasa nada dos veces y el servidor devuelve lo que guardó, con quién se quedó sin aviso.
 */
async function pasarTanda(profesionalId: string, tanda: Asignacion[]): Promise<ResultadoDePasar> {
  try {
    return await pasarTurnos(profesionalId, tanda);
  } catch (error) {
    if (!quedoSinSaber(error)) throw error;
    try {
      return await pasarTurnos(profesionalId, tanda);
    } catch {
      // Lo que dijo la repetición no aclara qué pasó la primera vez.
      throw error;
    }
  }
}

/** Manda de a `TANDA`, una tras otra. Nunca lanza: lo que ya salió se conserva. */
export async function pasarEnTandas(profesionalId: string, asignaciones: readonly Asignacion[]): Promise<Envio> {
  const envio: Envio = { pasados: [], noPasados: [], corte: null };
  for (let i = 0; i < asignaciones.length; i += TANDA) {
    try {
      const r = await pasarTanda(profesionalId, asignaciones.slice(i, i + TANDA));
      envio.pasados.push(...r.pasados);
      envio.noPasados.push(...r.no_pasados);
    } catch (error) {
      envio.corte = { error };
      break;
    }
  }
  return envio;
}

/** Los clientes que no reciben el aviso, por nombre (a los anonimizados no hay cómo avisarles). */
export function sinAviso(pasados: ResultadoDePasar["pasados"], lista: readonly TurnoFuturo[]): string[] {
  return pasados
    .filter((p) => p.aviso === "sin_canal")
    .map((p) => lista.find((t) => t.id === p.turno_id)?.customer_name ?? "Sin nombre");
}
