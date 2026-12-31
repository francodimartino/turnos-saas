import { useCallback, useEffect, useState } from "react";
import { verMisDatos, type MisDatos } from "../../../api/datos";
import { consultarSesion } from "../../../api/sesion";
import { normalizarEmail } from "../../../compartido/acceso/codigo";
import { normalizarNombre, type DatosDelFormulario } from "./datos";

/** `null` mientras se consulta. */
export type Sesion = null | "error" | { autenticada: false } | { autenticada: true; email: string | null; datos: MisDatos | null };

/**
 * ¿Ya hay sesión en este negocio? Si la hay se saltea el código y se muestran los datos de la ficha, si el servidor los da
 * (pide un código verificado hace poco).
 */
export function useSesionDelNegocio(slug: string) {
  const [sesion, setSesion] = useState<Sesion>(null);
  const [intento, setIntento] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    (async () => {
      try {
        const actual = await consultarSesion(slug, c.signal);
        if (!actual.autenticada) {
          if (!c.signal.aborted) setSesion({ autenticada: false });
          return;
        }
        const propios = await verMisDatos(slug, c.signal).catch(() => null);
        if (!c.signal.aborted) setSesion({ autenticada: true, email: actual.emailEnmascarado, datos: propios });
      } catch {
        if (!c.signal.aborted) setSesion("error");
      }
    })();
    return () => c.abort();
  }, [slug, intento]);

  const recargar = useCallback(() => {
    setSesion(null);
    setIntento((n) => n + 1);
  }, []);

  return { sesion, setSesion, recargar };
}

/** La sesión que abre un código recién canjeado, con lo que la persona escribió (si ya había una, queda como estaba). */
export function sesionConLoEscrito(previa: Sesion, datos: DatosDelFormulario): Sesion {
  if (previa !== null && previa !== "error" && previa.autenticada) return previa;
  const email = normalizarEmail(datos.email);
  return {
    autenticada: true,
    email,
    datos: { nombre: normalizarNombre(datos.nombre), telefono: datos.telefono.trim() || null, email, canales: [], politica: null, lista_espera: [] },
  };
}
