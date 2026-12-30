import { useEffect, useState } from "react";

/** Desde 768 px: computadora o tableta. */
export const DESDE_TABLETA = "(min-width: 768px)";
/** Desde 1200 px: entra el detalle al costado. */
export const DESDE_ESCRITORIO = "(min-width: 1200px)";

/** Si la consulta de medios se cumple, al día con los cambios de tamaño. Sin `matchMedia` se asume el celular. */
export function useMedio(consulta: string): boolean {
  const [cumple, setCumple] = useState(() => window.matchMedia?.(consulta).matches ?? false);
  useEffect(() => {
    const medio = window.matchMedia?.(consulta);
    if (!medio) return;
    const actualizar = () => setCumple(medio.matches);
    actualizar();
    medio.addEventListener("change", actualizar);
    return () => medio.removeEventListener("change", actualizar);
  }, [consulta]);
  return cumple;
}
