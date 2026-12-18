import { useMemo, type ReactNode } from "react";
import type { Negocio } from "../../api/negocios";
import { temaDelNegocio, variablesDelTema } from "./colores";
import { EncabezadoNegocio } from "./EncabezadoNegocio";
import "./negocio.css";

/**
 * Página de un negocio: su encabezado (logo, nombre, dirección) y el contenido, con los dos colores del negocio. Los
 * valida como `#RRGGBB` y los aplica solo como variables de estilo; uno inválido cae al color de la marca.
 */
export function ConTemaDelNegocio({ negocio, children }: { negocio: Negocio; children: ReactNode }) {
  const tema = useMemo(() => temaDelNegocio(negocio.color_principal, negocio.color_secundario), [negocio.color_principal, negocio.color_secundario]);
  return (
    <div className="pagina-negocio" style={variablesDelTema(tema)}>
      <EncabezadoNegocio negocio={negocio} />
      {children}
    </div>
  );
}
