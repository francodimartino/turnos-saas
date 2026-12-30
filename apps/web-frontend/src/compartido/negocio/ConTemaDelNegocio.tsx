import type { ReactNode } from "react";
import type { Negocio } from "../../api/negocios";
import { EncabezadoNegocio } from "./EncabezadoNegocio";
import "./negocio.css";

/** Contenido de una página del cliente que va sobre el papel (mis turnos, mis datos): encabezado del negocio y contenido. */
export function ConTemaDelNegocio({ negocio, children }: { negocio: Negocio; children: ReactNode }) {
  return (
    <div className="pagina-negocio">
      <EncabezadoNegocio negocio={negocio} />
      {children}
    </div>
  );
}
