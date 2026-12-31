import { useCallback, useState } from "react";
import { ErrorApi } from "../api/cliente";
import { NoSabemosSiSeGuardo } from "./NoSabemosSiSeGuardo";

/** Sin respuesta, con una falla del servidor o con el mismo pedido todavía en curso: pudo haberse guardado. */
export const quedoSinSaber = (e: unknown): boolean =>
  !(e instanceof ErrorApi) || e.estado === 0 || e.estado >= 500 || e.codigo === "pedido_en_curso";

interface Duda {
  alVer: () => Promise<unknown>;
  alVisto: () => void;
}

/**
 * El camino común de lo que se guarda en el panel cuando no se sabe cómo salió. `preguntar` devuelve `false` si el
 * error es un rechazo conocido (lo cuenta quien llama); si no, abre `hoja`, que vuelve a leer con `alVer` y recién
 * entonces hace `alVisto` para mostrar lo que hay guardado.
 */
export function useSinSaber() {
  const [duda, setDuda] = useState<Duda | null>(null);
  const preguntar = useCallback((e: unknown, alVer: Duda["alVer"], alVisto: Duda["alVisto"]) => {
    if (!quedoSinSaber(e)) return false;
    setDuda({ alVer, alVisto });
    return true;
  }, []);
  const hoja = duda && (
    <NoSabemosSiSeGuardo
      alVer={duda.alVer}
      alVisto={() => {
        setDuda(null);
        duda.alVisto();
      }}
    />
  );
  return { preguntar, hoja };
}
