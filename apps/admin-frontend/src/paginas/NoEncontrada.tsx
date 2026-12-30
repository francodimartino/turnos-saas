import { Link } from "react-router-dom";

export function NoEncontrada() {
  return (
    <section>
      <h1>Acá no hay nada.</h1>
      <Link to="/" className="ui-enlace-suelto">
        Ir al inicio
      </Link>
    </section>
  );
}
