import { Link } from "react-router-dom";

/** El enlace de vuelta que va arriba del título en las pantallas de ajustes. */
export function VolverAHoy() {
  return (
    <Link to="/" className="ui-enlace-suelto ajustes-volver" aria-label="Volver a Hoy">
      ‹ Hoy
    </Link>
  );
}
