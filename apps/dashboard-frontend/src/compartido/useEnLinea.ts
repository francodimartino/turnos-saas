import { useSyncExternalStore } from "react";

function suscribir(avisar: () => void) {
  window.addEventListener("online", avisar);
  window.addEventListener("offline", avisar);
  return () => {
    window.removeEventListener("online", avisar);
    window.removeEventListener("offline", avisar);
  };
}

/** `false` solo cuando el navegador sabe que no hay red. */
export const useEnLinea = () => useSyncExternalStore(suscribir, () => navigator.onLine !== false);
