import { useEffect, useState } from "react";
import { verHuecos, type Huecos } from "../../api/negocios";
import { mensajeDeErrorDeHorarios } from "../../compartido/horarios/errores";
import { fechaEnZona, instanteDe, msHastaMedianoche, sumarDias } from "../../compartido/horarios/fechas";
import type { EstadoDeHorarios, Horario } from "../../compartido/horarios/tipos";

/** Días que abarca la consulta: el máximo que acepta el backend en un pedido, contando hoy. */
export const DIAS_CONSULTADOS = 31;
/** Pedidos al backend que pueden estar en vuelo a la vez cuando se piden los horarios de todo el equipo. */
export const PEDIDOS_SIMULTANEOS = 3;
/** Margen después de la medianoche del negocio para volver a consultar con el día nuevo. */
const MARGEN_MEDIANOCHE_MS = 1_000;

type Resultado = { ok: true; huecos: Huecos } | { ok: false; error: unknown };

/** Corre `tareas` de a `limite` por vez y devuelve cada resultado en el orden de entrada; no arranca más si se cancela. */
export async function correrConLimite<T>(
  tareas: readonly (() => Promise<T>)[],
  limite: number,
  senal: AbortSignal,
): Promise<({ ok: true; valor: T } | { ok: false; error: unknown })[]> {
  const resultados: ({ ok: true; valor: T } | { ok: false; error: unknown })[] = new Array<never>(tareas.length);
  let siguiente = 0;
  const trabajador = async () => {
    while (siguiente < tareas.length && !senal.aborted) {
      const i = siguiente++;
      try {
        resultados[i] = { ok: true, valor: await tareas[i]!() };
      } catch (error) {
        resultados[i] = { ok: false, error };
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(limite, tareas.length) }, trabajador));
  return resultados;
}

/** Junta los horarios de varios profesionales en uno por inicio, recordando quién lo tiene libre. */
export function unirHorarios(porProfesional: readonly { profesionalId: string; huecos: Huecos }[]): Horario[] {
  const porInicio = new Map<number, { inicio: string; fin: string; profesionales: string[] }>();
  for (const { profesionalId, huecos } of porProfesional) {
    for (const hueco of huecos.huecos) {
      const instante = instanteDe(hueco.inicio);
      if (instante === null || instanteDe(hueco.fin) === null) continue;
      const existente = porInicio.get(instante.getTime());
      if (existente === undefined) {
        porInicio.set(instante.getTime(), { inicio: hueco.inicio, fin: hueco.fin, profesionales: [profesionalId] });
      } else if (!existente.profesionales.includes(profesionalId)) {
        existente.profesionales.push(profesionalId);
      }
    }
  }
  return [...porInicio.entries()].sort(([a], [b]) => a - b).map(([, h]) => h);
}

interface Parametros {
  slug: string;
  servicioId: string;
  /** Profesionales a consultar: uno, o todos los del servicio si se eligió "cualquiera". */
  profesionales: readonly { id: string; nombre: string }[];
  zonaHoraria: string;
}

/**
 * Horarios libres de un servicio para uno o varios profesionales, de hoy a 30 días adelante en el calendario del negocio.
 *
 * Quien lo usa lo monta con una `key` que cambia con el servicio y los profesionales: así una respuesta vieja nunca
 * pisa a la nueva (el pedido en vuelo se cancela al desmontar). Si algún profesional falla y otros no, se muestran los
 * horarios que llegaron con un aviso; si fallan todos, es un error. Al pasar la medianoche del negocio se consulta de nuevo.
 */
export function useHorarios({ slug, servicioId, profesionales, zonaHoraria }: Parametros): {
  estado: EstadoDeHorarios;
  reintentar: () => void;
} {
  const [hoy, setHoy] = useState(() => fechaEnZona(new Date(), zonaHoraria));
  const [intento, setIntento] = useState(0);
  const [guardado, setGuardado] = useState<{ clave: string; estado: Exclude<EstadoDeHorarios, { tipo: "cargando" }> } | null>(null);
  const clave = `${hoy}|${intento}`;

  useEffect(() => {
    const control = new AbortController();
    const hasta = sumarDias(hoy, DIAS_CONSULTADOS - 1);
    const tareas = profesionales.map(
      (p) => () => verHuecos(slug, { servicioId, profesionalId: p.id, desde: hoy, hasta }, control.signal),
    );
    void correrConLimite<Huecos>(tareas, PEDIDOS_SIMULTANEOS, control.signal).then((resultados) => {
      if (control.signal.aborted) return;
      const juntos: Resultado[] = resultados.map((r) => (r.ok ? { ok: true, huecos: r.valor } : r));
      const buenos = juntos.flatMap((r, i) => (r.ok ? [{ profesionalId: profesionales[i]!.id, huecos: r.huecos }] : []));
      const fallidos = juntos.flatMap((r, i) => (r.ok ? [] : [{ nombre: profesionales[i]!.nombre, error: r.error }]));
      if (buenos.length === 0) {
        const primero = fallidos[0];
        setGuardado({ clave, estado: { tipo: "error", mensaje: mensajeDeErrorDeHorarios(primero?.error) } });
        return;
      }
      const aviso =
        fallidos.length === 0
          ? null
          : `No pudimos consultar los horarios de ${listarNombres(fallidos.map((f) => f.nombre))}: puede que falten algunos.`;
      setGuardado({ clave, estado: { tipo: "listo", horarios: unirHorarios(buenos), hoy, dias: DIAS_CONSULTADOS, aviso } });
    });
    return () => control.abort();
  }, [slug, servicioId, profesionales, hoy, intento, clave]);

  // Al empezar un día nuevo en el negocio, los días mostrados dejan de ser los de hoy.
  useEffect(() => {
    const espera = msHastaMedianoche(new Date(), zonaHoraria) + MARGEN_MEDIANOCHE_MS;
    const temporizador = setTimeout(() => setHoy(fechaEnZona(new Date(), zonaHoraria)), espera);
    return () => clearTimeout(temporizador);
  }, [hoy, zonaHoraria]);

  return {
    estado: guardado !== null && guardado.clave === clave ? guardado.estado : { tipo: "cargando" },
    // Reintentar también recalcula "hoy": si la pantalla quedó abierta de un día para otro, el rango vuelve a ser válido.
    reintentar: () => {
      setHoy(fechaEnZona(new Date(), zonaHoraria));
      setIntento((n) => n + 1);
    },
  };
}

function listarNombres(nombres: readonly string[]): string {
  if (nombres.length <= 1) return nombres[0] ?? "";
  return `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}`;
}
