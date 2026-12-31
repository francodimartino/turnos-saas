import type { Negocio } from "../../api/negocios";
import type { PaginaDeCliente } from "../../compartido/Marco";
import { clases } from "../../compartido/ui/clases";
import { DenunciarNegocio } from "./reporte/DenunciarNegocio";
import { temaNegocio, variablesDeNegocio } from "./reserva/talon/temaNegocio";

/** Las páginas con el color del negocio (la reserva y el enlace de un turno): fondo y "Reportar este negocio" al pie. */
export function paginaDeNegocio(negocio: Negocio, clase?: string): PaginaDeCliente {
  const tema = temaNegocio(negocio.color_principal);
  return {
    clase: clases("pagina-reserva", tema.contorno && "con-contorno", clase),
    estilo: variablesDeNegocio(tema),
    pieExtra: <DenunciarNegocio key={negocio.slug} slug={negocio.slug} />,
  };
}
