import { useSesion } from "../auth/SesionContext";
import { Boton } from "../compartido/ui/Boton";
import "./acceso.css";

/** Sesión válida de una cuenta que no es administradora de la plataforma: se explica y se ofrece salir. */
export function AccesoDenegado() {
  const { salir } = useSesion();
  return (
    <main className="ui-tarjeta acceso">
      <h1>Sin acceso</h1>
      <p role="alert">Esta cuenta no es administradora de la plataforma, por eso no puede entrar al panel.</p>
      <Boton variante="secundario" onClick={() => void salir()}>
        Cerrar sesión
      </Boton>
    </main>
  );
}
