import { useCallback } from "react";
import { listarProfesionales } from "../../api/catalogo";
import { listarCambiosPendientes, listarTurnos, type Turno } from "../../api/turnos";
import { localAIso } from "../formato";
import { useCarga } from "../useCarga";
import { hoy, sumarDias } from "./fechas";

export interface Pedidos {
  /** Turnos nuevos que esperan aprobación (solo se piden con permiso para aprobar). */
  nuevos: Turno[];
  /** Turnos cuyo cliente pidió otro horario. Se piden siempre: la agenda marca el horario pedido. */
  cambios: Turno[];
  /** Quienes ya no atienden: sus turnos no se pueden aprobar. */
  noAtienden: ReadonlySet<string>;
  carga: "cargando" | "lista";
  error: string | null;
  reintentar: () => void;
}

const SIN_BAJAS: ReadonlySet<string> = new Set();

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
  // Si no se puede leer, las acciones quedan como siempre y el servidor rechaza lo que no corresponde.
  const cargarBajas = useCallback(
    async () =>
      puedeGestionar
        ? new Set((await listarProfesionales().catch(() => [])).filter((p) => !p.is_active).map((p) => p.id))
        : new Set<string>(),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [version, puedeGestionar],
  );
  const bajas = useCarga(cargarBajas);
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
    noAtienden: bajas.carga.estado === "lista" ? bajas.carga.datos : SIN_BAJAS,
    // Hasta saber quién atiende no se muestran los pedidos: "Aprobar" no aparece y desaparece.
    carga: [nuevos.carga, cambios.carga, bajas.carga].some((c) => c.estado === "cargando") ? "cargando" : "lista",
    error: fallo?.estado === "error" ? fallo.mensaje : null,
    reintentar,
  };
}
