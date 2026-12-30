import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";
import { useSesion } from "./SesionContext";

/**
 * Salir de las pantallas del segundo factor sin terminarlo (botón atrás, un enlace) lo abandona: si el paso quedara
 * anotado, al vencer después la sesión se llegaría a la pantalla del código y no al login.
 */
export function useAbandonoDeMfa(): void {
  const { definirPasoMfa, olvidarNegocioTrasMfa } = useSesion();
  const { pathname } = useLocation();
  const anterior = useRef(pathname);

  useEffect(() => {
    const salio = anterior.current.startsWith("/mfa/") && !pathname.startsWith("/mfa/");
    anterior.current = pathname;
    if (!salio) return;
    definirPasoMfa(null);
    olvidarNegocioTrasMfa();
  }, [pathname, definirPasoMfa, olvidarNegocioTrasMfa]);
}
