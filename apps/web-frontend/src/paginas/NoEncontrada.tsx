import { PaginaDeAviso } from "../compartido/PaginaDeAviso";

/** Ruta que no corresponde a ningún negocio ni a una página de la web (nombres reservados sin página incluidos). */
export function NoEncontrada() {
  return (
    <PaginaDeAviso titulo="No encontramos esta página">
      <p>La dirección no existe. Podés volver al inicio.</p>
    </PaginaDeAviso>
  );
}
