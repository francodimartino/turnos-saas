import { useCallback, useLayoutEffect, useState } from "react";
import { normalizarEmail } from "../../../compartido/acceso/codigo";
import { DATOS_VACIOS, type DatosDelFormulario } from "./datos";
import type { AlmacenDeIntento } from "./intento";
import type { Sesion } from "./useSesionDelNegocio";

interface Estado {
  datos: DatosDelFormulario;
  /** Quién ingresó mientras esto estaba escrito (`email: null` si no se sabe cuál); `null` si todavía no ingresó nadie. */
  dueno: { email: string | null } | null;
  /** Lo de una sesión que venció: no se muestra hasta que vuelva a ingresar ese mismo email. */
  apartado: { email: string; datos: DatosDelFormulario } | null;
}

const NADA: Estado = { datos: DATOS_VACIOS, dueno: null, apartado: null };

/**
 * Lo escrito en la reserva y en la lista de espera, y de quién es. Si la sesión vence, sale de la pantalla: solo vuelve
 * cuando ingresa el mismo email; con otro, o si no se puede saber cuál era, se borra junto con el intento y su clave.
 */
export function useLoEscrito(intento: AlmacenDeIntento) {
  const [estado, setEstado] = useState<Estado>(NADA);

  const setDatos = useCallback((datos: DatosDelFormulario) => setEstado((e) => ({ ...e, datos })), []);

  /** Empezar de cero: datos, intento y su clave. */
  const olvidar = useCallback(() => {
    intento.olvidar();
    setEstado(NADA);
  }, [intento]);

  /** Hay una sesión abierta, de `email` si se sabe. */
  const ingreso = useCallback(
    (email: string | null) =>
      setEstado((e) => {
        const otra = (e.dueno !== null && e.dueno.email !== email) || (e.apartado !== null && e.apartado.email !== email);
        if (otra) intento.olvidar();
        // Lo escrito por quien tenía la sesión anterior no pasa a la nueva.
        const datos = e.dueno !== null && otra ? DATOS_VACIOS : e.datos;
        return { datos, dueno: { email }, apartado: null };
      }),
    [intento],
  );

  /** No hay sesión: lo que era de una se aparta (o se borra); lo que se está escribiendo sin haber ingresado queda. */
  const sinSesion = useCallback(
    () =>
      setEstado((e) => {
        if (e.dueno === null) return e;
        const { email } = e.dueno;
        if (email === null) intento.olvidar();
        return { datos: DATOS_VACIOS, dueno: null, apartado: email === null ? null : { email, datos: e.datos } };
      }),
    [intento],
  );

  /** Entra un email distinto del apartado: se borra lo de antes y queda solo lo que acaba de escribir. */
  const esOtro = useCallback(
    (email: string) => {
      intento.olvidar();
      setEstado({ datos: { ...DATOS_VACIOS, email }, dueno: null, apartado: null });
    },
    [intento],
  );

  /** El mismo email confirmó su código: lo apartado vuelve. `null` si no había nada apartado. */
  const recuperar = (): DatosDelFormulario | null => {
    const propio = estado.apartado?.datos ?? null;
    if (propio !== null) setEstado((e) => ({ ...e, datos: propio }));
    return propio;
  };

  return { datos: estado.datos, emailApartado: estado.apartado?.email ?? null, setDatos, olvidar, ingreso, sinSesion, esOtro, recuperar };
}

export type LoEscrito = ReturnType<typeof useLoEscrito>;

/** Avisa a lo escrito cada vez que se sabe si hay sesión, antes de que la pantalla se vea. */
export function useDuenoDeLoEscrito({ ingreso, sinSesion }: LoEscrito, sesion: Sesion) {
  useLayoutEffect(() => {
    if (sesion === null || sesion === "error") return;
    if (sesion.autenticada) ingreso(normalizarEmail(sesion.datos?.email ?? ""));
    else sinSesion();
  }, [sesion, ingreso, sinSesion]);
}
