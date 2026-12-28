import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import type { Huecos } from "../../api/negocios";
import { ahoraDelServidor } from "../../api/relojDelServidor";
import { mensajeDeErrorDeHorarios } from "./errores";
import { diasEntre, fechaEnZona, instanteDe, mesCorto, msHastaMedianoche, numeroDeDia, sumarDias } from "./fechas";
import type { EstadoDeHorarios, Horario } from "./tipos";

/** Días que abarca la consulta: el máximo que acepta el backend en un pedido, contando hoy. */
export const DIAS_CONSULTADOS = 31;
/** Pedidos al backend que pueden estar en vuelo a la vez cuando se piden los horarios de todo el equipo. */
export const PEDIDOS_SIMULTANEOS = 3;
/** Margen después de la medianoche del negocio para volver a consultar con el día nuevo. */
const MARGEN_MEDIANOCHE_MS = 1_000;
/** Espera antes de volver a pedir a una fuente que falló (una sola vez). */
export const ESPERA_REINTENTO_MS = 400;

type Resultado = { ok: true; huecos: HuecosDeFuente } | { ok: false; error: unknown };

/** Un pedido a una fuente: qué fuente y qué días. */
interface Pedido {
  fuente: FuenteDeHorarios;
  desde: string;
  hasta: string;
}

/** Días de una fuente que no se pudieron pedir: se vuelven a pedir en el siguiente `verMas`. */
interface Pendiente {
  fuenteId: string;
  nombre: string;
  desde: string;
  hasta: string;
}

/** Espera `ms`, o menos si se cancela. */
function esperar(ms: number, senal: AbortSignal): Promise<void> {
  return new Promise((resolver) => {
    if (senal.aborted) return resolver();
    const alCancelar = () => {
      clearTimeout(temporizador);
      resolver();
    };
    const temporizador = setTimeout(() => {
      senal.removeEventListener("abort", alCancelar);
      resolver();
    }, ms);
    senal.addEventListener("abort", alCancelar, { once: true });
  });
}

/** Un error del backend por un pedido mal hecho (4xx) no mejora al repetirlo; la red, un 5xx o un 429 sí pueden. */
function sePuedeReintentar(error: unknown): boolean {
  return !(error instanceof ErrorApi && error.estado >= 400 && error.estado < 500 && error.estado !== 429);
}

/** Pide a la fuente y, si falla por algo pasajero, vuelve a pedir una vez tras una espera corta. */
async function consultarConReintento(pedido: Pedido, senal: AbortSignal, esperaMs: number): Promise<HuecosDeFuente> {
  const rango = { desde: pedido.desde, hasta: pedido.hasta };
  try {
    return await pedido.fuente.consultar(rango, senal);
  } catch (error) {
    if (senal.aborted || !sePuedeReintentar(error)) throw error;
    await esperar(esperaMs, senal);
    if (senal.aborted) throw error;
    return pedido.fuente.consultar(rango, senal);
  }
}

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

/** Lo que contesta una fuente: la de la página del negocio y la de mover un turno además dicen si la ventana llegó al último día reservable. */
export type HuecosDeFuente = Huecos & { limite_alcanzado?: boolean; ultima_fecha?: string };

/** De dónde salen los horarios libres: un profesional de un servicio, un turno propio que se quiere mover... */
export interface FuenteDeHorarios {
  /** Identifica a la fuente en `Horario.profesionales` (el id del profesional, el del turno...). */
  id: string;
  /** Nombre para el aviso cuando esta fuente falla y las demás no. */
  nombre: string;
  consultar: (rango: { desde: string; hasta: string }, senal: AbortSignal) => Promise<HuecosDeFuente>;
}

interface Parametros {
  /** Debe ser el mismo arreglo mientras no cambie la elección (es dependencia de la consulta). */
  fuentes: readonly FuenteDeHorarios[];
  zonaHoraria: string;
  /** Espera antes del único reintento de una fuente que falló (por defecto, `ESPERA_REINTENTO_MS`). */
  esperaReintentoMs?: number;
}

interface Acumulado {
  profesionalId: string;
  huecos: Huecos;
}

/** Todo lo pedido hasta ahora (la primera ventana y las que se fueron agregando). */
interface Datos {
  acumulado: readonly Acumulado[];
  /** Días cubiertos desde `hoy`. */
  dias: number;
  hayMas: boolean;
  ultimaFecha: string | null;
  /** Días que alguna fuente no pudo informar; el aviso se arma con esto y no se va hasta que se completen. */
  pendientes: readonly Pendiente[];
  cargandoMas: boolean;
  errorMas: string | null;
}

