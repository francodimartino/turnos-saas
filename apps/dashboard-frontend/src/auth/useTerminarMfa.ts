import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { mensajeDeError } from "../compartido/errores";
import { invitacionPendiente, rutaDeInvitacion } from "./invitacionPendiente";
import { useSesion } from "./SesionContext";

/**
 * Qué sigue con el segundo factor ya verificado: la entrada a un negocio que quedó a medias, la invitación o el inicio.
 * Si la entrada falla, se vuelve al selector diciendo por qué.
 */
export function useTerminarMfa() {
  const navegar = useNavigate();
  const { definirPasoMfa, entrar, negocioTrasMfa, olvidarNegocioTrasMfa, recargar } = useSesion();

  return useCallback(async () => {
    if (negocioTrasMfa !== null) {
      let aviso: string | null = null;
      try {
        if ((await entrar(negocioTrasMfa)) !== "ok") aviso = "Volvé a intentarlo.";
      } catch (e) {
        aviso = mensajeDeError(e);
      }
      olvidarNegocioTrasMfa();
      definirPasoMfa(null);
      if (aviso === null) navegar("/", { replace: true });
      else navegar("/elegir-negocio", { replace: true, state: { aviso: `No pudimos entrar a ese negocio. ${aviso}` } });
      return;
    }
    const invitacion = invitacionPendiente();
    await recargar();
    definirPasoMfa(null);
    if (invitacion === null) navegar("/", { replace: true });
    else navegar(rutaDeInvitacion(invitacion), { replace: true, state: { ingreso: true } });
  }, [definirPasoMfa, entrar, navegar, negocioTrasMfa, olvidarNegocioTrasMfa, recargar]);
}
