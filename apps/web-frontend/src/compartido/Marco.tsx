import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router-dom";
import { Logo } from "./ui/Logo";
import "./sitio.css";

interface Props {
  children: ReactNode;
  /** Presentación de las páginas propias de Agendemos (landing, política y avisos), no de la página de un negocio. */
  sitio?: boolean;
  /** Variables de color del negocio para el pie; la marca de la cabecera conserva las de Agendemos. */
  temaDelPie?: CSSProperties;
}

/** Cabecera, contenido principal y pie comunes a todas las páginas públicas. */
export function Marco({ children, sitio = false, temaDelPie }: Props) {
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
      <footer className="pie" style={temaDelPie}>
        <Link to="/privacidad" className="ui-enlace-suelto">Política de privacidad</Link>
      </footer>
    </>
  );
  return sitio ? <div className="sitio">{pagina}</div> : pagina;
}