type Guardado =
  | { clave: string; resultado: { tipo: "error"; mensaje: string; causa: unknown } }
  | { clave: string; resultado: { tipo: "listo"; datos: Datos } };

/** Suma lo que trajo una ventana a lo acumulado, por fuente (el mismo horario repetido se une al mostrarlo). */
function sumarVentana(acumulado: readonly Acumulado[], nuevos: readonly Acumulado[]): Acumulado[] {
  const resultado = acumulado.map((a) => ({ ...a }));
  for (const n of nuevos) {
    const existente = resultado.find((a) => a.profesionalId === n.profesionalId);
    if (existente === undefined) resultado.push({ ...n });
    else existente.huecos = { ...existente.huecos, huecos: [...existente.huecos.huecos, ...n.huecos.huecos] };
  }
  return resultado;
}

/** Qué falta saber de las respuestas de una ventana: si hay más fechas, hasta qué día se puede y cuántos días cubre. */
function resumirVentana(respuestas: readonly HuecosDeFuente[], hoy: string, diasPedidos: number, diasPrevios: number) {
  // Una fuente que no informa el límite (`limite_alcanzado` ausente) no ofrece más fechas; la de la página del negocio y la
  // de mover un turno sí lo informan.
  const hayMas = respuestas.some((r) => r.limite_alcanzado === false);
  const ultimas = respuestas.flatMap((r) => (r.limite_alcanzado === true && r.ultima_fecha !== undefined ? [r.ultima_fecha] : []));
  const ultimaFecha = hayMas || ultimas.length === 0 ? null : ultimas.reduce((a, b) => (a > b ? a : b));
  const hasta = ultimaFecha === null ? diasPedidos : Math.min(diasPedidos, diasEntre(hoy, ultimaFecha) + 1);
  return { hayMas, ultimaFecha, dias: Math.max(diasPrevios, hasta, 1) };
}

function describirDias(p: Pendiente): string {
  return `${numeroDeDia(p.desde)} de ${mesCorto(p.desde)} al ${numeroDeDia(p.hasta)} de ${mesCorto(p.hasta)}`;
}

/** Aviso con el nombre de cada fuente que falló y qué días quedaron sin pedir; `null` si no falta nada. */
function avisoDePendientes(pendientes: readonly Pendiente[]): string | null {
  if (pendientes.length === 0) return null;
  const porFuente = new Map<string, Pendiente[]>();
  for (const p of pendientes) porFuente.set(p.fuenteId, [...(porFuente.get(p.fuenteId) ?? []), p]);
  const partes = [...porFuente.values()].map((ps) => `${ps[0]!.nombre} (del ${ps.map(describirDias).join(" y del ")})`);
  return `No pudimos consultar los horarios de ${listarNombres(partes)}: puede que falten algunos.`;
}

/**
 * Horarios libres de una o varias fuentes, de hoy a 30 días adelante en el calendario del negocio, y de a 31 días más
 * con `verMas` mientras la fuente diga que no llegó al límite de anticipación. "Hoy" sale de la hora del servidor (no
 * del reloj del navegador).
 *
 * Quien lo usa lo monta con una `key` que cambia con la elección: así una respuesta vieja nunca pisa a la nueva (el
 * pedido en vuelo se cancela al desmontar). Si una fuente falla y otras no, se muestran los horarios que llegaron con un
 * aviso; si fallan todas, es un error (con la causa, para quien necesite distinguirla). Si falla un `verMas`, se
 * conserva lo ya cargado y se avisa. Al pasar la medianoche del negocio se consulta de nuevo.
 */
