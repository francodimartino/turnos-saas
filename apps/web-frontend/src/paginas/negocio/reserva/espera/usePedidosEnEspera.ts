import { useEffect, useRef, useState } from "react";
import { ErrorApi } from "../../../../api/cliente";
import { verPedidosEnEspera, type PedidoDeEspera } from "../../../../api/espera";

interface Guardado {
  /** La sesión que pidió esta lista: con otra, no existe. */
  de: object;
  pedidos: readonly PedidoDeEspera[] | null;
  fallo: boolean;
}

/**
 * Los pedidos activos propios de `sesion` (`null` sin sesión). La lista queda atada a la sesión que la pidió: al vencer,
 * cerrarse o entrar otra persona se descarta antes de dibujar nada, sin que quien llama tenga que acordarse. Cada consulta
 * nueva cancela la anterior, así una respuesta vieja no pisa lo recién anotado o dado de baja.
 */
export function usePedidosEnEspera(slug: string, sesion: object | null, onSesionVencida: () => void) {
  const [guardado, setGuardado] = useState<Guardado | null>(null);
  const [vuelta, setVuelta] = useState(0);
  const sesionVencida = useRef(onSesionVencida);
  useEffect(() => {
    sesionVencida.current = onSesionVencida;
  });
  if (guardado !== null && guardado.de !== sesion) setGuardado(null);
  const propio = guardado !== null && guardado.de === sesion ? guardado : null;

  useEffect(() => {
    if (sesion === null) return;
    const c = new AbortController();
    verPedidosEnEspera(slug, c.signal).then(
      (pedidos) => {
        if (!c.signal.aborted) setGuardado({ de: sesion, pedidos, fallo: false });
      },
      (e: unknown) => {
        if (c.signal.aborted) return;
        if (e instanceof ErrorApi && e.estado === 401) sesionVencida.current();
        else setGuardado((g) => ({ de: sesion, pedidos: g?.de === sesion ? g.pedidos : null, fallo: true }));
      },
    );
    return () => c.abort();
  }, [slug, sesion, vuelta]);

  const recargar = () => {
    setGuardado((g) => (g === null ? g : { ...g, fallo: false }));
    setVuelta((n) => n + 1);
  };
  const cambiar = (cambio: (pedidos: readonly PedidoDeEspera[]) => readonly PedidoDeEspera[]) => {
    setGuardado((g) => (g === null || g.pedidos === null ? g : { ...g, pedidos: cambio(g.pedidos) }));
    recargar();
  };

  return {
    pedidos: propio?.pedidos ?? null,
    fallo: propio?.fallo ?? false,
    recargar,
    /** Lo que el servidor acaba de confirmar, sin esperar la consulta siguiente. */
    agregar: (nuevo: PedidoDeEspera) => cambiar((p) => [...p.filter((x) => x.id !== nuevo.id), nuevo]),
    quitar: (id: string) => cambiar((p) => p.filter((x) => x.id !== id)),
  };
}
