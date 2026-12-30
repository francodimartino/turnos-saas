import { NavLink, Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { Boton } from "../compartido/ui/Boton";
import { SECCIONES } from "./secciones";
import "./marco.css";

/**
 * Marco de las pantallas privadas: navegación, cierre de sesión y la hoja donde va cada pantalla. Es un solo árbol
 * para los dos anchos (barra lateral en la computadora, barra inferior en el celular): lo acomoda `marco.css`.
 */
export function Layout() {
  const { estado, salir } = useSesion();
  if (estado.estado !== "activa") return null;

  return (
    <div className="marco">
      <a className="marco-saltar" href="#contenido">
        Saltar al contenido
      </a>
      <div className="marco-lateral">
        <header className="marco-cabecera">
          <span className="marco-logo" aria-hidden="true">
            A
          </span>
          <span className="marco-nombre">
            <strong>Agendemos</strong>
            <small>Administración</small>
          </span>
        </header>
        <nav className="marco-secciones" aria-label="Secciones">
          <ul>
            {SECCIONES.map((s) => (
              <li key={s.ruta}>
                <NavLink to={s.ruta} end={s.ruta === "/"}>
                  <svg aria-hidden="true" viewBox="0 0 24 24">
                    <path d={s.icono} />
                  </svg>
                  <span>{s.etiqueta}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <Boton variante="secundario" className="marco-salir" onClick={() => void salir()}>
          Cerrar sesión
        </Boton>
      </div>
      <main className="marco-hoja" id="contenido" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
