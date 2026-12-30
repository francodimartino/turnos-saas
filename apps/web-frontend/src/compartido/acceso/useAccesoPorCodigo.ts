import { useCallback, useEffect, useRef, useState } from "react";
import { iniciarSesion, pedirCodigo } from "../../api/sesion";
import { falloAlIngresarCodigo, falloAlPedirCodigo, type FalloAlPedirCodigo } from "./mensajes";

export type FaseDeAcceso = { tipo: "datos" } | { tipo: "codigo"; email: string; vigenciaMin: number };

interface Parametros {
  slug: string;
  /** Se llama (con la señal de cancelación) cuando el código abrió la sesión; el acceso sigue "enviando" hasta que termine. */
  onSesion: (senal: AbortSignal) => Promise<void>;
  /** Cómo se canjea el código: por defecto abre la sesión; otra pantalla puede volver a verificar la que ya tiene. */
  canjear?: (slug: string, email: string, codigo: string, senal: AbortSignal) => Promise<unknown>;
}

/**
 * Pasos del acceso por código de un negocio: pedir el código al email (con la verificación anti-bots) y canjearlo por una
 * sesión, que el servidor deja en una cookie `HttpOnly` (acá nunca se lee). Un solo pedido a la vez: el segundo toque llega
 * antes de que el botón se deshabilite y no hace nada. Lo que se dibuja (el formulario de datos) lo pone cada pantalla.
 */
export function useAccesoPorCodigo({ slug, onSesion, canjear = iniciarSesion }: Parametros) {
  const [fase, setFase] = useState<FaseDeAcceso>({ tipo: "datos" });
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);
  const control = useRef<AbortController | null>(null);
  const alSesion = useRef(onSesion);
  const alCanjear = useRef(canjear);

  useEffect(() => {
    alSesion.current = onSesion;
    alCanjear.current = canjear;
  }, [onSesion, canjear]);

  useEffect(() => {
    const c = new AbortController();
    control.current = c;
    return () => c.abort();
  }, []);

  const ejecutar = useCallback(async (tarea: (senal: AbortSignal) => Promise<void>) => {
    const senal = control.current?.signal;
    if (enCurso.current || senal === undefined) return;
    enCurso.current = true;
    setEnviando(true);
    try {
      await tarea(senal);
    } finally {
      enCurso.current = false;
      if (!senal.aborted) setEnviando(false);
    }
  }, []);

  /** Pide el código al `email` (ya normalizado). `null` si se mandó; si no, el fallo, para que la pantalla lo muestre. */
  const pedir = useCallback(
    async (email: string, token: string | null): Promise<FalloAlPedirCodigo | null> => {
      let fallo: FalloAlPedirCodigo | null = null;
      let enviado = false;
      await ejecutar(async (senal) => {
        try {
          const pedido = await pedirCodigo(slug, email, token, senal);
          if (senal.aborted) return;
          enviado = true;
          setMensaje(null);
          setFase({ tipo: "codigo", email, vigenciaMin: pedido.vigencia_minutos });
        } catch (e) {
          if (!senal.aborted) fallo = falloAlPedirCodigo(e);
        }
      });
      return enviado ? null : (fallo ?? { mensaje: "", campoEmail: false });
    },
    [ejecutar, slug],
  );

  /**
   * Canjea el código; si abre la sesión sigue con `onSesion`. Un rechazo deja su mensaje en `mensaje` y se devuelve, para
   * quien deba distinguir el caso; sin rechazo devuelve `null`.
   */
  const confirmar = useCallback(
    async (codigo: string): Promise<unknown> => {
      if (fase.tipo !== "codigo") return null;
      const { email } = fase;
      let rechazo: unknown = null;
      await ejecutar(async (senal) => {
        setMensaje(null);
        try {
          await alCanjear.current(slug, email, codigo, senal);
        } catch (e) {
          if (!senal.aborted) {
            rechazo = e;
            setMensaje(falloAlIngresarCodigo(e).mensaje);
          }
          return;
        }
        if (!senal.aborted) await alSesion.current(senal);
      });
      return rechazo;
    },
    [ejecutar, fase, slug],
  );

  /** Vuelve a los datos para pedir un código nuevo (lo escrito lo guarda quien dibuja los datos). */
  const pedirOtro = useCallback(() => {
    setMensaje(null);
    setFase({ tipo: "datos" });
  }, []);

  return { fase, mensaje, enviando, pedir, confirmar, pedirOtro };
}
