import { Link, Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { MarcaAdmin } from "../compartido/MarcaAdmin";
import { Pestana } from "../compartido/ui/Pestana";
import { SECCIONES } from "./secciones";
import "./marco.css";

/** Marco de las pantallas privadas: la barra de administración (marca, secciones y cierre de sesión) y el contenido. */
export function Layout() {
  const { estado, salir } = useSesion();
  if (estado.estado !== "activa") return null;

  return (
    <div className="marco">
      <a className="saltar marco-saltar" href="#contenido">
        Saltar al contenido
      </a>
      <header className="marco-barra">
        <div className="marco-barra-interior">
          <Link to="/" className="marco-marca">
            <MarcaAdmin />
          </Link>
          <nav className="marco-secciones" aria-label="Secciones">
            <ul>
              {SECCIONES.map((s) => (
                <li key={s.ruta}>
                  <Pestana s={s} />
                </li>
              ))}
            </ul>
          </nav>
          <button type="button" className="marco-salir" onClick={() => void salir()}>
            Cerrar sesión
          </button>
        </div>
      </header>
      <main className="marco-contenido" id="contenido" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
