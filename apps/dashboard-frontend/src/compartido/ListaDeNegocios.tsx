import { useId } from "react";
import type { Negocio } from "../api/auth";

interface Props {
  negocios: readonly Negocio[];
  deshabilitada?: boolean;
  /** Suma a cada fila el rol de la cuenta en ese negocio. */
  conRol?: boolean;
  alElegir: (id: string) => void;
}

export function ListaDeNegocios({ negocios, deshabilitada = false, conRol = false, alElegir }: Props) {
  const base = useId();
  return (
    <ul className="lista-negocios" aria-label="Tus negocios">
      {negocios.map((n) => (
        <li key={n.id}>
          <button
            type="button"
            disabled={deshabilitada}
            onClick={() => alElegir(n.id)}
            aria-label={conRol ? n.nombre : undefined}
            aria-describedby={conRol ? `${base}-${n.id}` : undefined}
          >
            {conRol ? (
              <>
                <span className="lista-negocios-nombre">{n.nombre}</span>
                <span id={`${base}-${n.id}`} className="lista-negocios-rol">
                  {n.is_owner ? "Dueño" : "Equipo"}
                </span>
                <span className="lista-negocios-flecha" aria-hidden="true">
                  ›
                </span>
              </>
            ) : (
              n.nombre
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
