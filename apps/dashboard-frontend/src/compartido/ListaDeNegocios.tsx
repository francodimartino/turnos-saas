import type { Negocio } from "../api/auth";

interface Props {
  negocios: readonly Negocio[];
  deshabilitada?: boolean;
  alElegir: (id: string) => void;
}

export function ListaDeNegocios({ negocios, deshabilitada = false, alElegir }: Props) {
  return (
    <ul className="lista-negocios" aria-label="Tus negocios">
      {negocios.map((n) => (
        <li key={n.id}>
          <button type="button" disabled={deshabilitada} onClick={() => alElegir(n.id)}>
            {n.nombre}
          </button>
        </li>
      ))}
    </ul>
  );
}
