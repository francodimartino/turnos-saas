import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../api/cliente";
import { leerHoy } from "../../api/hoy";
import type { ResumenDeHoy } from "../../api/tiposDeHoy";

/**
 * Cada cuánto se vuelve a pedir `GET /hoy` con la pantalla a la vista. El servidor admite 300 pedidos por minuto por
 * sesión y 900 por negocio: una pestaña a la vista suma uno por minuto y una oculta ninguno, así que diez pestañas
 * usan 10 de los 300 y hacen falta 900 a la vista a la vez para llenar el tope del negocio con esto solo.
 */
export const ACTUALIZAR_CADA_MS = 60_000;
/** Al volver a la pestaña se actualiza enseguida, salvo que se haya pedido hace menos que esto. */
const MINIMO_AL_VOLVER_MS = 10_000;
/** Cada cuánto se mira si ya toca pedir. */
const REVISAR_CADA_MS = 5_000;
/** Con un solo fallo en segundo plano no se dice nada. */
const FALLOS_PARA_AVISAR = 2;

export interface Resumen {
  /** Lo último que llegó bien; se conserva mientras se vuelve a pedir y si ese pedido falla. */
  datos: ResumenDeHoy | null;
  /** El fallo del último pedido (en segundo plano, recién cuando se repite). */
  error: unknown;
  cargando: boolean;
  recargar: () => void;
}

interface Opciones {
  /** Hay una ventana abierta: no se pide ni se aplica nada hasta que se cierre. */
  pausado?: boolean;
  /** Justo antes de cambiar lo que se ve; `solo` si nadie lo pidió. */
  alAplicar?: (solo: boolean) => void;
}

/** Las tareas que ya estaban conservan su orden; las nuevas van al final. */
function conservandoElOrden(antes: ResumenDeHoy | null, nuevo: ResumenDeHoy): ResumenDeHoy {
  if (antes === null) return nuevo;
  const lugar = (tipo: string) => {
    // Los turnos sin quién los atienda van siempre primeros, aunque aparezcan con la pantalla ya abierta.
    if (tipo === "sin_atencion") return -1;
    const i = antes.tareas.findIndex((t) => t.tipo === tipo);
    return i < 0 ? antes.tareas.length : i;
  };
  return { ...nuevo, tareas: [...nuevo.tareas].sort((a, b) => lugar(a.tipo) - lugar(b.tipo)) };
}

/**
 * `GET /hoy`, que además se vuelve a pedir solo mientras la pestaña está a la vista. Solo cuenta la respuesta del
 * último pedido: una que llega tarde no pisa a la más nueva.
 */
export function useResumen(activo: boolean, { pausado = false, alAplicar }: Opciones = {}): Resumen {
  const [estado, setEstado] = useState<Omit<Resumen, "recargar">>({ datos: null, error: null, cargando: true });
  const ultimo = useRef(0);
  const pedidoEn = useRef(0);
  const esperarHasta = useRef(0);
  const fallos = useRef(0);
  const pedidoAMano = useRef(false);
  // Se montó con la pestaña oculta: el primer pedido espera a que se la mire.
  const sinPrimero = useRef(false);
  // Quedó una actualización sin aplicar por estar pausado.
  const pendiente = useRef(false);
  const enPausa = useRef(pausado);
  const antesDeAplicar = useRef(alAplicar);
  useEffect(() => {
    enPausa.current = pausado;
    antesDeAplicar.current = alAplicar;
  });

  const pedir = useCallback((solo: boolean) => {
    const pedido = ++ultimo.current;
    pedidoEn.current = Date.now();
    leerHoy(solo).then(
      (datos) => {
        if (pedido !== ultimo.current) return;
        if (solo && enPausa.current) {
          pendiente.current = true;
          return;
        }
        fallos.current = 0;
        pedidoAMano.current = false;
        antesDeAplicar.current?.(solo);
        setEstado((e) => ({ datos: solo ? conservandoElOrden(e.datos, datos) : datos, error: null, cargando: false }));
      },
      (error: unknown) => {
        if (pedido !== ultimo.current) return;
        pedidoAMano.current = false;
        const api = error instanceof ErrorApi ? error : null;
        if (api?.estado === 429) esperarHasta.current = Date.now() + (api.reintentarEnSeg ?? 60) * 1000;
        // Con algo abierto tampoco se aplica un fallo (un 403 lo cerraría): se vuelve a pedir al cerrarlo.
        if (solo && enPausa.current) {
          pendiente.current = true;
          return;
        }
        fallos.current += 1;
        // Sin permiso se dice en el acto; el tope de pedidos no es una falla que haya que contar.
        const avisar = !solo || api?.estado === 403 || (api?.estado !== 429 && fallos.current >= FALLOS_PARA_AVISAR);
        if (!avisar) return;
        antesDeAplicar.current?.(solo);
        setEstado((e) => ({ datos: e.datos, error, cargando: false }));
      },
    );
  }, []);

  const recargar = useCallback(() => {
    setEstado((e) => ({ ...e, cargando: true }));
    pedidoAMano.current = true;
    pedir(false);
  }, [pedir]);

  /** Pide solo si la pantalla está a la vista, sin nada abierto y pasó al menos `minimo` desde el último pedido. */
  const actualizarSiToca = useCallback(
    (minimo: number) => {
      const ahora = Date.now();
      if (document.visibilityState !== "visible" || pedidoAMano.current || ahora < esperarHasta.current) return;
      if (sinPrimero.current) {
        // Es la carga que pidió la persona al abrir la pantalla: va sin marca.
        sinPrimero.current = false;
        pedir(false);
        return;
      }
      if (ahora - pedidoEn.current < minimo) return;
      if (enPausa.current) pendiente.current = true;
      else pedir(true);
    },
    [pedir],
  );

  useEffect(() => {
    if (!activo) return;
    sinPrimero.current = document.visibilityState !== "visible";
    if (!sinPrimero.current) pedir(false);
    const reloj = window.setInterval(() => actualizarSiToca(ACTUALIZAR_CADA_MS), REVISAR_CADA_MS);
    const alVolver = () => actualizarSiToca(MINIMO_AL_VOLVER_MS);
    const alReconectar = () => actualizarSiToca(0);
    document.addEventListener("visibilitychange", alVolver);
    window.addEventListener("online", alReconectar);
    return () => {
      ultimo.current += 1;
      window.clearInterval(reloj);
      document.removeEventListener("visibilitychange", alVolver);
      window.removeEventListener("online", alReconectar);
    };
  }, [activo, pedir, actualizarSiToca]);

  useEffect(() => {
    if (pausado || !pendiente.current) return;
    pendiente.current = false;
    enPausa.current = false;
    actualizarSiToca(0);
  }, [pausado, actualizarSiToca]);

  return { ...estado, recargar };
}
