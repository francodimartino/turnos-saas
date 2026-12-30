import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { invitacionPendiente, rutaDeInvitacion } from "./invitacionPendiente";
import { useSesion } from "./SesionContext";

/** Qué sigue con el segundo factor ya verificado: la entrada a un negocio que quedó a medias, la invitación o el inicio. */
export function useTerminarMfa() {
  const navegar = useNavigate();
  const { definirPasoMfa, entrar, negocioTrasMfa, recargar } = useSesion();

  return useCallback(async () => {
    const invitacion = invitacionPendiente();
    // Si la entrada falla, el inicio muestra el negocio en el que la persona ya estaba (o la lista para elegir).
    if (negocioTrasMfa !== null) await entrar(negocioTrasMfa).catch(() => undefined);
    else if (invitacion === null) await recargar();
    definirPasoMfa(null);
    if (negocioTrasMfa === null && invitacion !== null)
      navegar(rutaDeInvitacion(invitacion), { replace: true, state: { ingreso: true } });
    else navegar("/", { replace: true });
  }, [definirPasoMfa, entrar, navegar, negocioTrasMfa, recargar]);
}
