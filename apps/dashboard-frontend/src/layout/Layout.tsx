import { useRef, type ReactNode } from "react";
import { Link, Outlet } from "react-router-dom";
import { useSesion } from "../auth/SesionContext";
import { leerSettings } from "../api/catalogo";
import type { Sesion } from "../api/auth";
import { pedirSalida } from "../compartido/salidas";
import { Logo } from "../compartido/ui/Logo";
import { useCarga } from "../compartido/useCarga";
import { CabeceraNegocio } from "./CabeceraNegocio";
import { Navegacion } from "./Navegacion";
import { seccionesVisibles, type Seccion } from "./permisos";
import { SelectorNegocio } from "./SelectorNegocio";
import { SECCIONES } from "./secciones";
import "./marco.css";

interface Props {
  secciones?: readonly Seccion[];
}

/** Marco de las pantallas privadas: logo, pestañas filtradas por permisos, "Más" y el negocio. */
export function Layout({ secciones = SECCIONES }: Props) {
  const { estado, negocios, salir } = useSesion();
  if (estado.estado !== "activa") return null;
  // Sin más de un negocio no hay nada que elegir y la interfaz no muestra ningún selector.
  const selector =
    negocios !== null && negocios.length > 1 ? (
      <SelectorNegocio negocios={negocios} actual={estado.sesion.tenantId} />
    ) : undefined;
  const nombre = negocios?.find((n) => n.id === estado.sesion.tenantId)?.nombre;
  // La `key` rehace todo el panel al cambiar de negocio o de persona: ningún dato ni formulario anterior sobrevive.
  return (
    <Marco
      key={`${estado.sesion.userId}|${estado.sesion.tenantId}`}
      sesion={estado.sesion}
      secciones={secciones}
      nombre={nombre}
      selector={selector}
      alSalir={() => pedirSalida(() => void salir())}
    />
  );
}

interface PropsMarco {
  sesion: Sesion;
  secciones: readonly Seccion[];
  nombre: string | undefined;
  selector: ReactNode;
  alSalir: () => void;
}

function Marco({ sesion, secciones, nombre, selector, alSalir }: PropsMarco) {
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
        <CabeceraNegocio datos={datos} nombre={nombre} selector={selector} />
      </header>
      <main className="marco-contenido" ref={contenido} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
