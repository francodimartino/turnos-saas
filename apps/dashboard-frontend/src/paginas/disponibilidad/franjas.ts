import type { ReglaDisponibilidad } from "../../api/catalogo";
import { horaCorta } from "../../compartido/formato";

/**
 * Los horarios de un profesional mientras se editan. Cada franja es una regla semanal: con `id`, una ya guardada; sin
 * `id`, una que se va a crear al tocar "Guardar horarios".
 */
export interface Franja {
  /** Identidad en pantalla: no cambia cuando la franja se guarda. */
  clave: string;
  id: string | null;
  /** `day_of_week` del backend (0 = domingo). */
  dia: number;
  /** "HH:MM", hora local del negocio. */
  desde: string;
  hasta: string;
}

/** La semana como se muestra: de lunes a domingo. */
export const ORDEN_SEMANA = [1, 2, 3, 4, 5, 6, 0] as const;
/** Índice = `day_of_week`. */
export const DIAS = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"] as const;
export const DIAS_CORTOS = ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"] as const;
export const HORARIO_INICIAL = { desde: "09:00", hasta: "18:00" };

export const aFranja = (r: ReglaDisponibilidad): Franja => ({
  clave: r.id,
  id: r.id,
  dia: r.day_of_week,
  desde: horaCorta(r.start_time),
  hasta: horaCorta(r.end_time),
});

const mismoHorario = (a: Franja, b: Franja) => a.dia === b.dia && a.desde === b.desde && a.hasta === b.hasta;

/** "09:00" → "9:00". */
export const horaLegible = (hora: string) => hora.replace(/^0/, "");
export const rotuloDe = (f: Franja) => `${horaLegible(f.desde)} a ${horaLegible(f.hasta)}`;

export const franjasDelDia = (franjas: readonly Franja[], dia: number) =>
  franjas.filter((f) => f.dia === dia).sort((a, b) => a.desde.localeCompare(b.desde) || a.hasta.localeCompare(b.hasta));

/** Una franja sin guardar igual a una guardada que nadie ocupa es esa misma: quitar y volver a poner no es un cambio. */
export function adoptar(borrador: readonly Franja[], base: readonly Franja[]): Franja[] {
  const ocupados = new Set(borrador.map((f) => f.id));
  return borrador.map((f) => {
    if (f.id !== null) return f;
    const igual = base.find((b) => !ocupados.has(b.id) && mismoHorario(b, f));
    if (igual === undefined) return f;
    ocupados.add(igual.id);
    return { ...f, id: igual.id };
  });
}

export interface Pendientes {
  altas: Franja[];
  cambios: Franja[];
  bajas: Franja[];
}

/** Lo que hay que pedirle al servidor para que lo guardado (`base`) quede como el borrador. */
export function pendientes(borrador: readonly Franja[], base: readonly Franja[]): Pendientes {
  const enBorrador = new Set(borrador.map((f) => f.id));
  return {
    altas: borrador.filter((f) => f.id === null),
    cambios: borrador.filter((f) => base.some((b) => b.id === f.id && !mismoHorario(b, f))),
    bajas: base.filter((b) => !enBorrador.has(b.id)),
  };
}

export const hayPendientes = (p: Pendientes) => p.altas.length + p.cambios.length + p.bajas.length > 0;

/** Algo que otra persona hizo sobre una franja que acá también se había tocado. */
export type Cruce =
  /** Las dos la cambiaron: en la pantalla queda la de acá. */
  | { tipo: "cambiada"; mia: Franja; ajena: Franja }
  /** Acá se cambió y la otra persona la quitó: en la pantalla queda la de acá, para crear de nuevo. */
  | { tipo: "quitada"; mia: Franja }
  /** Acá se quitó y la otra persona la cambió: vuelve a la pantalla la ajena. */
  | { tipo: "devuelta"; ajena: Franja };

/**
 * Después de un guardado a medias: junta lo escrito con lo que el servidor tiene ahora, comparando cada franja con la
 * que había antes (`antes`). La que no se tocó acá queda como esté en el servidor (cambiada o quitada por otra
 * persona). Lo que sí se tocó sigue pendiente, y si la otra persona tocó lo mismo se informa como cruce: nada se pisa
 * ni se quita sin que se haya dicho. Lo que ya se guardó (aunque no haya llegado la respuesta) deja de estar
 * pendiente, y lo que otra persona agregó se conserva.
 */
export function rebasar(
  borrador: readonly Franja[],
  antes: readonly Franja[],
  ahora: readonly Franja[],
): { borrador: Franja[]; cruces: Cruce[] } {
  const cruces: Cruce[] = [];
  const escritas = borrador.flatMap((mia): Franja[] => {
    if (mia.id === null) return [mia];
    const previa = antes.find((f) => f.id === mia.id);
    const ajena = ahora.find((f) => f.id === mia.id);
    const tocada = previa === undefined || !mismoHorario(mia, previa);
    if (ajena === undefined) {
      if (!tocada) return [];
      cruces.push({ tipo: "quitada", mia });
      return [{ ...mia, id: null }];
    }
    if (!tocada) return [{ ...ajena, clave: mia.clave }];
    if (previa !== undefined && !mismoHorario(ajena, previa) && !mismoHorario(ajena, mia)) {
      cruces.push({ tipo: "cambiada", mia, ajena });
    }
    return [mia];
  });
  const propias = adoptar(escritas, ahora);
  const presentes = new Set(propias.map((f) => f.id));
  const sumadas = ahora.filter((ajena) => {
    if (presentes.has(ajena.id)) return false;
    const previa = antes.find((f) => f.id === ajena.id);
    if (previa === undefined) return true;
    // Se había quitado acá: sigue quitada salvo que la otra persona la haya cambiado.
    if (mismoHorario(previa, ajena)) return false;
    cruces.push({ tipo: "devuelta", ajena });
    return true;
  });
  return { borrador: [...propias, ...sumadas], cruces };
}

const conDia = (f: Franja) => `${(DIAS[f.dia] ?? "").toLowerCase()} ${rotuloDe(f)}`;

export function textoDelCruce(c: Cruce): string {
  if (c.tipo === "cambiada") {
    return `Otra persona dejó ese horario en ${conDia(c.ajena)}. En la pantalla está el tuyo, ${conDia(c.mia)}: si guardás, queda el tuyo.`;
  }
  if (c.tipo === "quitada") return `Otra persona quitó un horario que cambiaste. Si guardás, se crea ${conDia(c.mia)}.`;
  return `Otra persona cambió un horario que quitaste y volvió a la pantalla: ${conDia(c.ajena)}. Si no va, quitalo de nuevo.`;
}

/** Prender un día devuelve lo que tenía guardado; si no tenía nada, un horario de 9 a 18. */
export function conDiaEncendido(borrador: readonly Franja[], base: readonly Franja[], dia: number, clave: string): Franja[] {
  const guardadas = franjasDelDia(base, dia).filter((b) => !borrador.some((f) => f.id === b.id));
  const nuevas = guardadas.length > 0 ? guardadas : [{ clave, id: null, dia, ...HORARIO_INICIAL }];
  return adoptar([...borrador, ...nuevas], base);
}
