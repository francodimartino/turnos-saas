import { Link } from "react-router-dom";
import { useSesion } from "./SesionContext";

/** Cómo dejar el segundo factor para después: al panel o al selector si ya hay sesión; si no, al ingreso. */
export function SalidaDeMfa() {
  const { estado } = useSesion();
  if (estado.estado === "activa")
    return (
      <p className="entrada-pie">
        <Link className="ui-enlace-suelto" to="/" replace>
          Volver al panel
        </Link>
      </p>
    );
  if (estado.estado === "eligiendo")
    return (
      <p className="entrada-pie">
        <Link className="ui-enlace-suelto" to="/elegir-negocio" replace>
          Volver a elegir negocio
        </Link>
      </p>
    );
  if (estado.estado === "anonima")
    return (
      <p className="entrada-pie">
        <Link className="ui-enlace-suelto" to="/login" replace>
          Volver a ingresar
        </Link>
      </p>
    );
  return null;
}
