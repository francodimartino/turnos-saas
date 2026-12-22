import { useEffect, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import type { Huecos } from "../../api/negocios";
import { ahoraDelServidor } from "../../api/relojDelServidor";
import { mensajeDeErrorDeHorarios } from "./errores";
import { fechaEnZona, instanteDe, msHastaMedianoche, sumarDias } from "./fechas";
import type { EstadoDeHorarios, Horario } from "./tipos";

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

/** De dónde salen los horarios libres: un profesional de un servicio, un turno propio que se quiere mover... */
export interface FuenteDeHorarios {
  /** Identifica a la fuente en `Horario.profesionales` (el id del profesional, el del turno...). */
  id: string;
  /** Nombre para el aviso cuando esta fuente falla y las demás no. */
  nombre: string;
  consultar: (rango: { desde: string; hasta: string }, senal: AbortSignal) => Promise<Huecos>;
}

interface Parametros {
  /** Debe ser el mismo arreglo mientras no cambie la elección (es dependencia de la consulta). */
  fuentes: readonly FuenteDeHorarios[];
  zonaHoraria: string;
}

/**
 * Horarios libres de una o varias fuentes, de hoy a 30 días adelante en el calendario del negocio. "Hoy" sale de la hora del servidor (no del reloj del navegador).
 *
 * Quien lo usa lo monta con una `key` que cambia con la elección: así una respuesta vieja nunca pisa a la nueva (el
 * pedido en vuelo se cancela al desmontar). Si una fuente falla y otras no, se muestran los horarios que llegaron con un
 * aviso; si fallan todas, es un error (con la causa, para quien necesite distinguirla). Al pasar la medianoche del
 * negocio se consulta de nuevo.
 */
export function useHorarios({ fuentes, zonaHoraria }: Parametros): {
  estado: EstadoDeHorarios;
  reintentar: () => void;
} {
  const [hoy, setHoy] = useState(() => fechaEnZona(ahoraDelServidor(), zonaHoraria));
  const [intento, setIntento] = useState(0);
  const [guardado, setGuardado] = useState<{ clave: string; estado: Exclude<EstadoDeHorarios, { tipo: "cargando" }> } | null>(null);
  const clave = `${hoy}|${intento}`;

  useEffect(() => {
    const control = new AbortController();
    const hasta = sumarDias(hoy, DIAS_CONSULTADOS - 1);
    const tareas = fuentes.map((f) => () => f.consultar({ desde: hoy, hasta }, control.signal));
    void correrConLimite<Huecos>(tareas, PEDIDOS_SIMULTANEOS, control.signal).then((resultados) => {
      if (control.signal.aborted) return;
      const juntos: Resultado[] = resultados.map((r) => (r.ok ? { ok: true, huecos: r.valor } : r));
      const buenos = juntos.flatMap((r, i) => (r.ok ? [{ profesionalId: fuentes[i]!.id, huecos: r.huecos }] : []));
      const fallidos = juntos.flatMap((r, i) => (r.ok ? [] : [{ nombre: fuentes[i]!.nombre, error: r.error }]));
      // Con el reloj del navegador desfasado el primer pedido sale fuera de rango, pero su respuesta trae la fecha del
      // servidor: si "hoy" cambió con ella, se vuelve a consultar solo. Si no cambió, el error es otro y se muestra.
      if (fallidos.some((f) => f.error instanceof ErrorApi && f.error.codigo === "fecha_fuera_de_rango")) {
        const corregido = fechaEnZona(ahoraDelServidor(), zonaHoraria);
        if (corregido !== hoy) {
          setHoy(corregido);
          return;
        }
      }
      if (buenos.length === 0) {
        const primero = fallidos[0];
        setGuardado({ clave, estado: { tipo: "error", mensaje: mensajeDeErrorDeHorarios(primero?.error), causa: primero?.error } });
        return;
      }
      const aviso =
        fallidos.length === 0
          ? null
          : `No pudimos consultar los horarios de ${listarNombres(fallidos.map((f) => f.nombre))}: puede que falten algunos.`;
      setGuardado({ clave, estado: { tipo: "listo", horarios: unirHorarios(buenos), hoy, dias: DIAS_CONSULTADOS, aviso } });
    });
    return () => control.abort();
  }, [fuentes, hoy, intento, clave, zonaHoraria]);

  // Al empezar un día nuevo en el negocio, los días mostrados dejan de ser los de hoy.
  useEffect(() => {
    const espera = msHastaMedianoche(ahoraDelServidor(), zonaHoraria) + MARGEN_MEDIANOCHE_MS;
    const temporizador = setTimeout(() => setHoy(fechaEnZona(ahoraDelServidor(), zonaHoraria)), espera);
    return () => clearTimeout(temporizador);
  }, [hoy, zonaHoraria]);

  return {
    estado: guardado !== null && guardado.clave === clave ? guardado.estado : { tipo: "cargando" },
    // Reintentar también recalcula "hoy": si la pantalla quedó abierta de un día para otro, el rango vuelve a ser válido.
    reintentar: () => {
      setHoy(fechaEnZona(ahoraDelServidor(), zonaHoraria));
      setIntento((n) => n + 1);
    },
  };
}

function listarNombres(nombres: readonly string[]): string {
  if (nombres.length <= 1) return nombres[0] ?? "";
  return `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}`;
}
