import { useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../../../api/cliente";
import { verPedidosEnEspera, type PedidoDeEspera } from "../../../../api/espera";

/**
 * Los pedidos activos propios, mientras haya sesión (`activo`). Cada consulta nueva cancela la anterior, así una respuesta
 * vieja no pisa lo recién anotado o dado de baja.
 */
export function usePedidosEnEspera(slug: string, activo: boolean, onSesionVencida: () => void) {
  const [pedidos, setPedidos] = useState<readonly PedidoDeEspera[] | null>(null);
  const [fallo, setFallo] = useState(false);
  const [vuelta, setVuelta] = useState(0);
  const sesionVencida = useRef(onSesionVencida);
  useEffect(() => {
    sesionVencida.current = onSesionVencida;
  });

  useEffect(() => {
    if (!activo) return;
    const c = new AbortController();
    verPedidosEnEspera(slug, c.signal).then(
      (nuevos) => {
        if (c.signal.aborted) return;
        setPedidos(nuevos);
        setFallo(false);
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        if (e instanceof ErrorApi && e.estado === 401) sesionVencida.current();
        else setFallo(true);
      },
    );
    return () => c.abort();
  }, [slug, activo, vuelta]);

  const recargar = () => {
    setFallo(false);
    setVuelta((n) => n + 1);
  };

  return {
    pedidos,
    fallo,
    recargar,
    /** Lo que el servidor acaba de confirmar, sin esperar la consulta siguiente. */
    agregar: (nuevo: PedidoDeEspera) => {
      setPedidos((p) => (p === null ? p : [...p.filter((x) => x.id !== nuevo.id), nuevo]));
      recargar();
    },
    quitar: (id: string) => {
      setPedidos((p) => (p === null ? p : p.filter((x) => x.id !== id)));
      recargar();
    },
    /** Al cerrar la sesión: lo que había era de otra persona. */
    olvidar: () => {
      setPedidos(null);
      setFallo(false);
    },
  };
}
