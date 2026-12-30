import { Link } from "react-router-dom";
import { useSesion } from "./SesionContext";

/** Cómo dejar el segundo factor para después cuando ya hay una sesión abierta (se llegó al cambiar de negocio). */
export function SalidaDeMfa() {
  const { estado } = useSesion();
  if (estado.estado === "activa")
    return (
      <Link className="ui-enlace-suelto" to="/" replace>
        Volver al panel
      </Link>
    );
  if (estado.estado === "eligiendo")
    return (
      <Link className="ui-enlace-suelto" to="/elegir-negocio" replace>
        Volver a elegir negocio
      </Link>
    );
  return null;
}
