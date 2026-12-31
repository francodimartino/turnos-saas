import { ErrorApi } from "../../api/cliente";

export const NO_SE_GUARDO = "No se guardó. Probá de nuevo.";

/** Red caída o falla del servidor: no hay un motivo para contar, solo que no se guardó. */
export const sinMotivo = (e: unknown) => !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;
