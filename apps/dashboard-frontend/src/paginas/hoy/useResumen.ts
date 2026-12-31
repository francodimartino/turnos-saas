import { useCallback, useEffect, useRef, useState } from "react";
import { leerHoy } from "../../api/hoy";
import type { ResumenDeHoy } from "../../api/tiposDeHoy";

export interface Resumen {
  /** Lo último que llegó bien; se conserva mientras se vuelve a pedir y si ese pedido falla. */
  datos: ResumenDeHoy | null;
  /** El fallo del último pedido. */
  error: unknown;
  cargando: boolean;
  recargar: () => void;
}

/** `GET /hoy`. Solo cuenta la respuesta del último pedido: una que llega tarde no pisa a la más nueva. */
export function useResumen(activo: boolean): Resumen {
  const [estado, setEstado] = useState<Omit<Resumen, "recargar">>({ datos: null, error: null, cargando: true });
  const ultimo = useRef(0);

  const pedir = useCallback(() => {
    const pedido = ++ultimo.current;
    leerHoy().then(
      (datos) => pedido === ultimo.current && setEstado({ datos, error: null, cargando: false }),
      (error: unknown) => pedido === ultimo.current && setEstado((e) => ({ datos: e.datos, error, cargando: false })),
    );
  }, []);

  const recargar = useCallback(() => {
    setEstado((e) => ({ ...e, cargando: true }));
    pedir();
  }, [pedir]);

  useEffect(() => {
    if (activo) pedir();
    return () => {
      ultimo.current += 1;
    };
  }, [activo, pedir]);

  return { ...estado, recargar };
}
