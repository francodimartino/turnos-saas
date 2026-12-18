import { useEffect, useState } from "react";
import { ErrorApi, ErrorRed } from "../../api/cliente";
import { verNegocio, type Negocio } from "../../api/negocios";

export type EstadoNegocio =
  | { tipo: "cargando" }
  | { tipo: "no_disponible" }
  | { tipo: "error"; sinConexion: boolean }
  | { tipo: "listo"; negocio: Negocio };

type Resultado = Exclude<EstadoNegocio, { tipo: "cargando" }>;

/** Qué le pasa a la pantalla según cómo falló el pedido: un 404 es "no disponible"; lo demás se puede reintentar. */
function resultadoDeError(e: unknown): Resultado {
  if (e instanceof ErrorApi && (e.estado === 404 || e.codigo === "no_disponible")) return { tipo: "no_disponible" };
  return { tipo: "error", sinConexion: e instanceof ErrorRed && e.causa === "sin_conexion" };
}

/**
 * Carga el negocio de `slug`. Una respuesta que llega después de que cambió el slug (o de que la pantalla se fue) se
 * descarta: el estado guarda a qué pedido corresponde y `reintentar` lo vuelve a hacer.
 */
export function useNegocio(slug: string): { estado: EstadoNegocio; reintentar: () => void } {
  const [intento, setIntento] = useState(0);
  const [guardado, setGuardado] = useState<{ slug: string; intento: number; resultado: Resultado } | null>(null);

  useEffect(() => {
    const control = new AbortController();
    verNegocio(slug, control.signal).then(
      (negocio) => {
        if (!control.signal.aborted) setGuardado({ slug, intento, resultado: { tipo: "listo", negocio } });
      },
      (e: unknown) => {
        if (!control.signal.aborted) setGuardado({ slug, intento, resultado: resultadoDeError(e) });
      },
    );
    return () => control.abort();
  }, [slug, intento]);

  const vigente = guardado !== null && guardado.slug === slug && guardado.intento === intento;
  return {
    estado: vigente ? guardado.resultado : { tipo: "cargando" },
    reintentar: () => setIntento((n) => n + 1),
  };
}
