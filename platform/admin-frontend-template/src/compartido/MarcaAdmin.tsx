import { Logo } from "./ui/Logo";

/** La marca del panel de administración: el logo y la etiqueta que lo distingue del panel de un negocio. */
export function MarcaAdmin() {
  return (
    <span className="marca-admin">
      <Logo />
      <span className="marca-admin-etiqueta">ADMIN</span>
    </span>
  );
}
