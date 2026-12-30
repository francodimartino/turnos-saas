import { ErrorApi } from "../../api/cliente";

export const NO_SE_GUARDO = "No se guardó. Probá de nuevo.";

/** Red caída o falla del servidor: no hay un motivo para contar, solo que no se guardó. */
export const sinMotivo = (e: unknown) => !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;

/** Falló el COMMIT: el servidor no sabe si quedó guardado y su mensaje pide revisar. */
export const esIncierto = (e: unknown) => e instanceof ErrorApi && e.codigo === "resultado_incierto";
