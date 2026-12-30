import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Logo } from "./ui/Logo";
import "./sitio.css";

interface Props {
  children: ReactNode;
  /** Presentación de las páginas propias de Agendemos (landing, política y avisos), no de la página de un negocio. */
  sitio?: boolean;
}

/** Cabecera, contenido principal y pie comunes a todas las páginas públicas. */
export function Marco({ children, sitio = false }: Props) {
  const pagina = (
    <>
      <a className="saltar" href="#contenido">
        Saltar al contenido
      </a>
      <header className="cabecera">
        <Link to="/" className="marca">
          <Logo />
        </Link>
      </header>
      <main id="contenido" tabIndex={-1}>
        {children}
      </main>
      <footer className="pie">
        <Link to="/privacidad">Política de privacidad</Link>
      </footer>
    </>
  );
  return sitio ? <div className="sitio">{pagina}</div> : pagina;
}
