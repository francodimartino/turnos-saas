import { useSesion } from "../auth/SesionContext";
import { PaginaDeIngreso } from "../compartido/PaginaDeIngreso";
import { Boton } from "../compartido/ui/Boton";

/** Sesión válida de una cuenta que no es administradora de la plataforma: se explica y se ofrece salir. */
export function AccesoDenegado() {
  const { salir } = useSesion();
  return (
    <PaginaDeIngreso>
      <h1>Sin acceso</h1>
      <p role="alert">Esta cuenta no es administradora de la plataforma, por eso no puede entrar al panel.</p>
      <Boton onClick={() => void salir()}>Cerrar sesión</Boton>
    </PaginaDeIngreso>
  );
}
