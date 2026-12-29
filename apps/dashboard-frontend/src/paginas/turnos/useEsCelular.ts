import { useSyncExternalStore } from "react";

/** El mismo corte que el marco del panel (`layout/marco.css`). */
const CONSULTA = "(max-width: 760px)";

function suscribir(avisar: () => void) {
  const medio = window.matchMedia?.(CONSULTA);
  medio?.addEventListener("change", avisar);
  return () => medio?.removeEventListener("change", avisar);
}

/** La agenda se arma distinta en el celular: se dibuja una sola de las dos vistas, sin nombres accesibles repetidos. */
export function useEsCelular(): boolean {
  return useSyncExternalStore(suscribir, () => window.matchMedia?.(CONSULTA).matches ?? false);
}
