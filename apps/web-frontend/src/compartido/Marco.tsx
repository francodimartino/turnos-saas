import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router-dom";
import { clases } from "./ui/clases";
import { Logo } from "./ui/Logo";
import "./sitio.css";

/** Cómo se arma la página de un negocio: sin la marca grande arriba y con "con agendemos" al pie. */
export interface PaginaDeCliente {
  clase?: string;
  /** Variables de color del negocio para toda la página. */
  estilo?: CSSProperties;
  /** Lo que acompaña a la política de privacidad en el pie. */
  pieExtra?: ReactNode;
}

interface Props {
  children: ReactNode;
  /** Presentación de las páginas propias de Agendemos (landing, política y avisos), no de la página de un negocio. */
  sitio?: boolean;
  /** Clase extra de una página de Agendemos, para su propio ancho. */
  clase?: string;
  cliente?: PaginaDeCliente;
}

const ASTERISCO = "\u2733\uFE0E";

/** Contenido principal y pie comunes a todas las páginas públicas; las de Agendemos, además, con la cabecera de la marca. */
export function Marco({ children, sitio = false, clase, cliente }: Props) {
  const enlacePrivacidad = (
    <Link to="/privacidad" className="ui-enlace-suelto">
      Política de privacidad
    </Link>
  );
  const pagina = (
    <>
      <a className="saltar" href="#contenido">
        Saltar al contenido
      </a>
      {cliente === undefined && (
        <header className="cabecera">
          <Link to="/" className="marca">
            <Logo />
          </Link>
        </header>
      )}
      <main id="contenido" tabIndex={-1}>
        {children}
      </main>
      {cliente === undefined ? (
        <footer className="pie">{enlacePrivacidad}</footer>
      ) : (
        <footer className="pie-cliente">
          <div className="pie-enlaces">
            {enlacePrivacidad}
            {cliente.pieExtra}
          </div>
          <p className="pie-marca">
            con agendemos<span aria-hidden="true">{ASTERISCO}</span>
          </p>
        </footer>
      )}
    </>
  );
  if (cliente !== undefined) {
    return (
      <div className={clases("pagina-cliente", cliente.clase)} style={cliente.estilo}>
        {pagina}
      </div>
    );
  }
  return sitio ? <div className={clases("sitio", clase)}>{pagina}</div> : pagina;
}
