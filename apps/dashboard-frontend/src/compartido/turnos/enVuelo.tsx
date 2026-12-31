import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { NoSabemosSiSeGuardo } from "../NoSabemosSiSeGuardo";

interface EnVuelo {
  /** Turnos con una acción en curso. */
  ocupados: ReadonlySet<string>;
  /** Marca el turno como ocupado; devuelve false si ya lo estaba (otro clic, u otra lista que muestra el mismo turno). */
  tomar: (turnoId: string) => boolean;
  soltar: (turnoId: string) => void;
  /** Pedidos de cambio cuyo horario ya no está libre (lo dijo el servidor al querer aprobarlos). */
  sinLugar: ReadonlySet<string>;
  marcarSinLugar: (pedido: string) => void;
  /** Una acción quedó sin respuesta: se avisa hasta que la persona pueda ver cómo quedó. */
  avisarSinSaber: (aviso: SinSaber) => void;
}

interface SinSaber {
  alVer: () => Promise<unknown>;
  alVisto: () => void;
}

const Contexto = createContext<EnVuelo | null>(null);

/**
 * Acciones en vuelo por id de turno, compartidas por todas las listas de la pantalla: un mismo turno puede estar en la
 * agenda, en los pendientes y en los cambios de horario, y mientras una de sus acciones espera al servidor ninguna otra
 * instancia de ese turno puede lanzar otra.
 */
export function ProveedorEnVuelo({ children }: { children: ReactNode }) {
  const tomados = useRef(new Set<string>());
  const [ocupados, setOcupados] = useState<ReadonlySet<string>>(new Set());

  const tomar = useCallback((turnoId: string) => {
    // La referencia se actualiza al instante: un segundo clic antes de volver a dibujar ya la encuentra tomada.
    if (tomados.current.has(turnoId)) return false;
    tomados.current.add(turnoId);
    setOcupados(new Set(tomados.current));
    return true;
  }, []);
  const soltar = useCallback((turnoId: string) => {
    tomados.current.delete(turnoId);
    setOcupados(new Set(tomados.current));
  }, []);

  const [sinLugar, setSinLugar] = useState<ReadonlySet<string>>(new Set());
  const marcarSinLugar = useCallback((pedido: string) => setSinLugar((antes) => new Set(antes).add(pedido)), []);

  const [sinSaber, avisarSinSaber] = useState<SinSaber | null>(null);

  const valor = useMemo(
    () => ({ ocupados, tomar, soltar, sinLugar, marcarSinLugar, avisarSinSaber }),
    [ocupados, tomar, soltar, sinLugar, marcarSinLugar],
  );
  return (
    <Contexto.Provider value={valor}>
      {children}
      {sinSaber && (
        <NoSabemosSiSeGuardo
          alVer={sinSaber.alVer}
          alVisto={() => {
            avisarSinSaber(null);
            sinSaber.alVisto();
          }}
        />
      )}
    </Contexto.Provider>
  );
}

export function useEnVuelo(): EnVuelo {
  const valor = useContext(Contexto);
  if (valor === null) throw new Error("useEnVuelo se usa dentro de ProveedorEnVuelo");
  return valor;
}