export function useHorarios({ fuentes, zonaHoraria, esperaReintentoMs = ESPERA_REINTENTO_MS }: Parametros): {
  estado: EstadoDeHorarios;
  reintentar: () => void;
  /** Pide la ventana siguiente; no hace nada si ya hay un pedido en vuelo o no hay más fechas. */
  verMas: () => void;
} {
  const [hoy, setHoy] = useState(() => fechaEnZona(ahoraDelServidor(), zonaHoraria));
  const [intento, setIntento] = useState(0);
  const [guardado, setGuardado] = useState<Guardado | null>(null);
  const clave = `${hoy}|${intento}`;
  const claveActual = useRef(clave);
  const guardadoActual = useRef(guardado);
  const pedidoDeMas = useRef<AbortController | null>(null);
  useEffect(() => {
    claveActual.current = clave;
    guardadoActual.current = guardado;
  });

  useEffect(() => {
    const control = new AbortController();
    const hasta = sumarDias(hoy, DIAS_CONSULTADOS - 1);
    const pedidos: Pedido[] = fuentes.map((fuente) => ({ fuente, desde: hoy, hasta }));
    const tareas = pedidos.map((p) => () => consultarConReintento(p, control.signal, esperaReintentoMs));
    void correrConLimite<HuecosDeFuente>(tareas, PEDIDOS_SIMULTANEOS, control.signal).then((resultados) => {
      if (control.signal.aborted) return;
      const juntos: Resultado[] = resultados.map((r) => (r.ok ? { ok: true, huecos: r.valor } : r));
      const buenos = juntos.flatMap((r, i) => (r.ok ? [{ profesionalId: fuentes[i]!.id, huecos: r.huecos }] : []));
      const fallidos = juntos.flatMap((r, i) => (r.ok ? [] : [{ fuente: fuentes[i]!, error: r.error }]));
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
        setGuardado({ clave, resultado: { tipo: "error", mensaje: mensajeDeErrorDeHorarios(primero?.error), causa: primero?.error } });
        return;
      }
      const resumen = resumirVentana(buenos.map((b) => b.huecos), hoy, DIAS_CONSULTADOS, 1);
      const datos: Datos = {
        acumulado: buenos,
        dias: resumen.dias,
        hayMas: resumen.hayMas,
        ultimaFecha: resumen.ultimaFecha,
        pendientes: fallidos.map((f) => ({ fuenteId: f.fuente.id, nombre: f.fuente.nombre, desde: hoy, hasta })),
        cargandoMas: false,
        errorMas: null,
      };
      setGuardado({ clave, resultado: { tipo: "listo", datos } });
    });
    return () => {
      control.abort();
      // Un pedido de más fechas de la consulta anterior tampoco puede pisar a la nueva.
      pedidoDeMas.current?.abort();
      pedidoDeMas.current = null;
    };
  }, [fuentes, hoy, intento, clave, zonaHoraria, esperaReintentoMs]);

  // Al empezar un día nuevo en el negocio, los días mostrados dejan de ser los de hoy.
  useEffect(() => {
    const espera = msHastaMedianoche(ahoraDelServidor(), zonaHoraria) + MARGEN_MEDIANOCHE_MS;
    const temporizador = setTimeout(() => setHoy(fechaEnZona(ahoraDelServidor(), zonaHoraria)), espera);
    return () => clearTimeout(temporizador);
  }, [hoy, zonaHoraria]);

  const cambiarDatos = useCallback((claveDelPedido: string, cambio: (d: Datos) => Datos) => {
    setGuardado((previo) =>
      previo !== null && previo.clave === claveDelPedido && previo.resultado.tipo === "listo"
        ? { clave: previo.clave, resultado: { tipo: "listo", datos: cambio(previo.resultado.datos) } }
        : previo,
    );
  }, []);

  const verMas = useCallback(() => {
    const actual = guardadoActual.current;
    // El pedido en vuelo es la guarda contra el doble clic: hasta que no termina no sale otro.
    if (pedidoDeMas.current !== null || actual === null || actual.clave !== claveActual.current || actual.resultado.tipo !== "listo") return;
    const datos = actual.resultado.datos;
    if (!datos.hayMas && datos.pendientes.length === 0) return;
    const claveDelPedido = actual.clave;
    const control = new AbortController();
    pedidoDeMas.current = control;
    cambiarDatos(claveDelPedido, (d) => ({ ...d, cargandoMas: true, errorMas: null }));
    // Primero lo que quedó sin pedir (para que la ventana nueva no los tape) y, si hay más fechas, la ventana siguiente.
    const repetidos: Pedido[] = datos.pendientes.flatMap((p) => {
      const fuente = fuentes.find((f) => f.id === p.fuenteId);
      return fuente === undefined ? [] : [{ fuente, desde: p.desde, hasta: p.hasta }];
    });
    const desde = sumarDias(hoy, datos.dias);
    const hasta = sumarDias(desde, DIAS_CONSULTADOS - 1);
    const nuevos: Pedido[] = datos.hayMas ? fuentes.map((fuente) => ({ fuente, desde, hasta })) : [];
    const pedidos = [...repetidos, ...nuevos];
    const tareas = pedidos.map((p) => () => consultarConReintento(p, control.signal, esperaReintentoMs));
    void correrConLimite<HuecosDeFuente>(tareas, PEDIDOS_SIMULTANEOS, control.signal).then((resultados) => {
      if (control.signal.aborted) return;
      pedidoDeMas.current = null;
      const detalle = resultados.map((r, i) => ({ r, pedido: pedidos[i]!, esNuevo: i >= repetidos.length }));
      const buenos = detalle.flatMap(({ r, pedido }) => (r.ok ? [{ profesionalId: pedido.fuente.id, huecos: r.valor }] : []));
      const fallidos = detalle.flatMap(({ r, pedido, esNuevo }) => (r.ok ? [] : [{ pedido, esNuevo, error: r.error }]));
      const buenosNuevos = detalle.flatMap(({ r, pedido, esNuevo }) =>
        r.ok && esNuevo ? [{ profesionalId: pedido.fuente.id, huecos: r.valor }] : [],
      );
      // Si ninguna fuente contestó la ventana nueva, no se avanza: los mismos días se piden en el próximo `verMas`.
      const ventanaPerdida = nuevos.length > 0 && buenosNuevos.length === 0;
      if (buenos.length === 0 || ventanaPerdida) {
        const mensaje = mensajeDeErrorDeHorarios(fallidos.find((f) => f.esNuevo)?.error ?? fallidos[0]?.error);
        cambiarDatos(claveDelPedido, (d) => ({
          ...d,
          acumulado: sumarVentana(d.acumulado, buenos),
          pendientes: d.pendientes.filter((p) => !detalle.some(({ r, pedido }) => r.ok && pedido.fuente.id === p.fuenteId && pedido.desde === p.desde)),
          cargandoMas: false,
          errorMas: mensaje,
        }));
        return;
      }
      cambiarDatos(claveDelPedido, (d) => {
        const resumen =
          nuevos.length > 0
            ? resumirVentana(buenosNuevos.map((b) => b.huecos), hoy, d.dias + DIAS_CONSULTADOS, d.dias)
            : { hayMas: d.hayMas, ultimaFecha: d.ultimaFecha, dias: d.dias };
        const recuperados = d.pendientes.filter(
          (p) => !detalle.some(({ r, pedido, esNuevo }) => r.ok && !esNuevo && pedido.fuente.id === p.fuenteId && pedido.desde === p.desde),
        );
        const nuevosPendientes = fallidos
          .filter((f) => f.esNuevo)
          .map((f) => ({ fuenteId: f.pedido.fuente.id, nombre: f.pedido.fuente.nombre, desde: f.pedido.desde, hasta: f.pedido.hasta }));
        return {
          acumulado: sumarVentana(d.acumulado, buenos),
          dias: resumen.dias,
          hayMas: resumen.hayMas,
          ultimaFecha: resumen.ultimaFecha,
          pendientes: [...recuperados, ...nuevosPendientes],
          cargandoMas: false,
          errorMas: null,
        };
      });
    });
  }, [fuentes, hoy, cambiarDatos, esperaReintentoMs]);

  const estado = useMemo((): EstadoDeHorarios => {
    if (guardado === null || guardado.clave !== clave) return { tipo: "cargando" };
    if (guardado.resultado.tipo === "error") return guardado.resultado;
    const d = guardado.resultado.datos;
    return {
      tipo: "listo",
      horarios: unirHorarios(d.acumulado),
      hoy,
      dias: d.dias,
      aviso: avisoDePendientes(d.pendientes),
      // Mientras falten días de alguna fuente el botón sigue, aunque ya no haya fechas más allá: vuelve a pedirlos.
      masFechas: { hayMas: d.hayMas || d.pendientes.length > 0, cargando: d.cargandoMas, error: d.errorMas, ultimaFecha: d.ultimaFecha },
    };
  }, [guardado, clave, hoy]);

  return {
    estado,
    // Reintentar también recalcula "hoy": si la pantalla quedó abierta de un día para otro, el rango vuelve a ser válido.
    reintentar: () => {
      setHoy(fechaEnZona(ahoraDelServidor(), zonaHoraria));
      setIntento((n) => n + 1);
    },
    verMas,
  };
}

function listarNombres(nombres: readonly string[]): string {
  if (nombres.length <= 1) return nombres[0] ?? "";
  return `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}`;
}
