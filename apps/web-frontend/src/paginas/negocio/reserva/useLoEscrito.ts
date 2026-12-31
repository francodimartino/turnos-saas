import { useCallback, useLayoutEffect, useRef, useState } from "react";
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

/** El estado que sigue y si con él se va también el intento de reserva y su clave. */
interface Paso {
  estado: Estado;
  olvidarIntento?: boolean;
}

/** Hay una sesión abierta. Con `email` nulo no se sabe de quién: eso no la hace de otra persona. */
function alIngresar(e: Estado, email: string | null): Paso {
  // No se concluye nada: se sigue recordando a quien se conocía y lo apartado queda esperando, sin mostrarse.
  if (email === null) return { estado: e.dueno === null ? { ...e, dueno: { email } } : e };

  // Un dueño del que nunca se supo el email es esta misma sesión, que recién ahora dice quién es (si hubiera vencido,
  // `alQuedarSinSesion` ya la habría borrado).
  const otraSesion = e.dueno !== null && e.dueno.email !== null && e.dueno.email !== email;
  const apartadoAjeno = e.apartado !== null && e.apartado.email !== email;
  // Lo escrito por quien tenía la sesión anterior no pasa a la nueva.
  let datos = otraSesion ? DATOS_VACIOS : e.datos;
  if (e.apartado !== null && !apartadoAjeno) datos = completar(datos, e.apartado.datos);
  return {
    estado: { datos, dueno: { email }, apartado: null },
    // Con un dueño sin email sobre lo apartado de otro, el intento puede ser ya de esta sesión.
    olvidarIntento: otraSesion || (apartadoAjeno && e.dueno === null),
  };
}

/** No hay sesión: lo que era de una se aparta (o se borra); lo que se está escribiendo sin haber ingresado queda. */
function alQuedarSinSesion(e: Estado): Paso {
  if (e.dueno === null) return { estado: e };
  const { email } = e.dueno;
  if (email !== null) return { estado: { datos: DATOS_VACIOS, dueno: null, apartado: { email, datos: e.datos } } };
  // Nunca se supo de quién era: se borra. Lo apartado antes es de otra sesión y sigue esperando, con su intento.
  return { estado: { ...NADA, apartado: e.apartado }, olvidarIntento: e.apartado === null };
}

/** Lo recién escrito manda; lo que quedó sin completar se toma de lo apartado de la misma persona. */
function completar(nuevo: DatosDelFormulario, previo: DatosDelFormulario): DatosDelFormulario {
  return {
    nombre: nuevo.nombre || previo.nombre,
    telefono: nuevo.telefono || previo.telefono,
    email: nuevo.email || previo.email,
    aceptaPolitica: nuevo.aceptaPolitica || previo.aceptaPolitica,
  };
}

/**
 * Lo escrito en la reserva y en la lista de espera, y de quién es. Si la sesión vence, sale de la pantalla: solo vuelve
 * cuando ingresa el mismo email; con otro, o si nunca se supo cuál era, se borra junto con el intento y su clave. Que con
 * la sesión abierta no se pueda saber el email no borra nada.
 */
export function useLoEscrito(intento: AlmacenDeIntento) {
  const [estado, setEstado] = useState<Estado>(NADA);
  // El estado al día, fuera de React: así el intento se olvida en el momento y una sola vez, y no dentro de un actualizador
  // (que puede correr más tarde, ya con la clave nueva pedida, o dos veces).
  const actual = useRef(NADA);

  const aplicar = useCallback(
    (cambio: (e: Estado) => Paso) => {
      const paso = cambio(actual.current);
      if (paso.olvidarIntento) intento.olvidar();
      actual.current = paso.estado;
      setEstado(paso.estado);
    },
    [intento],
  );

  const setDatos = useCallback((datos: DatosDelFormulario) => aplicar((e) => ({ estado: { ...e, datos } })), [aplicar]);

  /** Empezar de cero: datos, intento y su clave. */
  const olvidar = useCallback(() => aplicar(() => ({ estado: NADA, olvidarIntento: true })), [aplicar]);

  /** Hay una sesión abierta, de `email` si se sabe. */
  const ingreso = useCallback((email: string | null) => aplicar((e) => alIngresar(e, email)), [aplicar]);

  const sinSesion = useCallback(() => aplicar(alQuedarSinSesion), [aplicar]);

  /** Entra un email distinto del apartado: se borra lo de antes y queda solo lo que acaba de escribir. */
  const esOtro = useCallback(
    (email: string) => aplicar(() => ({ estado: { datos: { ...DATOS_VACIOS, email }, dueno: null, apartado: null }, olvidarIntento: true })),
    [aplicar],
  );

  /** El mismo email confirmó su código: lo apartado vuelve. `null` si no había nada apartado. */
  const recuperar = (): DatosDelFormulario | null => {
    const propio = actual.current.apartado?.datos ?? null;
    if (propio !== null) setDatos(propio);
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
