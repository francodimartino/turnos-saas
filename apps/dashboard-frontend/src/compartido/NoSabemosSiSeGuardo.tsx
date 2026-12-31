import { useEffect, useRef, useState } from "react";
import { ErrorApi } from "../api/cliente";
import { HojaDePregunta } from "./AvisoDeCambios";

export const TITULO_SIN_SABER = "No sabemos si se guardó.";
export const TEXTO_SIN_SABER = "Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.";
export const SEGUIMOS_SIN_CONEXION = "Seguimos sin conexión. Probá de nuevo en un rato.";

/** Sin respuesta o con una falla del servidor. Un rechazo (4xx) sí dice qué pasó. */
const sinRespuesta = (e: unknown) => !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500;

interface Props {
  /** Vuelve a pedir los datos; si falla sin respuesta, se sigue sin saber. */
  alVer: () => Promise<unknown>;
  /** Ya se puede ver cómo quedó: quien la abrió la saca y muestra el estado real. */
  alVisto: () => void;
}

/**
 * Se mandó algo y no llegó respuesta: pudo haberse guardado. Ofrece solo mirar cómo quedó, nunca repetirlo.
 */
export function NoSabemosSiSeGuardo({ alVer, alVisto }: Props) {
  const [mirando, setMirando] = useState(false);
  const [seguimos, setSeguimos] = useState(false);
  const montado = useRef(true);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  async function mirar() {
    setMirando(true);
    setSeguimos(false);
    try {
      await alVer();
    } catch (e) {
      if (sinRespuesta(e)) {
        if (!montado.current) return;
        setMirando(false);
        setSeguimos(true);
        return;
      }
    }
    if (montado.current) alVisto();
  }

  return (
    <HojaDePregunta
      titulo={TITULO_SIN_SABER}
      confirmar={mirando ? "Cargando…" : "Ver cómo quedó"}
      ocupado={mirando}
      salir={() => void mirar()}
    >
      <p>{TEXTO_SIN_SABER}</p>
      {seguimos && <p role="alert">{SEGUIMOS_SIN_CONEXION}</p>}
    </HojaDePregunta>
  );
}
