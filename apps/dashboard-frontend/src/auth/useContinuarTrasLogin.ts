import { useCallback } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { RespuestaLogin } from "../api/auth";
import { invitacionPendiente, rutaDeInvitacion } from "./invitacionPendiente";
import { useSesion } from "./SesionContext";

/** Solo rutas internas: empieza con "/" y no con "//" ni "/\\" (URLs protocol-relative que sacan al usuario del sitio). */
export function esRutaInterna(ruta: string | undefined): ruta is string {
  return typeof ruta === "string" && ruta.startsWith("/") && !ruta.startsWith("//") && !ruta.startsWith("/\\");
}

/**
 * Decide a dónde va el usuario según el `siguiente_paso` que devolvió el backend (login o invitación):
 * panel, verificación de MFA existente o enrollment de MFA (owners sin factor, §3.6). Con una invitación pendiente,
 * primero la acepta; con varios negocios, `RutaProtegida` lleva a elegir.
 */
export function useContinuarTrasLogin() {
  const navegar = useNavigate();
  const ubicacion = useLocation();
  const { definirPasoMfa, olvidarNegocioTrasMfa, recargar } = useSesion();

  return useCallback(
    async (respuesta: RespuestaLogin) => {
      olvidarNegocioTrasMfa();
      if (respuesta.siguiente_paso === "enrolar_mfa") {
        definirPasoMfa({ paso: "enrolar" });
        navegar("/mfa/enrolar", { replace: true });
        return;
      }
      if (respuesta.siguiente_paso === "verificar_mfa" && respuesta.factor_id) {
        definirPasoMfa({ paso: "verificar", factorId: respuesta.factor_id });
        navegar("/mfa/verificar", { replace: true });
        return;
      }
      definirPasoMfa(null);
      // Se carga antes de ir a la invitación: si no está disponible, quien ya tiene negocios sigue al panel. Y recién
      // con la sesión leída se sabe si la invitación anotada sigue siendo de quien ingresó.
      await recargar();
      const invitacion = invitacionPendiente();
      if (invitacion !== null) {
        navegar(rutaDeInvitacion(invitacion), { replace: true, state: { ingreso: true } });
        return;
      }
      const desde = (ubicacion.state as { desde?: string } | null)?.desde;
      navegar(esRutaInterna(desde) ? desde : "/", { replace: true });
    },
    [definirPasoMfa, navegar, olvidarNegocioTrasMfa, recargar, ubicacion.state],
  );
}
