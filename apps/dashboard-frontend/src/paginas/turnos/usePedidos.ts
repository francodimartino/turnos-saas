import { useCallback } from "react";
import { listarCambiosPendientes, listarTurnos, type Turno } from "../../api/turnos";
import { localAIso } from "../../compartido/formato";
import { useCarga } from "../../compartido/useCarga";
import { hoy, sumarDias } from "./fechas";

export interface Pedidos {
  /** Turnos nuevos que esperan aprobación (solo se piden con permiso para aprobar). */
  nuevos: Turno[];
  /** Turnos cuyo cliente pidió otro horario. Se piden siempre: la agenda marca el horario pedido. */
  cambios: Turno[];
  carga: "cargando" | "lista";
  error: string | null;
  reintentar: () => void;
}

/** Del que vence antes al que vence después; los ya vencidos (solo queda rechazarlos) y los sin vencimiento, al final. */
const porVencimiento = (campo: "pending_expires_at" | "cambio_pendiente_expira_at") => {
  const clave = (t: Turno) => {
    const vence = Date.parse(t[campo] ?? "9999-12-31");
    return vence <= Date.now() ? vence + 1e15 : vence;
  };
  return (a: Turno, b: Turno) => clave(a) - clave(b);
};

export function usePedidos(version: number, puedeGestionar: boolean): Pedidos {
  const cargarCambios = useCallback(
    () => listarCambiosPendientes(),
    // `version` fuerza la recarga tras un cambio hecho en la pantalla.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [version],
  );
  // De ayer en adelante: las anteriores ya vencieron.
  const cargarNuevos = useCallback(
    () =>
      puedeGestionar
        ? listarTurnos({
            desde: localAIso(`${sumarDias(hoy(), -1)}T00:00`),
            hasta: localAIso(`${sumarDias(hoy(), 180)}T00:00`),
            estados: ["pending"],
          })
        : Promise.resolve([]),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [version, puedeGestionar],
  );
  const cambios = useCarga(cargarCambios);
  const nuevos = useCarga(cargarNuevos);
  const { recargar: recargarCambios } = cambios;
  const { recargar: recargarNuevos } = nuevos;
  const reintentar = useCallback(() => {
    recargarCambios();
    recargarNuevos();
  }, [recargarCambios, recargarNuevos]);

  const fallo = [nuevos.carga, cambios.carga].find((c) => c.estado === "error");
  return {
    nuevos: nuevos.carga.estado === "lista" ? [...nuevos.carga.datos].sort(porVencimiento("pending_expires_at")) : [],
    cambios:
      cambios.carga.estado === "lista" ? [...cambios.carga.datos].sort(porVencimiento("cambio_pendiente_expira_at")) : [],
    carga: nuevos.carga.estado === "cargando" || cambios.carga.estado === "cargando" ? "cargando" : "lista",
    error: fallo?.estado === "error" ? fallo.mensaje : null,
    reintentar,
  };
}
