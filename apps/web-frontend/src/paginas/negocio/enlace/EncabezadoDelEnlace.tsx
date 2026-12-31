import { Link } from "react-router-dom";
import type { Negocio } from "../../../api/negocios";
import { EncabezadoNegocio } from "../../../compartido/negocio/EncabezadoNegocio";

/** El encabezado de las pantallas de un enlace privado: el negocio y la salida a "Mis turnos". */
export function EncabezadoDelEnlace({ negocio }: { negocio: Negocio }) {
  return (
    <EncabezadoNegocio
      negocio={negocio}
      derecha={
        <Link to={`/${negocio.slug}/mis-turnos`} className="ui-enlace-suelto">
          Mis turnos
        </Link>
      }
    />
  );
}
