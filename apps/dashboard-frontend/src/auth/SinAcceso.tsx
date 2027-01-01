import { Entrada } from "../compartido/Entrada";
import { InvitacionesPendientes } from "../compartido/InvitacionesPendientes";
import { Boton } from "../compartido/ui/Boton";
import { useSesion } from "./SesionContext";

/** Sesión válida de una cuenta que no puede trabajar en ningún negocio. */
export function SinAcceso() {
  const { salir } = useSesion();
  return (
    <Entrada titulo="Sin acceso">
      <InvitacionesPendientes
        sinNinguna={<p>Tu cuenta no tiene acceso a ningún negocio. Si te tenían que sumar, pedí que te inviten de nuevo.</p>}
      />
      <Boton onClick={() => void salir()}>Cerrar sesión</Boton>
    </Entrada>
  );
}
