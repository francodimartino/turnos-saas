import { useEffect, useRef, useState, type FormEvent, type RefObject } from "react";
import { incumplimientoDePolitica } from "./politicaContrasena";

// Lo que dicen las pantallas de los dos paneles.
export const TEXTO_CAMBIAR = "Cambiar contraseña";
export const TEXTO_CAMBIANDO = "Cambiando…";
export const ETIQUETAS = { actual: "Contraseña actual", nueva: "Contraseña nueva", repetida: "Repetí la contraseña nueva" };
export const TEXTO_PIDE_CODIGO =
  "Para cambiarla te vamos a pedir, además de tu contraseña actual, un código de tu app autenticadora.";
export const TEXTO_CIERRA_SESIONES = "Al cambiarla, cerramos tus sesiones en los otros dispositivos.";
export const FALLO_AL_CAMBIAR = "No pudimos cambiar la contraseña. Probá de nuevo.";
export const TEXTO_CANCELADO = "No se cambió la contraseña: cancelaste la confirmación de identidad.";

const TEXTO_CAMBIADA = "Listo, cambiaste tu contraseña.";

export function textoDeExito(otrasSesionesCerradas: boolean): string {
  return otrasSesionesCerradas
    ? `${TEXTO_CAMBIADA} Cerramos tus otras sesiones: en tus otros dispositivos vas a tener que ingresar de nuevo. Esta sesión sigue abierta.`
    : TEXTO_CAMBIADA;
}

/** `delContexto`: qué datos propios tampoco sirven, según el panel. */
export function textoContrasenaDebil(delContexto: string): string {
  return `La contraseña nueva no sirve: usá al menos 12 caracteres, mejor una frase larga, y evitá las contraseñas comunes, las repetidas, las secuencias como 123456789012 y las que contienen ${delContexto} o el del producto.`;
}

const TEXTO_IGUAL = "La contraseña nueva tiene que ser distinta de la actual.";

/** Mensajes iguales en los dos paneles, por código de error del backend. */
export const MENSAJES_DE_CONTRASENA = {
  contrasena_actual_incorrecta: "La contraseña actual no es correcta.",
  contrasena_igual_a_la_actual: TEXTO_IGUAL,
  sesiones_no_cerradas:
    "Tu contraseña se cambió, pero no pudimos cerrar tus otras sesiones. Volvé a intentar cerrar sesión en tus otros dispositivos o cambiá la contraseña otra vez.",
};

export type ResultadoDeCambio =
  | { tipo: "exito"; otrasSesionesCerradas: boolean }
  | { tipo: "cancelado" }
  /** Se cortó y no se sabe si el servidor llegó a cambiarla. */
  | { tipo: "incierto" }
  | { tipo: "error"; mensaje: string };

interface Opciones {
  cambiar: (actual: string, nueva: string) => Promise<{ otras_sesiones_cerradas: boolean }>;
  /** Repite la acción tras pedir el segundo factor, si el servidor lo exige. */
  reautenticar: <T>(accion: () => Promise<T>) => Promise<T>;
  esCancelada: (e: unknown) => boolean;
  mensajeDeError: (e: unknown) => string;
  /** Si está y devuelve `true`, no se afirma que falló: el resultado es `incierto`. */
  esIncierto?: (e: unknown) => boolean;
}

function codigoDe(e: unknown): unknown {
  return typeof e === "object" && e !== null && "codigo" in e ? e.codigo : undefined;
}

/**
 * Estado y envío del formulario de cambio de la propia contraseña; cada panel pone sus campos. Valida la política antes
 * de mandar (el servidor la vuelve a validar) y después de cada envío lleva el foco al primer campo con error o al
 * resultado (`[data-resultado]`).
 */
export function useCambioContrasena({ cambiar, reautenticar, esCancelada, mensajeDeError, esIncierto }: Opciones) {
  const [actual, setActual] = useState("");
  const [nueva, setNueva] = useState("");
  const [repetida, setRepetida] = useState("");
  const [campos, setCampos] = useState<Record<string, string>>({});
  const [resultado, setResultado] = useState<ResultadoDeCambio | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const formulario: RefObject<HTMLFormElement | null> = useRef<HTMLFormElement>(null);
  const [pedidosDeFoco, setPedidosDeFoco] = useState(0);
  const enfocar = () => setPedidosDeFoco((n) => n + 1);

  useEffect(() => {
    if (pedidosDeFoco > 0) formulario.current?.querySelector<HTMLElement>('[aria-invalid="true"], [data-resultado]')?.focus();
  }, [pedidosDeFoco]);

  function vaciar() {
    setActual("");
    setNueva("");
    setRepetida("");
  }

  function validar(): Record<string, string> {
    const errores: Record<string, string> = {};
    if (actual === "") errores["actual"] = "Escribí tu contraseña actual.";
    const politica = incumplimientoDePolitica(nueva);
    if (nueva === "") errores["nueva"] = "Escribí la contraseña nueva.";
    else if (politica !== null) errores["nueva"] = politica;
    else if (nueva === actual) errores["nueva"] = TEXTO_IGUAL;
    if (repetida !== nueva) errores["repetida"] = "Las contraseñas nuevas no coinciden.";
    return errores;
  }

  async function enviar(e: FormEvent) {
    e.preventDefault();
    // Un segundo envío mientras el primero sigue en curso no sale (el estado tarda un render en reflejarse).
    if (enCurso.current) return;
    const errores = validar();
    setCampos(errores);
    setResultado(null);
    if (Object.keys(errores).length > 0) {
      enfocar();
      return;
    }
    enCurso.current = true;
    setEnviando(true);
    try {
      const r = await reautenticar(() => cambiar(actual, nueva));
      vaciar();
      setResultado({ tipo: "exito", otrasSesionesCerradas: r.otras_sesiones_cerradas });
    } catch (err) {
      if (esCancelada(err)) {
        setResultado({ tipo: "cancelado" });
      } else {
        setResultado(esIncierto?.(err) ? { tipo: "incierto" } : { tipo: "error", mensaje: mensajeDeError(err) });
        // Con las otras sesiones sin cerrar, el cambio ya se hizo: no queda nada que reenviar.
        if (codigoDe(err) === "sesiones_no_cerradas") vaciar();
        // Una contraseña actual incorrecta se corrige en su campo; la nueva y la repetida se conservan.
        else setActual("");
      }
    } finally {
      enCurso.current = false;
      setEnviando(false);
      enfocar();
    }
  }

  return {
    actual,
    nueva,
    repetida,
    setActual,
    setNueva,
    setRepetida,
    campos,
    resultado,
    enviando,
    hayCambios: actual !== "" || nueva !== "" || repetida !== "",
    formulario,
    enviar,
  };
}
