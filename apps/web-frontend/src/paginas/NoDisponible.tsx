import { PaginaDeAviso } from "../compartido/PaginaDeAviso";

/** Página de un negocio que no se puede mostrar: no existe, está dado de baja o todavía no atiende por la web. */
export function NoDisponible() {
  return (
    <PaginaDeAviso titulo="Esta página no está disponible">
      <p>Revisá que la dirección esté bien escrita o consultá con el negocio por otro medio.</p>
    </PaginaDeAviso>
  );
}
