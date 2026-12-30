import { useRef } from "react";
import { Link, Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { leerSettings } from "../api/catalogo";
import type { Sesion } from "../api/auth";
import { Logo } from "../compartido/ui/Logo";
import { useCarga } from "../compartido/useCarga";
import { CabeceraNegocio } from "./CabeceraNegocio";
import { Navegacion } from "./Navegacion";
import { seccionesVisibles, type Seccion } from "./permisos";
import { SECCIONES } from "./secciones";
import "./marco.css";

interface Props {
  secciones?: readonly Seccion[];
}

/** Marco de las pantallas privadas: logo, pestañas filtradas por permisos, "Más" y el negocio. */
export function Layout({ secciones = SECCIONES }: Props) {
  const { estado, salir } = useSesion();
  if (estado.estado !== "activa") return null;
  return <Marco sesion={estado.sesion} secciones={secciones} alSalir={() => void salir()} />;
}

function Marco({ sesion, secciones, alSalir }: { sesion: Sesion; secciones: readonly Seccion[]; alSalir: () => void }) {
  const { carga } = useCarga(leerSettings);
  const datos = carga.estado === "lista" ? carga.datos : null;
  const contenido = useRef<HTMLElement>(null);

  return (
    // La paleta del panel es fija (`tokens.css`): los colores del negocio son los de su página de reservas.
    <div className="marco">
      {/* Botón y no enlace: la navegación por hash chocaría con el enrutador. */}
      <button type="button" className="marco-saltar" onClick={() => contenido.current?.focus()}>
        Saltar al contenido
      </button>
      <header className="marco-cabecera">
        <Link to="/" className="marco-marca">
          <Logo />
        </Link>
        <Navegacion secciones={seccionesVisibles(secciones, sesion)} alSalir={alSalir} />
        <CabeceraNegocio datos={datos} />
      </header>
      <main className="marco-contenido" ref={contenido} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
